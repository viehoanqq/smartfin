"""NLP-oriented VND amount extraction without floating-point arithmetic."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[4]
CURRENCY_UNITS_PATH = PROJECT_ROOT / "ml" / "data" / "currency_units.json"


@dataclass(frozen=True)
class AmountMatch:
    value: int | None
    span: tuple[int, int] | None = None
    needs_confirmation: bool = False
    warnings: tuple[str, ...] = ()


@lru_cache(maxsize=1)
def _load_currency_units() -> tuple[set[str], set[str], set[str], set[str], set[str], set[str]]:
    empty: set[str] = set()
    if not CURRENCY_UNITS_PATH.exists():
        return empty, empty, empty, empty, empty, empty
    try:
        data = json.loads(CURRENCY_UNITS_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return empty, empty, empty, empty, empty, empty
        million = {str(x).strip().lower() for x in data.get("million", []) if str(x).strip()}
        lit = {str(x).strip().lower() for x in data.get("lit", []) if str(x).strip()}
        hundred = {str(x).strip().lower() for x in data.get("hundred", []) if str(x).strip()}
        thousand = {str(x).strip().lower() for x in data.get("thousand", []) if str(x).strip()}
        dong = {str(x).strip().lower() for x in data.get("dong", []) if str(x).strip()}
        all_units = million | lit | hundred | thousand | dong
        return million, lit, hundred, thousand, dong, all_units
    except Exception:
        return empty, empty, empty, empty, empty, empty


def _is_num_char(ch: str) -> bool:
    return ch.isdigit() or ch in {",", "."}


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _decimal_number(value: str) -> Decimal | None:
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        if "," in cleaned and "." in cleaned:
            normalized = cleaned.replace(".", "").replace(",", ".")
            return Decimal(normalized)
        sep = "," if "," in cleaned else "."
        if sep in cleaned:
            parts = cleaned.split(sep)
            if len(parts) > 1 and all(len(p) == 3 and p.isdigit() for p in parts[1:]):
                return Decimal("".join(parts))
            return Decimal(cleaned.replace(",", "."))
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _find_date_spans(text: str) -> list[tuple[int, int]]:
    """Find dd/mm or dd/mm/yyyy spans without regex."""
    spans: list[tuple[int, int]] = []
    n = len(text)
    i = 0
    while i < n:
        if not text[i].isdigit():
            i += 1
            continue
        if i > 0 and text[i - 1].isdigit():
            i += 1
            continue

        j = i
        while j < n and text[j].isdigit() and (j - i) < 2:
            j += 1
        if j >= n or text[j] != "/":
            i += 1
            continue

        k = j + 1
        m_start = k
        while k < n and text[k].isdigit() and (k - m_start) < 2:
            k += 1
        if k == m_start:
            i += 1
            continue

        end = k
        if k < n and text[k] == "/":
            y_start = k + 1
            y_end = y_start
            while y_end < n and text[y_end].isdigit() and (y_end - y_start) < 4:
                y_end += 1
            if (y_end - y_start) == 4:
                end = y_end

        if end < n and text[end].isdigit():
            i += 1
            continue

        spans.append((i, end))
        i = end
    return spans


def _in_spans(pos: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= pos < end for start, end in spans)


def _read_alpha_word_at(text: str, pos: int) -> tuple[str, int]:
    """Read alphabetic unit token starting at pos; returns (word_lower, next_pos)."""
    n = len(text)
    i = pos
    while i < n and text[i].isalpha():
        i += 1
    return text[pos:i].lower(), i


def _read_word_at(text: str, pos: int) -> tuple[str, int]:
    """Read word token starting at pos; returns (word_lower, next_pos)."""
    n = len(text)
    i = pos
    while i < n and _is_word_char(text[i]):
        i += 1
    return text[pos:i].lower(), i


def _skip_spaces(text: str, pos: int) -> int:
    n = len(text)
    while pos < n and text[pos] in (" ", "\t", "\u00a0"):
        pos += 1
    return pos


def _read_number_at(text: str, pos: int) -> tuple[str, int] | None:
    n = len(text)
    if pos >= n or not text[pos].isdigit():
        return None
    if pos > 0 and _is_word_char(text[pos - 1]):
        return None

    i = pos
    while i < n and _is_num_char(text[i]):
        i += 1
    while i > pos and not text[i - 1].isdigit():
        i -= 1

    raw_num = text[pos:i]
    if _decimal_number(raw_num) is None:
        return None
    return raw_num, i


def _match_compact_million(
    text: str,
    num_start: int,
    num_end: int,
    raw_num: str,
    million_units: set[str],
    all_units: set[str],
) -> AmountMatch | None:
    if not raw_num.isdigit():
        return None
    major = int(raw_num)

    p = _skip_spaces(text, num_end)
    unit_word, after_unit = _read_alpha_word_at(text, p)
    if unit_word not in million_units:
        return None

    q = _skip_spaces(text, after_unit)
    tail_digits = ""
    while q < len(text) and text[q].isdigit() and len(tail_digits) < 3:
        tail_digits += text[q]
        q += 1

    if not tail_digits:
        return None
    if q < len(text) and text[q].isdigit():
        return None

    after_tail_space = _skip_spaces(text, q)
    next_word, _ = _read_word_at(text, after_tail_space)
    if unit_word == "triệu" and next_word in (all_units | {"nghin", "ngan", "trieu", "tram"}):
        return None

    tail_val = int(tail_digits) * (10 ** (6 - len(tail_digits)))
    total = major * 1_000_000 + tail_val
    return AmountMatch(total, (num_start, q))


def _match_unit_amount(
    text: str,
    num_start: int,
    num_end: int,
    raw_num: str,
    million_units: set[str],
    lit_units: set[str],
    hundred_units: set[str],
    thousand_units: set[str],
    dong_units: set[str],
    all_units: set[str],
) -> tuple[AmountMatch, bool] | None:
    """Return (match, is_lit_unit) if matched."""
    dec_val = _decimal_number(raw_num)
    if dec_val is None:
        return None

    p = _skip_spaces(text, num_end)
    unit_word, after_unit = _read_alpha_word_at(text, p)
    if unit_word not in all_units:
        return None

    is_lit = unit_word in lit_units
    if unit_word in million_units:
        factor = 1_000_000
    elif is_lit:
        factor = 100_000
    elif unit_word in hundred_units:
        factor = 100
    elif unit_word in thousand_units:
        factor = 1_000
    elif unit_word in dong_units:
        factor = 1
    else:
        return None

    amount = dec_val * factor
    if amount > 0 and amount == amount.to_integral_value():
        return AmountMatch(int(amount), (num_start, after_unit)), is_lit
    return AmountMatch(None, (num_start, after_unit), True, ("Số tiền không hợp lệ",)), is_lit


def extract_amount(text: str) -> AmountMatch:
    if not text:
        return AmountMatch(None, None, True, ("Chưa nhận ra số tiền",))

    million_units, lit_units, hundred_units, thousand_units, dong_units, all_units = _load_currency_units()
    date_spans = _find_date_spans(text)
    n = len(text)

    lit_candidates: list[AmountMatch] = []

    i = 0
    while i < n:
        if _in_spans(i, date_spans):
            i += 1
            continue
        num_info = _read_number_at(text, i)
        if num_info is None:
            i += 1
            continue
        raw_num, num_end = num_info

        compact = _match_compact_million(text, i, num_end, raw_num, million_units, all_units)
        if compact is not None:
            return compact

        unit_result = _match_unit_amount(
            text,
            i,
            num_end,
            raw_num,
            million_units,
            lit_units,
            hundred_units,
            thousand_units,
            dong_units,
            all_units,
        )
        if unit_result is not None:
            match_obj, is_lit = unit_result
            if not is_lit:
                return match_obj
            lit_candidates.append(match_obj)

        i = num_end

    # Chỉ dùng đơn vị lit/lít nếu trong câu không có đơn vị X nào khác
    if lit_candidates:
        return lit_candidates[0]

    candidates: list[tuple[int, int, str]] = []
    i = 0
    while i < n:
        num_info = _read_number_at(text, i)
        if num_info is not None:
            raw_num, num_end = num_info
            candidates.append((i, num_end, raw_num))
            i = num_end
        else:
            i += 1

    for start, end, raw_num in reversed(candidates):
        if _in_spans(start, date_spans):
            continue

        prefix = text[:start].rstrip()
        if prefix.endswith(("/", "-")):
            continue

        after_space = _skip_spaces(text, end)
        next_word, _ = _read_word_at(text, after_space)
        if next_word and next_word not in all_units:
            continue

        if len(raw_num) <= 3 and end != n:
            continue

        numeric = _decimal_number(raw_num)
        if numeric is None or numeric <= 0 or numeric != numeric.to_integral_value():
            continue

        amount = int(numeric)
        if amount < 1_000:
            return AmountMatch(
                amount * 1_000,
                (start, end),
                True,
                ("Xác nhận số tiền không có đơn vị",),
            )
        return AmountMatch(
            amount,
            (start, end),
            True,
            ("Xác nhận số tiền không có đơn vị",),
        )

    return AmountMatch(None, None, True, ("Chưa nhận ra số tiền",))