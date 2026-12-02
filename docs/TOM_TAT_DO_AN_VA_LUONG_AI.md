# Tóm tắt Đồ án Chuyên ngành SmartFin & Các Luồng Xử lý Chính (Trọng tâm AI)

> **Đề tài:** Xây dựng hệ thống quản lý tài chính cá nhân tích hợp Trí tuệ nhân tạo và Xử lý ngôn ngữ tự nhiên (**SmartFin**)  
> **Nhóm thực hiện (Trường Đại học Sài Gòn):** Nguyễn Việt Hoàng (`3122560022` — DKP1221), Trần Kim Minh (`3122410244` — DCT1222), Trần Thao (`3123410339` — DCT1233)  
> **Cập nhật theo mã nguồn hiện tại (nhánh `hoang2`, sau hợp nhất commit `fae1e5c` và bản vá đồng bộ)**

---

## 1. Tổng quan dự án SmartFin

**SmartFin** là ứng dụng web quản lý tài chính cá nhân toàn diện, tập trung giải quyết bài toán ghi chép thu chi nhanh bằng tiếng Việt tự nhiên ("ăn sáng 35k", "nhận lương 10 triệu", "bỏ ống heo tiết kiệm 500k"), hỏi đáp tài chính cá nhân hóa qua Trợ lý ảo, và phân tích dự báo/cảnh báo chi tiêu thông minh.

### 1.1. Ngăn xếp công nghệ thực tế

| Lớp / Thành phần | Công nghệ & Thư viện đã cài đặt | Vai trò chính |
|---|---|---|
| **Frontend (SPA)** | React `19.2.8`, Vite `8.3.0`, React Router `7.18.4`, Tailwind CSS `3.4.19`, Recharts `3.10.1`, Axios `1.20.0`, Lucide React `1.53.0` | Dashboard, nhập liệu NLP kèm xem trước bản nháp, Chatbot nổi đa phiên, Phân tích thông minh (`Analytics.jsx`), Quản lý Ví/Ngân sách/Tiết kiệm/Giao dịch & trang Quản trị |
| **Backend API** | FastAPI (`>=0.115.0`), Uvicorn, Pydantic v2 (`>=2.9.2`), SQLAlchemy (`>=2.0.35`), Alembic (`>=1.13.3`) | Cung cấp REST API chuẩn hóa `/api/v1/*`, xác thực JWT (`python-jose`, `passlib/bcrypt`), thực thi quy tắc nghiệp vụ nguyên tử |
| **Cơ sở dữ liệu** | PostgreSQL (`pgvector:v0.5.0` trong Docker / PostgreSQL 15–16) + tiện ích `pgvector` (`Vector(768)`) | Lưu trữ 12 bảng dữ liệu nghiệp vụ, lịch sử hội thoại AI, phản hồi NLP và vector ngữ nghĩa danh mục |
| **AI — NLP tiếng Việt** | `py_vncorenlp 0.1.4` (`VnCoreNLP-1.2.jar` — `RDRSegmenter`), `underthesea 9.5.0`, `sentence-transformers 6.3.0` (`bkai-foundation-models/vietnamese-bi-encoder` fine-tuned `biencoder_run1_e3_b16`), `scikit-learn 1.9.1`, `numpy 2.5.3`, `phonlp 0.3.5` (tùy chọn), `Decimal` | Tách vế đa giao dịch, chuẩn hóa từ viết tắt/Unicode, trích số tiền/ngày/ví/loại giao dịch bằng luật, phân loại danh mục bằng Bi-Encoder + Cosine k-NN và học phản hồi người dùng |
| **AI — Chatbot** | Google Gemini REST API (`gemini-flash-latest`, fallback `gemini-flash-lite-latest`, qua `httpx`) + SQL Context Builder | Hỏi đáp tài chính cá nhân, so sánh đa kỳ, lập kế hoạch mục tiêu tiết kiệm từ số liệu thật cô lập theo `user_id` |
| **AI — Phân tích** | `AnalyticsService` (thống kê nhịp độ tuyến tính, kỳ vọng & độ lệch chuẩn 90 ngày, quy tắc 50/30/20) | Cảnh báo vượt ngân sách sớm (FR45), phát hiện chi tiêu bất thường (FR46), nhận xét tự động (FR47), dự báo chi tiêu tháng tới (FR44), gợi ý 50/30/20 (FR48) |
| **Hạ tầng & CI** | Docker Compose (`db:5434` + `backend:8000`), GitHub Actions (`CI.yml`) | Kiểm tra migration Alembic (`heads`, `upgrade head`, `alembic check`), chạy `pytest` và `vite build` |

