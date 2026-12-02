"""User-isolated category suggestions; models load only when installed locally."""
import csv
import hashlib
import logging
from functools import lru_cache
from pathlib import Path

import numpy as np
from sqlalchemy.orm import Session

from app.core.config import settings
from app.ai.classifier.encoder import encode, get_encoder, selected_model_dir
from app.ai.classifier.knn import rank
from app.ai.classifier.segmenter import segment, get_segmenter
from app.ai.nlp_parser.normalizer import normalize, normalize_for_model
from app.ai.nlp_parser.parser import parse_transactions
from app.models.domain import Category, NLPFeedback

LOGGER = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[4]
_configured_examples = (
    Path(settings.NLP_EXAMPLES_CSV)
    if settings.NLP_EXAMPLES_CSV
    else Path("ml/data/category_examples.csv")
)
EXAMPLES = _configured_examples if _configured_examples.is_absolute() else ROOT / _configured_examples
THRESHOLD = settings.NLP_CATEGORY_THRESHOLD
K_NEIGHBORS = max(1, settings.NLP_CATEGORY_K)
CACHE_DIR = Path(__file__).resolve().parents[3] / "models" / ".cache"

INCOME_CATEGORY_NAMES = frozenset({
    "Lương", "Thưởng", "Thu nợ", "Thu nhập khác", "Hoàn tiền", "Thu nhập",
})
SAVING_CATEGORY_NAMES = frozenset({"Tiết kiệm"})

ALLOWED_TYPES_BY_TXN = {
    "expense": frozenset({"expense"}),
    "income": frozenset({"income"}),
    "saving": frozenset({"saving"}),
    None: frozenset({"expense", "income"}),
}

DEFAULT_CATEGORY_BY_TXN_TYPE = {
    "income": ("income", "Thu nhập"),
    "saving": ("saving", "Tiết kiệm"),
}

CATEGORY_ALIASES = {
    "Thu nhập khác": ("Thu nhập khác", "Hoàn tiền", "Thu nhập"),
    "Hoàn tiền": ("Hoàn tiền", "Thu nhập khác", "Thu nhập"),
    "Lương": ("Lương", "Thu nhập"),
    "Thưởng": ("Thưởng", "Thu nhập"),
    "Thu nợ": ("Thu nợ", "Thu nhập"),
}


def _category_type(category: Category) -> str | None:
    raw_type = getattr(category, "type", None)
    if raw_type in ("income", "expense", "saving"):
        return raw_type
    if category.name in INCOME_CATEGORY_NAMES:
        return "income"
    if category.name in SAVING_CATEGORY_NAMES:
        return "saving"
    return "expense"


def infer_txn_type(category: Category) -> str | None:
    return _category_type(category)


def _resolve_category_id(category_name: str, categories: dict[str, Category]) -> int | None:
    for candidate in CATEGORY_ALIASES.get(category_name, (category_name,)):
        cat = categories.get(candidate)
        if cat is not None:
            return cat.id
    return None


def _cache_file_for_base() -> Path:
    model_dir = selected_model_dir().resolve()
    weights = model_dir / "model.safetensors"
    model_stat = weights.stat() if weights.exists() else model_dir.stat()
    ex_stat = EXAMPLES.resolve().stat()
    signature = "|".join([
        str(model_dir), str(model_stat.st_mtime_ns), str(model_stat.st_size),
        str(EXAMPLES.resolve()), str(ex_stat.st_mtime_ns), str(ex_stat.st_size),
    ])
    digest = hashlib.sha256(signature.encode("utf-8")).hexdigest()[:16]
    return CACHE_DIR / f"base_vectors_{digest}.npz"


def prepare_note(text: str) -> str:
    return segment(normalize_for_model(text))


