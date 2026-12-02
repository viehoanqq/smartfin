"""Split multi-transaction text using a trained NLP token-classification model."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re

from .amount import extract_amount

MODEL_DIR = Path(__file__).resolve().parents[3] / "models" / "clause_splitter"
WARNING_UNCLEAR = "Có dấu phân cách chưa rõ là hai giao dịch; hãy kiểm tra bản nháp"


@dataclass(frozen=True)
class SplitResult:
    clauses: list[str]
    warnings: list[str]


def _count_amounts(text: str) -> int:
    return len(
        re.findall(
            r"(?:\d+[.,]?\d*)\s*(?:k|nghìn|ngàn|tr|triệu|đ|vnd|m)\b",
            text,
            re.IGNORECASE,
        )
    )


def _has_ambiguous_separator(text: str) -> bool:
    for idx, ch in enumerate(text):
        if ch in {";", "\n"}:
            return True
        if ch == ",":
            is_decimal = (
                0 < idx < len(text) - 1
                and text[idx - 1].isdigit()
                and text[idx + 1].isdigit()
            )
            if not is_decimal:
                return True
    return False


def _has_trained_model() -> bool:
    return (MODEL_DIR / "config.json").exists()


def _split_with_rules(text: str) -> list[str]:
    """Deterministic fallback splitter when clause_splitter model weights are unavailable."""
    punctuation_chunks = [
        chunk.strip(" ,;")
        for chunk in re.split(r"(?:\r?\n|;|(?<!\d),|,(?!\d))+", text)
        if chunk.strip(" ,;")
    ]
    if not punctuation_chunks:
        return [text]

    delimiters = [
        re.compile(r"\s+(?:[-+/])\s+"),
        re.compile(
            r"\s+(?:sau đó|xong rồi|xong|rồi|tiện thể|ngoài ra|cộng thêm|với lại|nhưng mà|nhưng|kế tiếp|với|và)\s+",
            re.IGNORECASE,
        ),
    ]
    chunks = punctuation_chunks
    for pattern in delimiters:
        next_chunks: list[str] = []
        for chunk in chunks:
            if _count_amounts(chunk) <= 1:
                next_chunks.append(chunk)
                continue
            pieces = [p.strip(" ,;") for p in pattern.split(chunk) if p.strip(" ,;")]
            if len(pieces) > 1 and sum(1 for p in pieces if extract_amount(p).value is not None) >= 2:
                next_chunks.extend(pieces)
            else:
                next_chunks.append(chunk)
        chunks = next_chunks

    return chunks or [text]


@lru_cache(maxsize=1)
def _load_nlp_splitter():
    if not (MODEL_DIR / "config.json").exists():
        raise FileNotFoundError(
            f"Chưa tìm thấy model clause_splitter tại {MODEL_DIR}. Hãy chạy ml/train_clause_splitter.py trước."
        )

    import torch
    from transformers import AutoModelForTokenClassification, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(MODEL_DIR)
    model = AutoModelForTokenClassification.from_pretrained(MODEL_DIR)
    model.eval()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)
    return tokenizer, model, device


def _predict_with_model(text: str) -> list[str]:
    import torch

    tokenizer, model, device = _load_nlp_splitter()
    tokens = text.split()
    if len(tokens) < 2:
        return [text]

    bos_id = tokenizer.bos_token_id if tokenizer.bos_token_id is not None else tokenizer.cls_token_id
    eos_id = tokenizer.eos_token_id if tokenizer.eos_token_id is not None else tokenizer.sep_token_id
    max_length = 128

    input_ids: list[int] = []
    word_start_positions: list[int | None] = []

    if bos_id is not None:
        input_ids.append(int(bos_id))

    for word in tokens:
        sub_ids = tokenizer.encode(word, add_special_tokens=False)
        if not sub_ids:
            word_start_positions.append(None)
            continue
        remaining_slots = max_length - len(input_ids) - (1 if eos_id is not None else 0)
        if remaining_slots <= 0:
            word_start_positions.append(None)
            continue
        sub_ids = sub_ids[:remaining_slots]
        word_start_positions.append(len(input_ids))
        input_ids.extend(int(x) for x in sub_ids)

    if eos_id is not None and len(input_ids) < max_length:
        input_ids.append(int(eos_id))

    attention_mask = [1] * len(input_ids)
    inputs = {
        "input_ids": torch.tensor([input_ids], dtype=torch.long, device=device),
        "attention_mask": torch.tensor([attention_mask], dtype=torch.long, device=device),
    }

    with torch.no_grad():
        logits = model(**inputs).logits[0]
        pred_ids = logits.argmax(dim=-1).tolist()

    id2label = model.config.id2label
    split_indices: list[int] = []

    for word_idx in range(1, len(tokens)):
        pos = word_start_positions[word_idx]
        if pos is None or pos >= len(pred_ids):
            continue
        label = id2label.get(pred_ids[pos], "")
        if label.upper().startswith("B-"):
            split_indices.append(word_idx)

    if not split_indices:
        return [text]

    clauses: list[str] = []
    start = 0
    for idx in sorted(set(split_indices)):
        chunk = " ".join(tokens[start:idx]).strip(" ,;")
        if chunk:
            clauses.append(chunk)
        start = idx

    tail = " ".join(tokens[start:]).strip(" ,;")
    if tail:
        clauses.append(tail)

    return clauses or [text]


def _postprocess_clauses(candidates: list[str]) -> SplitResult:
    if len(candidates) <= 1:
        return SplitResult(candidates, [])

    warnings: list[str] = []
    merged: list[str] = []

    for clause in candidates:
        cleaned = clause.strip()
        if not cleaned:
            continue
        if extract_amount(cleaned).value is not None:
            merged.append(cleaned)
        else:
            warnings.append(WARNING_UNCLEAR)
            if merged:
                merged[-1] = f"{merged[-1]} {cleaned}".strip()
            else:
                merged.append(cleaned)

    return SplitResult(merged or candidates, list(dict.fromkeys(warnings)))


def split_transactions(text: str) -> SplitResult:
    text = (text or "").strip()
    if not text:
        return SplitResult([], [])

    if _count_amounts(text) <= 1:
        warnings = [WARNING_UNCLEAR] if _has_ambiguous_separator(text) else []
        return SplitResult([text], warnings)

    clauses = _predict_with_model(text) if _has_trained_model() else _split_with_rules(text)
    return _postprocess_clauses(clauses)