---

## 2. Kiến trúc hệ thống & Cấu trúc Cơ sở dữ liệu

### 2.1. Sơ đồ kiến trúc tổng thể

```mermaid
flowchart LR
    subgraph FE["Frontend — React 19 + Vite + Tailwind (frontend/src)"]
        UI1["Dashboard / TransactionForm / NlpPreview"]
        UI2["ChatbotPanel (đa phiên)"]
        UI3["Analytics.jsx (FR44–FR48) & NotificationBell"]
        UI4["Wallets / Budgets / Savings / Transactions / Admin"]
    end

    subgraph BE["Backend — FastAPI + SQLAlchemy (backend/app)"]
        direction TB
        AUTH["JWT Auth & RBAC (auth_api, deps)"]
        CORE["Core Services: Transaction, Budget, Saving, Wallet, Category, Notification"]
        subgraph AI["Các phân hệ AI"]
            NLP["nlp_parser + CategoryClassifier (VnCoreNLP + Bi-Encoder + k-NN + PhoNLP)"]
            CHAT["Chat Service (_periods + financial_context + advisory_metrics)"]
            ANL["AnalyticsService (FR44–FR48)"]
        end
    end

    subgraph DATA["Lưu trữ & Mô hình ngoài"]
        PG[("PostgreSQL + pgvector\n(12 bảng dữ liệu)")]
        LOCAL[("Mô hình cục bộ\nbackend/models/\n(biencoder_run1_e3_b16,\nvncorenlp, .cache/*.npz)")]
        GEMINI["Google Gemini REST API\n(gemini-flash-latest /\nflash-lite-latest)"]
    end

    UI1 -->|POST /api/v1/nlp/parse\nPOST /api/v1/transactions/bulk\nPOST /api/v1/nlp/feedback| AUTH
    UI2 -->|GET/POST/DELETE /api/v1/chat/*| AUTH
    UI3 -->|GET /api/v1/analytics/overview\nGET /api/v1/notifications| AUTH
    UI4 -->|CRUD /api/v1/*| AUTH

    AUTH --> CORE
    AUTH --> NLP
    AUTH --> CHAT
    AUTH --> ANL

    CORE <--> PG
    NLP --> LOCAL
    NLP <--> PG
    ANL --> CORE
    ANL <--> PG
    CHAT -->|Chỉ đọc theo user_id| PG
    CHAT -->|HTTPS JSON (fallback tất định nếu 429)| GEMINI
```

### 2.2. Mô hình dữ liệu (12 bảng — `backend/app/models/domain.py`)

| STT | Bảng | Vai trò chính | Ràng buộc / Ghi chú quan trọng |
|---|---|---|---|
| 1 | `users` | Tài khoản người dùng (`user`/`admin`), `monthly_income`, `is_active` | `email` duy nhất, `phone_number` duy nhất |
| 2 | `wallets` | Ví tiền của người dùng (`initial_balance`, `balance`, `is_archived`) | Ràng buộc `UNIQUE(user_id)` (mỗi người dùng 1 ví mặc định) |
| 3 | `categories` | Danh mục dùng chung: `name`, `type` (`expense`/`income`/`saving`), `keywords[]`, `is_hidden` | `UNIQUE(lower(name))` |
| 4 | `budgets` | Hạn mức ngân sách theo danh mục (`budget_amount`, `current_amount`, `alert_sent_level`) | `UNIQUE(user_id, category_id)`, `CHECK(budget_amount > 0)` |
| 5 | `transactions` | Giao dịch thu/chi/tiết kiệm (`type`, `amount`, `txn_date`, `source`, `raw_text`, `ai_confidence`, `delete_at`) | Xóa mềm qua `delete_at`; `budget_id` FK tới `budgets.id`; index `(user_id, category_id, txn_date)` |
| 6 | `saving_goals` | Mục tiêu tiết kiệm (`target_amount`, `current_amount`, `period`, `duration_value`, `status`) | Trạng thái: `active`, `completed`, `expired`, `cancelled` |
| 7 | `goal_contributions` | Lịch sử nộp tiền vào mục tiêu tiết kiệm | `goal_id` FK tới `saving_goals.id`, `transactions_id` FK tới `transactions.id` |
| 8 | `nlp_feedback` | Phản hồi nhãn chuẩn do người dùng xác nhận từ NLP (`raw_text`, `predicted_json`, `corrected_json`) | Lưu riêng theo `user_id` để k-NN học thích nghi cá nhân hóa |
| 9 | `notifications` | Cảnh báo sớm ngân sách, vượt ngân sách, chi tiêu bất thường | Chống trùng theo ngày VN (`push_if_new_today`) |
| 10 | `chat_sessions` | Phiên hội thoại chatbot theo người dùng | Cô lập theo `user_id` |
| 11 | `chat_messages` | Tin nhắn `user`/`model`, `intent`, `slots_json` | `ON DELETE CASCADE` theo `session_id` |
| 12 | `category_examples` | Kho câu mẫu & vector ngữ nghĩa `Vector(768)` chuẩn bị cho mở rộng tìm kiếm `pgvector` | Đã khởi tạo cột `Vector(768)` qua migration `0001` |

