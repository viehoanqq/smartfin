import argparse
import json
from pathlib import Path
from typing import Any

import torch
from torch.utils.data import DataLoader, Dataset
from transformers import AutoModelForTokenClassification, AutoTokenizer, get_linear_schedule_with_warmup

LABEL2ID = {"I-TX": 0, "B-TX": 1}
ID2LABEL = {0: "I-TX", 1: "B-TX"}


def load_jsonl(path: Path) -> list[tuple[list[str], list[str]]]:
    if not path.exists():
        raise FileNotFoundError(f"Không tìm thấy file dữ liệu: {path}")
    samples: list[tuple[list[str], list[str]]] = []
    with path.open("r", encoding="utf-8") as f:
        for line_no, raw in enumerate(f, start=1):
            line = raw.strip()
            if not line:
                continue
            obj = json.loads(line)
            tokens = obj.get("tokens")
            labels = obj.get("labels")
            if not isinstance(tokens, list) or not isinstance(labels, list) or len(tokens) != len(labels):
                raise ValueError(f"Dữ liệu không hợp lệ ở {path}:{line_no} (len tokens != len labels)")
            for lbl in labels:
                if lbl not in LABEL2ID:
                    raise ValueError(f"Nhãn lạ '{lbl}' ở {path}:{line_no} (chỉ nhận B-TX hoặc I-TX)")
            samples.append(([str(t) for t in tokens], [str(l) for l in labels]))
    if not samples:
        raise ValueError(f"File rỗng, không có mẫu nào: {path}")
    return samples


def encode_word_labels(
    tokens: list[str],
    labels: list[str],
    tokenizer: Any,
    max_length: int = 128,
) -> tuple[list[int], list[int], list[int]]:
    bos_id = tokenizer.bos_token_id if tokenizer.bos_token_id is not None else tokenizer.cls_token_id
    eos_id = tokenizer.eos_token_id if tokenizer.eos_token_id is not None else tokenizer.sep_token_id

    input_ids: list[int] = []
    label_ids: list[int] = []

    if bos_id is not None:
        input_ids.append(int(bos_id))
        label_ids.append(-100)

    for word, word_label in zip(tokens, labels):
        sub_ids = tokenizer.encode(word, add_special_tokens=False)
        if not sub_ids:
            continue
        remaining_slots = max_length - len(input_ids) - (1 if eos_id is not None else 0)
        if remaining_slots <= 0:
            break
        sub_ids = sub_ids[:remaining_slots]
        input_ids.extend(int(x) for x in sub_ids)
        label_ids.append(LABEL2ID[word_label])
        if len(sub_ids) > 1:
            label_ids.extend([-100] * (len(sub_ids) - 1))

    if eos_id is not None and len(input_ids) < max_length:
        input_ids.append(int(eos_id))
        label_ids.append(-100)

    attention_mask = [1] * len(input_ids)
    return input_ids, attention_mask, label_ids


class ClauseSplitDataset(Dataset):
    def __init__(
        self,
        samples: list[tuple[list[str], list[str]]],
        tokenizer: Any,
        max_length: int = 128,
    ) -> None:
        self.samples = samples
        self.tokenizer = tokenizer
        self.max_length = max_length

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, idx: int) -> dict[str, torch.Tensor]:
        tokens, labels = self.samples[idx]
        input_ids, attention_mask, label_ids = encode_word_labels(
            tokens, labels, self.tokenizer, max_length=self.max_length
        )
        return {
            "input_ids": torch.tensor(input_ids, dtype=torch.long),
            "attention_mask": torch.tensor(attention_mask, dtype=torch.long),
            "labels": torch.tensor(label_ids, dtype=torch.long),
        }


def collate_batch(batch: list[dict[str, torch.Tensor]], pad_token_id: int) -> dict[str, torch.Tensor]:
    max_len = max(item["input_ids"].size(0) for item in batch)
    batch_size = len(batch)

    input_ids = torch.full((batch_size, max_len), pad_token_id, dtype=torch.long)
    attention_mask = torch.zeros((batch_size, max_len), dtype=torch.long)
    labels = torch.full((batch_size, max_len), -100, dtype=torch.long)

    for i, item in enumerate(batch):
        seq_len = item["input_ids"].size(0)
        input_ids[i, :seq_len] = item["input_ids"]
        attention_mask[i, :seq_len] = item["attention_mask"]
        labels[i, :seq_len] = item["labels"]

    return {
        "input_ids": input_ids,
        "attention_mask": attention_mask,
        "labels": labels,
    }


