"""Lossless-enough normalization for matching; callers retain raw text separately."""
from functools import lru_cache
import json
from pathlib import Path
import unicodedata

PROJECT_ROOT = Path(__file__).resolve().parents[4]
ABBREVIATIONS_PATH = PROJECT_ROOT / "ml" / "data" / "abbreviations.json"


@lru_cache(maxsize=1)
def _load_abbreviations() -> dict[str, str]:
    if not ABBREVIATIONS_PATH.exists():
        return {}
    try:
        raw = json.loads(ABBREVIATIONS_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {
                str(k).strip().lower(): str(v).strip().lower()
                for k, v in raw.items()
                if str(k).strip() and str(v).strip()
            }
    except Exception:
        pass
    return {}


def _clean_unicode_and_whitespace(text: str) -> str:
    normalized = unicodedata.normalize("NFC", text or "").lower()
    lines = [" ".join(line.split()) for line in normalized.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _replace_lexicon_words(line: str, abbr: dict[str, str]) -> str:
    if not line or not abbr:
        return line

    # Sắp xếp key dài trước để ưu tiên cụm từ nhiều từ nếu có
    keys = sorted(abbr.keys(), key=len, reverse=True)
    out: list[str] = []
    i = 0
    n = len(line)

    while i < n:
        matched_key: str | None = None
        for key in keys:
            klen = len(key)
            if i + klen <= n and line[i : i + klen] == key:
                left_ok = i == 0 or not _is_word_char(line[i - 1])
                right_ok = (i + klen == n) or not _is_word_char(line[i + klen])
                if left_ok and right_ok:
                    matched_key = key
                    break

        if matched_key is not None:
            out.append(abbr[matched_key])
            i += len(matched_key)
        else:
            out.append(line[i])
            i += 1

    return "".join(out)


@lru_cache(maxsize=2048)
def normalize(text: str) -> str:
    """Normalize text while keeping amounts/punctuation intact and mapping abbreviations."""
    cleaned = _clean_unicode_and_whitespace(text)
    if not cleaned:
        return ""

    abbr = _load_abbreviations()
    if not abbr:
        return cleaned

    out_lines = [_replace_lexicon_words(line, abbr) for line in cleaned.split("\n")]
    return "\n".join(out_lines).strip()


@lru_cache(maxsize=2048)
def normalize_for_model(text: str) -> str:
    """Optional tone normalization after amount/date extraction, before model inference."""
    value = normalize(text)
    if not value:
        return ""

    try:
        from underthesea import text_normalize
    except Exception:
        return value

    tone_normalized = _clean_unicode_and_whitespace(str(text_normalize(value)))
    if not tone_normalized:
        return value
    return normalize(tone_normalized)