---

## 3. Các luồng nghiệp vụ nền tảng

1. **Xác thực & phân quyền (`auth_api.py`, `auth_service.py`, `core/deps.py`):**
   - Đăng ký (`POST /api/v1/auth/register`) băm mật khẩu bằng `bcrypt` và tự tạo ví mặc định `"Ví chính"` với `balance = 0`.
   - Đăng nhập trả về JWT `access_token` và `refresh_token`; toàn bộ router nghiệp vụ và AI lấy `user.id` từ JWT, không tin tham số ID từ client.
   - Quyền `admin` truy cập quản lý người dùng (`/admin/users`), toàn bộ giao dịch (`/transactions/admin/all`) và quản lý/ẩn/gộp danh mục (`/categories`, `/categories/{id}/merge` tự động dồn `transactions`, `budgets` và `category_examples`).
2. **Quản lý Giao dịch, Ví, Ngân sách & Mục tiêu tiết kiệm (`transaction_service.py`, `budget_service.py`, `saving_service.py`):**
   - **Quy tắc số dư ví (`balance_delta` trong `core/rules.py`):** `income` cộng `+amount`; `expense` và `saving` trừ `-amount` (chặn giao dịch nếu `wallet.balance + delta < 0`).
   - **Ràng buộc Ngân sách chi tiêu:** Với giao dịch `expense`, `TransactionService._require_budget_for_expense()` yêu cầu người dùng đã có bản ghi `Budget` cho `category_id` tương ứng; sau khi tạo/cập nhật/xóa/khôi phục giao dịch sẽ tính lại `Budget.current_amount` trong tháng hiện tại theo giờ VN (`+07:00`) và gọi ngay `AnalyticsService.notify_for_budget()` để kiểm tra cảnh báo vượt mức.
   - **Bảo vệ giao dịch Tiết kiệm:** Khi lưu giao dịch `type="saving"` (từ `POST /transactions/bulk` của NLP kèm `goal_id` hoặc từ trang Mục tiêu `/savings/{goal_id}/deposit`), hệ thống đồng thời tạo bản ghi `GoalContribution` và cập nhật `SavingGoal.current_amount` (tự chuyển `status="completed"` khi đạt `target_amount`). Không cho phép sửa/xóa trực tiếp giao dịch `saving` ở màn hình Giao dịch thông thường.

---

## 4. Trọng tâm các luồng xử lý AI trong SmartFin

Hệ thống hiện có **3 phân hệ AI chính** bổ trợ trực tiếp cho người dùng cuối.

### 4.1. Phân hệ 1 — Nhập giao dịch thông minh bằng tiếng Việt tự nhiên (NLP Parser + Bi-Encoder k-NN)

Mục tiêu: Cho phép nhập tự do nhiều khoản giao dịch trong một câu tiếng Việt đời thường (ví dụ: *"Hôm qua ăn phở 45k, nhận lương 10 triệu, bỏ ống heo tiết kiệm 500k"*) và sinh bản nháp có thể kiểm tra/chỉnh sửa trước khi lưu.

#### Sơ đồ luồng chi tiết

