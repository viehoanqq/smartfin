# Chatbot Gemini của SmartFin

## Đã nối

- API JWT: `GET /api/v1/chat/sessions`, `GET /api/v1/chat/sessions/{id}/messages`, `POST /api/v1/chat/messages`, `DELETE /api/v1/chat/sessions/{id}`. Chỉ chủ phiên chat xem, tiếp tục hoặc xóa được phiên đó.
- Cơ chế **Gemini Function Calling (Tool Use)** ([tools.py](file:///E:/DACN/SmartFin/backend/app/ai/chat/tools.py)): backend cung cấp **11 tool chỉ đọc** gắn cứng `user_id` từ JWT, gọi trực tiếp các service nội bộ (`AnalyticsService`, `TransactionService`, `BudgetService`, `SavingService`, `WalletService`, `NotificationService`, `category`) tối đa 4 vòng tool/lượt, hỗ trợ tra cứu ví/thu nhập, tổng hợp thu chi theo khoảng ngày tùy chọn (`YYYY-MM-DD`), so sánh 2 kỳ tùy ý, xu hướng đa tháng, thói quen chi tiêu (ngày thường vs cuối tuần, top chi tiêu, chi lặp lại), tìm kiếm giao dịch theo từ khóa/danh mục, phân tích thông minh (`early_warnings`, `anomalies`, `forecast`, `50/30/20`), ngân sách, chi tiết mục tiêu & lịch sử nộp tiền, giả lập kế hoạch tiết kiệm, thông báo và danh mục.
- API Analytics mới bổ sung ở backend: `GET /api/v1/analytics/cashflow-summary`, `GET /api/v1/analytics/monthly-trend`, `GET /api/v1/analytics/spending-habits`, `GET /api/v1/analytics/period-comparison`.
- Gemini nhận câu hỏi cùng tối đa 8 tin nhắn gần đây và kết quả JSON sạch từ các tool đã gọi (`thoughtSignature` được giữ nguyên qua các vòng tool-call). Chat chỉ đọc; hỏi ngoài phạm vi tài chính cá nhân/SmartFin bị chặn ngay ở backend.
- Giao diện chat ở góc phải mọi trang người dùng: gửi, xem lịch sử, tự mở phiên gần nhất sau khi tải lại trang, mở phiên cũ, tạo phiên mới, báo lỗi và trạng thái chờ.

## Cấu hình và chạy

Trong `backend/.env` đặt `GEMINI_API_KEY=<key mới của bạn>`, cùng `GEMINI_BASE_URL=https://generativelanguage.googleapis.com/v1beta`, `GEMINI_MODEL=gemini-3.5-flash-lite` (mặc định) và `GEMINI_FALLBACK_MODEL=gemini-3.1-flash-lite,gemini-flash-lite-latest`. Khi model chính trả `429/503/404` hoặc lỗi kết nối, backend lần lượt thử các fallback model theo thứ tự; nếu toàn bộ model đều bị `429`/gián đoạn, hệ thống trả lời qua fallback cục bộ theo từng loại câu hỏi dựa trên số liệu SQL đã truy vấn. Không đặt key vào `frontend`.

Sau khi sửa `.env`, khởi động lại backend. Chạy kiểm tra từ thư mục `backend`:

```powershell
.\venv\Scripts\python.exe -m pytest tests/test_chat_service.py -q
.\venv\Scripts\python.exe scripts/smoke_chat_e2e.py
.\venv\Scripts\python.exe scripts/smoke_chat_e2e.py --live
.\venv\Scripts\python.exe scripts/check_chat_persistence.py
```

Mở frontend, đăng nhập, bấm biểu tượng chat và hỏi `Tháng này tôi chi bao nhiêu?`. Có thể hỏi `Chi tháng trước theo danh mục?`, `Số dư ví của tôi?`, `Mục tiêu tiết kiệm nào còn thiếu tiền?`.

## Giới hạn

- Các tool khoảng ngày tùy ý (`get_cashflow_summary`, `compare_periods`, `get_spending_habits`, `search_transactions`) giúp chatbot tra cứu linh hoạt vượt ra ngoài giới hạn tháng/quý/năm cố định và vượt giới hạn 30 giao dịch gần nhất.
- `budget.current_amount` trong nghiệp vụ hiện tại là số chi lũy kế, không phải số chi riêng tháng. Prompt đã nêu rõ để Gemini không trình bày sai.
- Dữ liệu từ tool đã được làm sạch (bỏ `password_hash`, `email`, `GEMINI_API_KEY`) và lọc cứng theo `user_id` từ JWT.
- Vì key từng được chia sẻ trong hội thoại/ảnh, nên tạo key mới và thay trong `backend/.env` trước khi triển khai cho người khác.