def evaluate(
    model: AutoModelForTokenClassification,
    loader: DataLoader,
    device: torch.device,
) -> float:
    model.eval()
    correct = 0
    total = 0
    with torch.no_grad():
        for batch in loader:
            inputs = {
                "input_ids": batch["input_ids"].to(device),
                "attention_mask": batch["attention_mask"].to(device),
            }
            gold = batch["labels"].to(device)
            logits = model(**inputs).logits
            preds = logits.argmax(dim=-1)
            mask = gold != -100
            correct += int((preds[mask] == gold[mask]).sum().item())
            total += int(mask.sum().item())
    return (correct / total) if total > 0 else 0.0


def main() -> None:
    parser = argparse.ArgumentParser(description="Train token-classification clause splitter.")
    parser.add_argument("--train-file", type=Path, default=Path("ml/data/clause_split_train.jsonl"))
    parser.add_argument("--val-file", type=Path, default=Path("ml/data/clause_split_val.jsonl"))
    parser.add_argument("--model-name", type=str, default="vinai/phobert-base")
    parser.add_argument("--output-dir", type=Path, default=Path("backend/models/clause_splitter"))
    parser.add_argument("--epochs", type=int, default=4)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--lr", type=float, default=3e-5)
    parser.add_argument("--max-length", type=int, default=128)
    args = parser.parse_args()

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Using device: {device}")

    train_samples = load_jsonl(args.train_file)
    val_samples = load_jsonl(args.val_file)
    print(f"Loaded train={len(train_samples)} samples, val={len(val_samples)} samples")

    tokenizer = AutoTokenizer.from_pretrained(args.model_name)
    model = AutoModelForTokenClassification.from_pretrained(
        args.model_name,
        num_labels=2,
        id2label=ID2LABEL,
        label2id=LABEL2ID,
    ).to(device)

    pad_token_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else 1

    train_ds = ClauseSplitDataset(train_samples, tokenizer, max_length=args.max_length)
    val_ds = ClauseSplitDataset(val_samples, tokenizer, max_length=args.max_length)

    train_loader = DataLoader(
        train_ds,
        batch_size=args.batch_size,
        shuffle=True,
        collate_fn=lambda b: collate_batch(b, pad_token_id),
    )
    val_loader = DataLoader(
        val_ds,
        batch_size=args.batch_size,
        shuffle=False,
        collate_fn=lambda b: collate_batch(b, pad_token_id),
    )

    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    total_steps = len(train_loader) * args.epochs
    scheduler = get_linear_schedule_with_warmup(
        optimizer,
        num_warmup_steps=max(1, total_steps // 10),
        num_training_steps=total_steps,
    )

    best_acc = -1.0
    args.output_dir.mkdir(parents=True, exist_ok=True)

    for epoch in range(1, args.epochs + 1):
        model.train()
        running_loss = 0.0
        for batch in train_loader:
            optimizer.zero_grad()
            outputs = model(
                input_ids=batch["input_ids"].to(device),
                attention_mask=batch["attention_mask"].to(device),
                labels=batch["labels"].to(device),
            )
            loss = outputs.loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            running_loss += float(loss.item())

        avg_loss = running_loss / max(1, len(train_loader))
        val_acc = evaluate(model, val_loader, device)
        print(f"Epoch {epoch}/{args.epochs} - train_loss={avg_loss:.4f} - val_token_acc={val_acc:.4f}")

        if val_acc >= best_acc:
            best_acc = val_acc
            model.save_pretrained(args.output_dir)
            tokenizer.save_pretrained(args.output_dir)

    print(f"Saved best model (val_token_acc={best_acc:.4f}) to: {args.output_dir}")


if __name__ == "__main__":
    main()