```mermaid
flowchart TD
    U["TransactionForm.jsx gửi câu nhập tự do"] --> API["POST /api/v1/nlp/parse (JWT)"]
    API --> W["Lấy danh sách ví active & mục tiêu saving active của user"]
    W --> SPLIT["1. splitter.py: Tách vế đa giao dịch\n(PhoBERT token classifier nếu có model;\nfallback tách dấu , ; \\n và liên từ giữ nguyên số 1,2 triệu)"]

    SPLIT --> LOOP["Xử lý từng vế câu (tính theo giờ Asia/Ho_Chi_Minh)"]
    LOOP --> TIME["2. time_parser.py: Bắt ngày dd/mm(/yyyy) hoặc hôm nay/hôm qua/hôm kia\n(Vế sau tự kế thừa ngày của vế trước nếu không nhắc lại)"]
    TIME --> WAL["3. wallet_matcher.py: Khớp tên ví trong user_wallets\n(Nếu chỉ có 1 ví -> tự động gán)"]
    WAL --> TYPE["4. parser.py: Nhận diện txn_type qua txn_type_keywords.json\n(Che span saving -> income -> expense để tránh nhầm 'được lì xì')"]
    TYPE --> NORM["5. normalizer.py: NFC + viết thường + mở rộng abbreviations.json\n(vd: 'cf' -> 'cà phê', 'ck' -> 'chuyển khoản')"]
    NORM --> AMT["6. amount.py: Trích số tiền nguyên VND dùng Decimal\n(Bỏ qua dd/mm; hỗ trợ k/nghìn/tr/triệu/củ/lít/m; số trần cần xác nhận)"]

    AMT --> SKIP{"Note rỗng hoặc quá mơ hồ\nhay type == 'saving'?"}
    SKIP -- "type == 'saving'" --> SAV["Gán danh mục 'Tiết kiệm' (score=1.0) + danh sách saving_goals"]
    SKIP -- "Quá mơ hồ ('tiền', 'chi', 'thu'...)" --> NER["extract_entities() (PhoNLP nếu NLP_ENABLE_NER=true)"]
    SKIP -- "Hợp lệ" --> CLF["7. CategoryClassifier.predict(note, db, user_id, txn_type)"]

    CLF --> FILT["Lọc danh mục is_hidden=false theo txn_type\n(expense / income / cả hai khi None, luôn loại Tiết kiệm khi None)"]
    FILT --> EXF{"Khớp chính xác nlp_feedback\ncủa riêng user_id?"}
    EXF -- "Có" --> HIT["Trả category_id từ feedback (score=1.0)"]
    EXF -- "Không" --> EMB["prepare_note(): underthesea.text_normalize + VnCoreNLP word_segment\n-> vietnamese-bi-encoder fine-tuned (biencoder_run1_e3_b16, 768d)"]
    EMB --> KNN["Cosine k-NN (K=3) trên tập mẫu train.csv (2.122 câu) + feedback riêng user_id"]
    KNN --> TH{"score >= 0.58?"}
    TH -- "Không" --> SUGONLY["Giữ category_id = None, vẫn trả top-3 gợi ý + cảnh báo Chọn danh mục"]
    TH -- "Có" --> INF{"draft.type đang là None\nvà score >= 0.65?"}
    INF -- "Có" --> BOTH["Gán category_id + tự suy ra draft.type (income/expense)"]
    INF -- "Không" --> CATONLY["Gán category_id"]

    SAV --> NER
    HIT --> NER
    SUGONLY --> NER
    BOTH --> NER
    CATONLY --> NER

    NER --> DRAFT["Trả mảng drafts cho NlpPreview.jsx (KHÔNG tự ghi DB)"]
    DRAFT --> SAVE["Người dùng kiểm tra/sửa -> POST /api/v1/transactions/bulk"]
    SAVE --> FB["POST /api/v1/nlp/feedback -> Lưu vào bảng nlp_feedback & invalidate_user(user_id)"]
```

