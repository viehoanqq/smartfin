"""Diagnostic script: inspect why NLP/AI models fail to load after git clone."""
import importlib.metadata
import importlib.util
import os
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

results: list[tuple[str, str, str, str]] = []


def record(status: str, check: str, detail: str, fix: str = "") -> None:
    results.append((status, check, detail, fix))
    tag = {"OK": "[OK]  ", "WARN": "[WARN]", "FAIL": "[FAIL]"}[status]
    print(f"{tag} {check}: {detail}")
    if fix and status != "OK":
        print(f"       -> Cách sửa: {fix}")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    print("=== KIỂM TRA NGUYÊN NHÂN KHÔNG LOAD MÔ HÌNH NLP SMARTFIN ===")
    print(f"Python     : {sys.executable} ({sys.version.split()[0]})")
    print(f"CWD        : {Path.cwd()}")
    print(f"Backend dir: {BACKEND_DIR}")
    print()

    # 1. Environment & .env checks
    cwd_env = Path.cwd() / ".env"
    backend_env = BACKEND_DIR / ".env"
    if Path.cwd().resolve() != BACKEND_DIR.resolve():
        record(
            "WARN",
            "Thư mục làm việc (CWD)",
            f"Đang chạy từ '{Path.cwd()}', không phải '{BACKEND_DIR}'. Pydantic đọc '.env' tương đối nên dễ bị sai config.",
            f"cd \"{BACKEND_DIR}\" trước khi chạy uvicorn / script.",
        )
    else:
        record("OK", "Thư mục làm việc (CWD)", str(Path.cwd()))

    if not backend_env.exists():
        record(
            "FAIL",
            "Tệp cấu hình backend/.env",
            f"Không tìm thấy {backend_env} (file .env bị .gitignore bỏ qua khi clone).",
            "Copy backend/.env.example thành backend/.env và kiểm tra NLP_ENCODER_DIR, NLP_EXAMPLES_CSV.",
        )
    else:
        record("OK", "Tệp cấu hình backend/.env", str(backend_env))

    settings = None
    try:
        from app.core.config import settings as _settings
        settings = _settings
        record(
            "OK",
            "Nạp Settings",
            f"NLP_ENCODER_DIR={settings.NLP_ENCODER_DIR!r}, NLP_EXAMPLES_CSV={settings.NLP_EXAMPLES_CSV!r}, "
            f"K={settings.NLP_CATEGORY_K}, THRESHOLD={settings.NLP_CATEGORY_THRESHOLD}",
        )
    except Exception as exc:
        record("FAIL", "Nạp Settings (app.core.config)", f"{type(exc).__name__}: {exc}")

    print()
    # 2. Python AI dependencies
    ai_pkgs = [
        ("numpy", "numpy"),
        ("sklearn", "scikit-learn"),
        ("torch", "torch"),
        ("sentence_transformers", "sentence-transformers"),
        ("underthesea", "underthesea"),
        ("py_vncorenlp", "py_vncorenlp"),
        ("jnius", "pyjnius"),
        ("phonlp", "phonlp (tùy chọn NER)"),
    ]
    missing_pkgs = []
    for mod, label in ai_pkgs:
        # Không import trực tiếp `jnius` trước khi gọi VnCoreNLP vì sẽ khởi động JVM sớm làm VnCoreNLP không nạp được JAR
        spec = importlib.util.find_spec(mod)
        if spec is None:
            status = "WARN" if mod == "phonlp" else "FAIL"
            if status == "FAIL":
                missing_pkgs.append(label)
            record(
                status,
                f"Thư viện {label}",
                f"Chưa cài gói '{mod}'",
                "Chạy trong backend venv: pip install -r requirements-ai.txt",
            )
            continue
        try:
            ver = importlib.metadata.version("pyjnius" if mod == "jnius" else mod)
        except Exception:
            ver = "installed"
        record("OK", f"Thư viện {label}", str(ver))

    print()
    # 3. Java JDK & JAVA_HOME
    java_home = os.environ.get("JAVA_HOME", "").strip()
    java_bin = shutil.which("java")
    if not java_home:
        record(
            "FAIL",
            "Biến môi trường JAVA_HOME",
            "JAVA_HOME chưa được thiết lập (PyJNIus/VnCoreNLP bắt buộc biến này ngay cả khi có java trên PATH).",
            'Đặt JAVA_HOME trỏ tới thư mục JDK gốc (vd PowerShell: $env:JAVA_HOME="C:\\Program Files\\Java\\jdk-17"), không trỏ vào \\bin.',
        )
    else:
        jh_path = Path(java_home)
        if not jh_path.is_dir():
            record("FAIL", "Biến môi trường JAVA_HOME", f"Thư mục không tồn tại: {java_home}", "Sửa JAVA_HOME trỏ đúng thư mục cài JDK.")
        elif jh_path.name.lower() == "bin":
            record("FAIL", "Biến môi trường JAVA_HOME", f"JAVA_HOME đang trỏ nhầm vào thư mục bin: {java_home}", f"Đặt thành thư mục cha: {jh_path.parent}")
        else:
            record("OK", "Biến môi trường JAVA_HOME", java_home)

    if not java_bin:
        record("FAIL", "Lệnh java trên PATH", "Không tìm thấy java.exe / java.", "Cài JDK 11/17 và thêm %JAVA_HOME%\\bin vào PATH.")
    else:
        proc = subprocess.run([java_bin, "-version"], capture_output=True, text=True)
        first_line = (proc.stderr or proc.stdout).splitlines()[0] if (proc.stderr or proc.stdout) else "OK"
        record("OK", "Phiên bản Java", f"{java_bin} ({first_line})")

    print()
    # 4. Data files under ml/
    kw_path = ROOT_DIR / "ml" / "data" / "txn_type_keywords.json"
    if not kw_path.exists():
        record(
            "FAIL",
            "Dữ liệu luật ml/data/",
            f"Không tìm thấy {kw_path} (nếu chạy trong Docker container chỉ mount ./backend:/app thì thiếu thư mục ../ml).",
            "Chạy backend bằng venv trên host từ SmartFin/backend hoặc mount thêm ./ml:/ml trong docker-compose.yml.",
        )
    else:
        record("OK", "Từ khóa parser (ml/data)", str(kw_path))

    if settings is not None:
        cfg_ex = Path(settings.NLP_EXAMPLES_CSV) if settings.NLP_EXAMPLES_CSV else Path("ml/data/category_examples.csv")
        ex_path = cfg_ex if cfg_ex.is_absolute() else ROOT_DIR / cfg_ex
        if not ex_path.exists():
            record(
                "FAIL",
                "Kho câu mẫu NLP_EXAMPLES_CSV",
                f"Không tìm thấy tệp câu mẫu: {ex_path}",
                "Kiểm tra NLP_EXAMPLES_CSV trong backend/.env (mặc định ml/data/runs/run1/train.csv) và chắc chắn thư mục ml/ có mặt.",
            )
        else:
            record("OK", "Kho câu mẫu NLP_EXAMPLES_CSV", f"{ex_path} ({ex_path.stat().st_size:,} bytes)")

    print()
    # 5. Model weights under backend/models/ (gitignored!)
    models_root = BACKEND_DIR / "models"
    if not models_root.exists():
        record(
            "FAIL",
            "Thư mục backend/models/",
            f"Thư mục {models_root} chưa tồn tại (đã bị .gitignore loại khỏi Git).",
            "Chép bộ mô hình (vncorenlp, biencoder_run1_e3_b16) vào SmartFin/backend/models/ từ máy nguồn hoặc chạy pipeline train.",
        )
    else:
        record("OK", "Thư mục backend/models/", str(models_root))

    vncore_dir = models_root / "vncorenlp"
    jar_ok = (vncore_dir / "VnCoreNLP-1.2.jar").exists()
    rdr_ok = (vncore_dir / "models" / "wordsegmenter" / "wordsegmenter.rdr").exists()
    if not (jar_ok and rdr_ok):
        record(
            "FAIL",
            "Trọng số VnCoreNLP",
            f"Thiếu file trong {vncore_dir} (jar={jar_ok}, wordsegmenter.rdr={rdr_ok}).",
            "Tải VnCoreNLP-1.2.jar và wordsegmenter.rdr vào backend/models/vncorenlp/.",
        )
    else:
        record("OK", "Trọng số VnCoreNLP", str(vncore_dir))

    try:
        from app.ai.classifier.encoder import selected_model_dir
        enc_dir = selected_model_dir().resolve()
    except Exception:
        enc_name = settings.NLP_ENCODER_DIR if (settings and settings.NLP_ENCODER_DIR) else "biencoder"
        enc_dir = (models_root / enc_name).resolve()

    mod_json = enc_dir / "modules.json"
    weights_ok = (enc_dir / "model.safetensors").exists() or (enc_dir / "pytorch_model.bin").exists()
    if not mod_json.exists() or not weights_ok:
        record(
            "FAIL",
            "Trọng số Bi-Encoder",
            f"Không hợp lệ tại {enc_dir} (modules.json={mod_json.exists()}, weights={weights_ok}).",
            "Kiểm tra NLP_ENCODER_DIR trong backend/.env (vd: models/biencoder_run1_e3_b16) và giải nén/chép đủ file model.",
        )
    else:
        record("OK", "Trọng số Bi-Encoder", str(enc_dir))

    ner_enabled = os.getenv("NLP_ENABLE_NER", "false").lower() == "true"
    phonlp_ready = (models_root / "phonlp" / ".ready").exists()
    splitter_ready = (models_root / "clause_splitter" / "config.json").exists()
    record(
        "OK" if phonlp_ready or not ner_enabled else "WARN",
        "PhoNLP NER (tùy chọn)",
        f"NLP_ENABLE_NER={ner_enabled}, phonlp/.ready={phonlp_ready}",
        "Tải phonlp hoặc tắt NLP_ENABLE_NER=false." if ner_enabled and not phonlp_ready else "",
    )
    record(
        "OK" if splitter_ready else "WARN",
        "PhoBERT Clause Splitter (tùy chọn)",
        f"clause_splitter/config.json={splitter_ready} (nếu False sẽ tự dùng _split_with_rules fallback).",
    )

    print()
    # 6. Live load & warm_up without swallowing tracebacks
    can_try_load = not any(s == "FAIL" and "Thư viện" in c for s, c, _, _ in results)
    if not can_try_load:
        record("FAIL", "Nạp thử pipeline thực tế", "Bỏ qua do còn thiếu gói Python AI trong requirements-ai.txt.")
    else:
        try:
            from app.ai.classifier.segmenter import get_segmenter, segment
            seg = get_segmenter()
            if seg is None:
                record("FAIL", "Load VnCoreNLP (get_segmenter)", "Trả về None do thiếu file model VnCoreNLP.")
            else:
                out_seg = segment("Hôm qua ăn phở 45k")
                record("OK", "Load & chạy VnCoreNLP", f"Output: '{out_seg}'")
        except Exception as exc:
            record("FAIL", "Load VnCoreNLP (get_segmenter)", f"{type(exc).__name__}: {exc}")
            traceback.print_exc()

        try:
            from app.ai.classifier.encoder import encode, get_encoder
            enc = get_encoder()
            if enc is None:
                record("FAIL", "Load Bi-Encoder (get_encoder)", "Trả về None do thiếu modules.json.")
            else:
                vec = encode(["ăn_phở"])
                record("OK", "Load & chạy Bi-Encoder", f"Vector shape={vec.shape}, norm={float((vec[0]**2).sum()**0.5):.3f}")
        except Exception as exc:
            record("FAIL", "Load Bi-Encoder (get_encoder)", f"{type(exc).__name__}: {exc}")
            traceback.print_exc()

        try:
            from app.ai.classifier.service import get_classifier
            clf = get_classifier()
            clf.warm_up()
            if clf.available():
                rows, vecs = clf._base_examples()
                record("OK", "CategoryClassifier.warm_up()", f"ready=True, loaded {len(rows)} câu mẫu, matrix={vecs.shape}")
            else:
                record("FAIL", "CategoryClassifier.warm_up()", "ready=False (kiểm tra lỗi chi tiết phía trên hoặc quyền ghi backend/models/.cache).")
        except Exception as exc:
            record("FAIL", "CategoryClassifier.warm_up()", f"{type(exc).__name__}: {exc}")
            traceback.print_exc()

    print()
    fails = [r for r in results if r[0] == "FAIL"]
    warns = [r for r in results if r[0] == "WARN"]
    print(f"=== TỔNG KẾT: {len(fails)} lỗi (FAIL), {len(warns)} cảnh báo (WARN) ===")
    if fails:
        print("Các mục FAIL cần xử lý trước khi chạy AI:")
        for idx, (_, check, detail, fix) in enumerate(fails, 1):
            print(f"  {idx}. {check}: {detail}")
            if fix:
                print(f"     -> {fix}")
        return 1
    print("Tất cả điều kiện tải mô hình NLP đều sẵn sàng!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