class CategoryClassifier:
    def __init__(self):
        self._base = None
        self._user_cache = {}
        self.ready = False

    def warm_up(self):
        """Load Java and Torch in the server startup thread, never in request workers."""
        try:
            if get_segmenter() is None or get_encoder() is None or not EXAMPLES.exists():
                self.ready = False
                return
            self._base_examples()
            self.ready = True
        except Exception:
            self.ready = False
            LOGGER.exception("NLP model khởi tạo lỗi; parser luật vẫn hoạt động")

    def available(self) -> bool:
        return self.ready

    def _base_examples(self):
        if self._base is None:
            with EXAMPLES.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            cache_path = _cache_file_for_base()
            vectors = None
            if cache_path.exists():
                try:
                    with np.load(cache_path) as data:
                        cached = data["vectors"]
                    if len(cached) == len(rows):
                        vectors = cached
                except Exception:
                    LOGGER.warning("Không đọc được cache vector NLP; sẽ tính lại")
            if vectors is None:
                texts = [prepare_note(row["text"]) for row in rows]
                vectors = encode(texts)
                try:
                    CACHE_DIR.mkdir(parents=True, exist_ok=True)
                    np.savez_compressed(cache_path, vectors=vectors.astype(np.float32))
                except Exception:
                    LOGGER.warning("Không ghi được cache vector NLP; vẫn tiếp tục chạy")
            self._base = (rows, vectors)
        return self._base

    def invalidate_user(self, user_id: int):
        self._user_cache.pop(user_id, None)

    def _feedback_examples(self, db: Session, user_id: int):
        if user_id not in self._user_cache:
            rows = db.query(NLPFeedback).filter(NLPFeedback.user_id == user_id).order_by(NLPFeedback.id).all()
            examples = []
            for row in rows:
                category_id = (row.corrected_json or {}).get("category_id")
                if category_id:
                    note = parse_transactions(row.raw_text, [])["drafts"]
                    examples.append((note[0]["note"] if note else row.raw_text, int(category_id)))
            vectors = encode([prepare_note(text) for text, _ in examples]) if examples else np.empty((0, 768))
            self._user_cache[user_id] = (examples, vectors)
        return self._user_cache[user_id]

    def predict(self, note: str, db: Session, user_id: int, txn_type: str | None = None):
        if not self.available() or not EXAMPLES.exists():
            return None
        try:
            visible_cats = db.query(Category).filter(Category.is_hidden.is_(False)).all()
            allowed_types = ALLOWED_TYPES_BY_TXN.get(txn_type, frozenset({"expense", "income", "saving"}))
            allowed_cats = [cat for cat in visible_cats if _category_type(cat) in allowed_types]
            if not allowed_cats:
                return None

            def _default_response(spec):
                inferred, preferred_name = spec
                default_cat = next(
                    (cat for cat in allowed_cats if cat.name == preferred_name),
                    allowed_cats[0],
                )
                return {
                    "category_id": default_cat.id,
                    "score": 1.0,
                    "inferred_type": inferred,
                    "suggestions": [
                        {
                            "category_id": default_cat.id,
                            "category_name": default_cat.name,
                            "score": 1.0,
                        }
                    ],
                }

            # Saving hoặc trường hợp DB chỉ bật đúng 1 danh mục hợp lệ (ví dụ chỉ bật "Thu nhập")
            default_spec = DEFAULT_CATEGORY_BY_TXN_TYPE.get(txn_type)
            if default_spec is not None and (txn_type == "saving" or len(allowed_cats) == 1):
                return _default_response(default_spec)

            categories_by_name = {cat.name: cat for cat in allowed_cats}
            by_id = {cat.id: cat for cat in allowed_cats}

            rows, base_vectors = self._base_examples()
            labels = []
            base_indices = []
            for i, row in enumerate(rows):
                cat_id = _resolve_category_id(row["category_name"], categories_by_name)
                if cat_id is not None:
                    labels.append(cat_id)
                    base_indices.append(i)

            examples, user_vectors = self._feedback_examples(db, user_id)
            feedback_indices = [
                i for i, (_, cat_id) in enumerate(examples)
                if cat_id in by_id
            ]

            exact = next(
                (examples[i][1] for i in reversed(feedback_indices)
                 if normalize(examples[i][0]) == normalize(note)),
                None,
            )
            if exact is not None:
                matched_cat = by_id[exact]
                return {
                    "category_id": exact,
                    "score": 1.0,
                    "inferred_type": infer_txn_type(matched_cat),
                    "suggestions": [{"category_id": exact, "category_name": matched_cat.name, "score": 1.0}],
                }

            if feedback_indices:
                vectors = (
                    np.vstack([base_vectors[base_indices], user_vectors[feedback_indices]])
                    if base_indices else user_vectors[feedback_indices]
                )
                labels.extend(examples[i][1] for i in feedback_indices)
            elif base_indices:
                vectors = base_vectors[base_indices]
            elif default_spec is not None:
                return _default_response(default_spec)
            else:
                return None

            query = encode([prepare_note(note)])[0]
            ranked = rank(query, vectors, labels, k=min(K_NEIGHBORS, len(labels)))
            suggestions = [
                {"category_id": cat_id, "category_name": by_id[cat_id].name, "score": round(score, 4)}
                for cat_id, score, _ in ranked[:3] if cat_id in by_id
            ]
            if not suggestions:
                return None

            first = suggestions[0]
            selected_id = first["category_id"] if first["score"] >= THRESHOLD else None
            selected_cat = by_id[selected_id] if selected_id is not None else None
            return {
                "category_id": selected_id,
                "score": first["score"],
                "inferred_type": infer_txn_type(selected_cat) if selected_cat is not None else None,
                "suggestions": suggestions,
            }
        except Exception:
            LOGGER.exception("Lỗi phân loại danh mục; trả bản nháp để người dùng tự chọn")
            return None


@lru_cache(maxsize=1)
def get_classifier():
    return CategoryClassifier()