#### Chi tiết kỹ thuật & Thực nghiệm phân loại danh mục (`ml/`)
- **Khởi động server (`backend/main.py`):** `CategoryClassifier.warm_up()` nạp `VnCoreNLP-1.2.jar` (`RDRSegmenter`, khóa đồng bộ bằng `threading.Lock`) và encoder `models/biencoder_run1_e3_b16`. Các vector cơ sở của tập `ml/data/runs/run1/train.csv` được tính 1 lần và cache ra file nén `backend/models/.cache/base_vectors_<sha256>.npz`.
- **Dữ liệu huấn luyện & đánh giá (`ml/data/runs/run1`):** Gồm **3.030** câu ghi chú tài chính tiếng Việt được gán nhãn kiểm duyệt (`reviewed == 1`) trên **16 danh mục** (15 danh mục chính × 200 câu + lớp `Khác` 30 câu), chia không chồng lấn theo `ml/prepare_category_data.py` (`seed=42`): **Train = 2.122**, **Validation = 454**, **Test = 454**.
- **Huấn luyện (`ml/train_category_encoder.py` & `ml/run_gpu_training.py`):** Fine-tune bản sao `bkai-foundation-models/vietnamese-bi-encoder` bằng hàm mất mát `BatchHardTripletLoss` (`cosine_distance`, `margin=0.2`, `lr=2e-5`, `GroupByLabel` batch sampler) trên GPU NVIDIA GeForce RTX 4060.
- **Kết quả định lượng thực tế (đã đo trên `ml/data/runs/run1`):**

| Mô hình / Cấu hình | Tập Validation (`n=454`) | Tập Test (`n=454`) | Ghi chú |
|---|---|---|---|
| **Bi-Encoder gốc** (`models/biencoder`, zero-shot + k-NN) | Accuracy = `0.729`, Macro-F1 = `0.761` (`k=1, thr=0.50`) | Chưa chọn làm mô hình cuối | Giới hạn trên ngôn ngữ ghi chú ngắn tiếng Việt |
| **TF-IDF (char 2–5 gram) + LinearSVC** (`ml/evaluate_tfidf.py`) | Accuracy = `0.890`, Macro-F1 = `0.877` | Accuracy = `0.881`, Macro-F1 = `0.879` | Baseline học có giám sát gọn nhẹ |
| **Bi-Encoder fine-tuned `run1_e3_b16`** (`epochs=3, batch_size=16`) | **Accuracy = `0.967`, Macro-F1 = `0.962`** (`k=3, thr=0.58`) | **Accuracy = `0.947`, Macro-F1 = `0.932`** (`117.7 ms/câu`) | **Mô hình đang dùng chính thức** trong `backend/.env` |
| Các cấu hình khác thử nghiệm (`e4_b16`, `e4_b32`, `e5_b32`) | Val Accuracy `0.965–0.967`, Macro-F1 `0.959–0.961` | — | Đều tương đương hoặc thấp nhẹ hơn `e3_b16` |

- **Lưu ý triển khai về phân loại Thu nhập:** Trong mã nguồn, khi admin bật nhiều danh mục thu (`Lương`, `Thưởng`, `Thu nợ`, `Thu nhập khác` / `Hoàn tiền`), `CategoryClassifier` chạy k-NN Bi-Encoder để phân biệt đầy đủ 4 lớp thu; khi CSDL chỉ bật 1 danh mục thu gộp (như `"Thu nhập"` trong `smartfin_test_seed.sql`) hoặc với loại `"saving"`, bộ phân loại tự ánh xạ sang danh mục hợp lệ duy nhất đó mà không cần suy đoán lại.

---

### 4.2. Phân hệ 2 — Trợ lý ảo Tài chính Chatbot Gemini (FR40 & FR42)

Mục tiêu: Cho phép hỏi đáp tự nhiên bằng tiếng Việt về số dư, thu/chi theo kỳ, so sánh nhiều kỳ, tiến độ ngân sách và tư vấn lập kế hoạch mục tiêu tiết kiệm mà **chỉ đọc dữ liệu của đúng người dùng đang đăng nhập** và **không bao giờ tự ý ghi/sửa/xóa giao dịch**.

