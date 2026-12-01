"""Compose deterministic rules into drafts. No database writes or models."""

from datetime import datetime
from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from .amount import extract_amount
from .normalizer import normalize
from .splitter import split_transactions
from .time_parser import parse_time
from .wallet_matcher import match_wallet

PROJECT_ROOT = Path(__file__).resolve().parents[4]
TXN_KEYWORDS_PATH = PROJECT_ROOT / "ml" / "data" / "txn_type_keywords.json"


@lru_cache(maxsize=1)
def _load_txn_keywords() -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    if not TXN_KEYWORDS_PATH.exists():
        return (), (), ()
    try:
        data = json.loads(TXN_KEYWORDS_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return (), (), ()
        saving = tuple(
            str(item).strip().lower()
            for item in data.get("saving", [])
            if str(item).strip()
        )
        income = tuple(
            str(item).strip().lower()
            for item in data.get("income", [])
            if str(item).strip()
        )
        expense = tuple(
            str(item).strip().lower()
            for item in data.get("expense", [])
            if str(item).strip()
        )
        return (
            tuple(sorted(set(saving), key=len, reverse=True)),
            tuple(sorted(set(income), key=len, reverse=True)),
            tuple(sorted(set(expense), key=len, reverse=True)),
        )
    except Exception:
        return (), (), ()


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _find_phrase_spans(text: str, phrases: tuple[str, ...]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    n = len(text)
    if n == 0 or not phrases:
        return spans

    i = 0
    while i < n:
        matched_len = 0
        for phrase in phrases:
            plen = len(phrase)
            if i + plen <= n and text[i : i + plen] == phrase:
                left_ok = i == 0 or not _is_word_char(text[i - 1])
                right_ok = (i + plen == n) or not _is_word_char(text[i + plen])
                if left_ok and right_ok:
                    matched_len = plen
                    break
        if matched_len > 0:
            spans.append((i, i + matched_len))
            i += matched_len
        else:
            i += 1
    return spans


def _blank_out_spans(text: str, spans: list[tuple[int, int]]) -> str:
    if not spans:
        return text
    chars = list(text)
    for start, end in spans:
        for idx in range(start, end):
            chars[idx] = " "
    return "".join(chars)


def _clean_note(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip(" ,;.-")


def parse_transactions(
    text: str,
    wallets: list[Mapping[str, Any]],
    now: datetime | None = None,
    default_wallet_id: int | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Return drafts matching the planned response shape; the caller supplies owned wallets."""
    if not text or not text.strip():
        return {"drafts": []}

    now = now or datetime.now(ZoneInfo("Asia/Bangkok"))
    split = split_transactions(text)
    saving_phrases, income_phrases, expense_phrases = _load_txn_keywords()

    drafts = []
    inherited_date = None
    for raw_clause in split.clauses:
        normalized = normalize(raw_clause)
        amount = extract_amount(normalized)
        remaining = normalized
        if amount.span:
            remaining = normalized[: amount.span[0]] + " " + normalized[amount.span[1] :]

        when = parse_time(remaining, now)
        txn_date = when.value if when.explicit or inherited_date is None else inherited_date
        if when.explicit:
            inherited_date = txn_date

        wallet = match_wallet(when.remaining, wallets, default_wallet_id)
        note = _clean_note(wallet.remaining)

        saving_spans = _find_phrase_spans(note, saving_phrases)
        after_saving = _blank_out_spans(note, saving_spans)

        income_spans = _find_phrase_spans(after_saving, income_phrases)
        after_income = _blank_out_spans(after_saving, income_spans)

        is_saving = bool(saving_spans)
        is_income = bool(income_spans)
        is_expense = bool(_find_phrase_spans(after_income, expense_phrases))

        warnings = (
            list(split.warnings)
            + list(amount.warnings)
            + list(when.warnings)
            + list(wallet.warnings)
        )
        if is_saving and not is_income and not is_expense:
            txn_type = "saving"
        elif is_income and not is_expense and not is_saving:
            txn_type = "income"
        elif is_expense and not is_income and not is_saving:
            txn_type = "expense"
        elif is_saving:
            txn_type = "saving"
        elif is_income:
            txn_type = "income"
        elif is_expense:
            txn_type = "expense"
        else:
            txn_type = None
            warnings.append("Chọn loại thu hoặc chi")

        if amount.value is None:
            warnings.append("Nhập số tiền")
        warnings.append("Chọn danh mục")

        drafts.append(
            {
                "raw_text": raw_clause.strip(),
                "type": txn_type,
                "amount": amount.value,
                "txn_date": txn_date.isoformat(),
                "wallet_id": wallet.wallet_id,
                "category_id": None,
                "note": note,
                "confidence": None,
                "needs_confirmation": amount.needs_confirmation
                or txn_type is None
                or bool(when.warnings)
                or wallet.wallet_id is None,
                "warnings": list(dict.fromkeys(warnings)),
            }
        )
    return {"drafts": drafts}