```mermaid
flowchart TD
    UI["ChatbotPanel.jsx (mở phiên gần nhất hoặc tạo mới)"] --> API["POST /api/v1/chat/messages (JWT)"]
    API --> HIST["Kiểm tra quyền sở hữu session_id theo user.id\nLấy tối đa 8 tin nhắn gần nhất"]
    HIST --> OOS{"_is_out_of_scope(question)?"}
    OOS -- "Ngoài phạm vi & không có từ khóa tài chính" --> REJ["Từ chối lịch sự + gợi ý câu hỏi tài chính"]
    OOS -- "Hợp lệ" --> PER["_periods(): Bắt tối đa 4 kỳ từ câu hỏi\n(tháng N/YYYY, tháng trước, quý, năm; mặc định tháng hiện tại)"]

    PER --> SQL["financial_context(db, user_id, question) — SQLAlchemy chỉ đọc"]
    SQL --> F1["Tổng thu/chi/tiết kiệm & chi từng danh mục từng kỳ\n(loại giao dịch có delete_at != NULL)"]
    SQL --> F2["Ví active & tổng available_balance"]
    SQL --> F3["Ngân sách (budgets.spent_all_time) & saving_goals"]
    SQL --> F4["Tối đa 30 giao dịch gần nhất trong kỳ chính"]
    SQL --> ADV["_build_advisory_metrics():\n_parse_goal_amount(), _parse_months(), _match_existing_goal()\n-> Tính needed_per_month & estimated_months_at_current_pace"]

    F1 & F2 & F3 & F4 & ADV --> LLM["generate_answer(): systemInstruction chống bịa số & prompt injection\n+ temperature=0.2 + maxOutputTokens=700"]
    LLM --> GEM["POST Google Gemini REST (gemini-flash-latest)"]
    GEM -- "503 / 404" --> LITE["Thử lại model dự phòng gemini-flash-lite-latest"]
    GEM -- "429 / lỗi mạng" --> FBK["_fallback_answer(): Trả lời tất định từ JSON số liệu thật"]
    LITE -- "Thất bại" --> FBK
    GEM & LITE & FBK --> SAVE["Lưu ChatSession (nếu mới) & 2 bản ghi ChatMessage -> Trả Frontend"]
```

---

### 4.3. Phân hệ 3 — Phân tích Thông minh & Cảnh báo Sớm (FR44–FR48)

Mục tiêu: Cung cấp bức tranh sức khỏe tài chính chủ động qua `GET /api/v1/analytics/overview?sync_notifications=true` (`AnalyticsService` + trang `Analytics.jsx`) và kích hoạt tự động mỗi khi có giao dịch chi tiêu mới chạm ngưỡng ngân sách (`TransactionService._attach_and_sync_budget`).

```mermaid
flowchart LR
    TRIG1["Mở trang Analytics.jsx\nGET /api/v1/analytics/overview"] --> ANL["AnalyticsService.get_smart_analysis()"]
    TRIG2["Tạo/cập nhật giao dịch chi tiêu\nTransactionService"] --> N1["AnalyticsService.notify_for_budget()"]

    ANL --> FR45["FR45 — Cảnh báo sớm Ngân sách\ndaily_pace = current_amount / elapsed_days\nprojected = daily_pace * total_days\nVượt hạn mức -> budget_exceeded;\nprojected > budget_amount -> budget_warning + ngày chạm ngưỡng"]
    ANL --> FR46["FR46 — Bất thường chi tiêu (90 ngày)\nNếu danh mục có >= 3 giao dịch:\nthreshold = max(2 * mean, mean + 1.5 * pstdev)\nNếu amount > threshold & amount >= 100.000đ -> anomaly_expense"]
    ANL --> FR47["FR47 — Insights tự động\ntop_category, month_comparison (% tăng/giảm),\ndaily_average, income_ratio (<=70% an toàn, >90% cảnh báo)"]
    ANL --> FR44["FR44 — Dự báo chi tiêu tháng tới\nNếu có >= 1 tháng lịch sử hoàn chỉnh:\n0.6 * avg_monthly + 0.4 * projected_current_month (biên ±15%/±20%)\nNgược lại: projected_current_month (biên ±25%); chi tiết top 6 danh mục"]
    ANL --> FR48["FR48 — Gợi ý ngân sách 50 / 30 / 20\nbase_income (thu nhập tháng -> monthly_income hồ sơ -> chi dự báo)\n50% Thiết yếu, 30% Linh hoạt, 20% Tiết kiệm + phân bổ trọng số lịch sử"]

    FR45 & FR46 & N1 -->|sync_notifications=true| NOTIF["NotificationService.push_if_new_today()\n(Khử trùng lặp theo user_id, type, title trong ngày +07:00)"]
```

---

## 5. Đối chiếu Đề cương ban đầu & Hiện thực hệ thống

| Khía cạnh | Thiết kế ban đầu trong `de_cuong.pdf` | Triển khai thực tế trong mã nguồn | Lý do điều chỉnh |
|---|---|---|---|
| **Mô hình phân loại danh mục** | Chỉ dùng Bi-Encoder gốc + k-NN (không fine-tune), đối chứng BGE-M3 / E5 / mDeBERTa | Fine-tune bản sao `vietnamese-bi-encoder` (`biencoder_run1_e3_b16`, `BatchHardTripletLoss`) + k-NN (`K=3, thr=0.58`) + baseline `TF-IDF + LinearSVC` | Bi-Encoder gốc chỉ đạt Val Acc `0.729`; fine-tuning nâng lên `0.967` Val / `0.947` Test mà vẫn giữ độ trễ CPU ~`118 ms/câu` |
| **Tách đa giao dịch** | Quy tắc tách theo dấu câu | Hỗ trợ cả bộ tách chuỗi PhoBERT (`clause_splitter` + `ml/train_clause_splitter.py`) lẫn bộ tách luật dự phòng thông minh | Hỗ trợ câu phức tiếng Việt ("rồi", "sau đó", "với") mà vẫn an toàn khi chưa có trọng số PhoBERT |
| **Trợ lý ảo Chatbot** | Triển khai Qwen2.5 trên máy chủ riêng + định tuyến ý định | Google Gemini REST (`gemini-flash-latest` / `gemini-flash-lite-latest`) + `financial_context()` + `_fallback_answer()` | Đảm bảo chất lượng tiếng Việt, trích ngữ cảnh đa kỳ & tránh quá tải hạ tầng GPU khi demo |
| **Dự báo & Bất thường** | Thử nghiệm Prophet, Chronos, Isolation Forest | `AnalyticsService` dùng trung bình có trọng số theo tốc độ tiêu (`0.6*hist + 0.4*pace`), thống kê `mean + 1.5*pstdev` / `2*mean`, quy tắc 50/30/20 | Phù hợp dữ liệu cá nhân ngắn hạn (< 3 tháng), không cần chờ nhiều dữ liệu lịch sử dài |
| **Frontend & Cache** | React + TypeScript, PostgreSQL + Redis | React `19` + JavaScript (`.jsx`), Vite `8`, PostgreSQL + `pgvector`, cache vector `.npz` trong tiến trình backend | Rút ngắn chu kỳ phát triển giao diện & đơn giản hóa triển khai Docker |

---

## 6. Kết quả rà soát mã nguồn sau các đợt hợp nhất (`fae1e5c` & `dfd914f`)

Qua hai đợt rà soát sau hợp nhất nhánh `hoang2` (`fae1e5c`) và PR #8 `Thao` vào `main` (`dfd914f`), quá trình kiểm tra đã phát hiện và khắc phục **11 vấn đề kỹ thuật**:

### Đợt 1 (sau hợp nhất `fae1e5c`)
1. **`backend/app/ai/nlp_parser/splitter.py`:** Bổ sung bộ tách luật dự phòng `_split_with_rules()` khi chưa có trọng số `backend/models/clause_splitter/config.json`, tránh lỗi `FileNotFoundError` cho mọi câu nhiều giao dịch.
2. **`backend/app/ai/classifier/service.py`:** Khôi phục phân loại 4 danh mục Thu nhập (`Lương`, `Thưởng`, `Thu nợ`, `Thu nhập khác`/`Hoàn tiền`) khi bật nhiều danh mục thu, giữ fallback 1 danh mục khi chỉ bật `"Thu nhập"`/`"Tiết kiệm"`, và loại trừ `Tiết kiệm` khỏi `ALLOWED_TYPES_BY_TXN[None]`.
3. **`ml/data/abbreviations.json`:** Gỡ bỏ ánh xạ `"m": "phút"`, `"h": "giờ"`, `"s": "giây"` để không phá hỏng số tiền `"5 m"` (5 triệu).
4. **`backend/alembic/versions/0001_init_schema.py` & `backend/app/db/default_categories.py`:** Đồng bộ cột `categories.type` và khóa ngoại `goal_contributions.transactions_id` khớp với `backend/app/models/domain.py` và `docs/smartfin_test_seed.sql`.
5. **`backend/app/schemas/category.py`:** Bổ sung `type: str = "expense"` vào `CategoryOut`.
6. **`frontend/src/pages/customer/Transactions.jsx`:** Thêm import `Trash2` từ `lucide-react` bị thiếu (tránh crash khi mở hộp thoại xóa giao dịch).
7. **`backend/tests/test_nlp_api.py` & `backend/tests/test_balance_rules.py`:** Bổ sung `SavingGoal` cho `FakeDb` và cập nhật test giao dịch `saving` thiếu `goal_id` (`400`).

### Đợt 2 (sau hợp nhất PR #8 `Thao` + `hoang2` tại commit `dfd914f`)
8. **`backend/app/services/transaction_service.py`:** Sửa lỗi **hỏng cú pháp (`IndentationError`)** do xung đột merge tại `_attach_and_sync_budget` / `_require_budget_for_expense`; xóa import lặp; hợp nhất đồng bộ ngân sách một lần duy nhất (`BudgetService.sync_budget_spent(..., user_id=user_id)` -> `NotificationService.notify_budget_threshold` phát `budget_80`/`budget_100`) để tránh ghi trùng lặp cảnh báo và tương thích bộ test ngân sách `test_transaction.py`; chuẩn hóa `_lock_saving_resources` dùng `_extract_goal_id`.
9. **`backend/app/services/budget_service.py`:** Khôi phục tham số tùy chọn `ref_dt: Optional[datetime] = None` trong `BudgetService.sync_budget_spent()`, sửa lỗi runtime **`NameError: name 'ref_dt' is not defined`** ở mọi thao tác tạo/sửa/xóa/khôi phục giao dịch chi.
10. **`backend/app/repositories/transaction_repo.py`:** Khôi phục `from sqlalchemy.sql import func`, sửa lỗi runtime **`NameError: name 'func' is not defined`** khi xóa mềm giao dịch (`soft_delete_transaction_atomic`).
11. **`frontend/src/components/common/NotificationBell.jsx` & `frontend/src/services/nlpAPI.js`:** Cho phép `NotificationBell` lắng nghe cả hai sự kiện `'smartfin:notifications:refresh'` và `'notifications-changed'`, bổ sung icon cho `budget_80`, `budget_100`, `saving_expired`, và phát sự kiện `'notifications-changed'` khi lưu cả giao dịch `expense` lẫn `saving` qua NLP.

### Trạng thái kiểm chứng sau sửa lỗi cuối cùng
- **Biên dịch & kiểm tra định danh tĩnh (`compileall`, AST `symtable`, `alembic heads`):** Không lỗi cú pháp, không còn biến chưa khai báo trong `backend/app/`, giữ đúng 1 đầu migration `0001 (head)`.
- **Unit tests AI/NLP & Chat (`pytest tests/test_nlp_rules.py tests/test_nlp_classifier.py tests/test_training_data.py tests/test_chat_service.py`):** **41/41 PASSED**.
- **Kiểm chứng nghiệp vụ trên SQLite `:memory:`:** Thông suốt các luồng ngưỡng cảnh báo ngân sách (`budget_80`, `budget_100`, xóa mềm, hoàn tác, cập nhật chuyển danh mục, cô lập user), mục tiêu tiết kiệm (`saving_created`, `saving_contributed`, `saving_completed`, `saving_expired`, `saving_extended`, `saving_cancelled`), `AnalyticsService.get_smart_analysis` và `financial_context` Chatbot.
- **Đánh giá mô hình (`ml/data/runs/run1`, `test=454`):** Bi-Encoder fine-tuned `run1_e3_b16` đạt Test Accuracy `0.947`, Macro-F1 `0.932` (`117.7 ms/câu`); TF-IDF + SVM đạt Test Accuracy `0.881`, Macro-F1 `0.879`.
- **Frontend (`oxlint` & `vite build`):** **0 lỗi lint** (`42` cảnh báo không chặn), build production `dist/` thành công.
- *Lưu ý môi trường sandbox:* Các ca `TestClient(app)` dùng `anyio` socketpair và kết nối PostgreSQL (`127.0.0.1:5434`) bị hạn chế bởi môi trường sandbox nên cần chạy bổ sung `pytest -v` đầy đủ (kèm `test_saving_notifications.py`, `test_transaction.py`, `test_auth.py`, `test_nlp_api.py`, `test_balance_rules.py`) và `alembic upgrade head` / `alembic check` trên máy local có PostgreSQL hoặc CI.
