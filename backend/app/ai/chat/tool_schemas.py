"""Gemini Function Calling JSON declarations for SmartFin read-only tools."""

GEMINI_TOOLS = [
    {
        "functionDeclarations": [
            {
                "name": "get_user_and_wallets",
                "description": (
                    "Lấy thông tin ví tiền hiện có, số dư từng ví, tổng số dư khả dụng (available_balance), "
                    "tên hiển thị và thu nhập hàng tháng khai báo của người dùng."
                ),
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "get_cashflow_summary",
                "description": (
                    "Tổng hợp chính xác từ SQL tổng thu (income), tổng chi (expense), tổng tiết kiệm (saving), "
                    "dòng tiền ròng và phân bổ chi/thu theo từng danh mục trong bất kỳ khoảng ngày YYYY-MM-DD nào. "
                    "Mặc định là tháng hiện tại nếu không truyền ngày."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "from_date": {"type": "string", "description": "Ngày bắt đầu lọc định dạng YYYY-MM-DD"},
                        "to_date": {"type": "string", "description": "Ngày kết thúc lọc định dạng YYYY-MM-DD"},
                        "category_name": {"type": "string", "description": "Tên danh mục tiếng Việt (vd: Ăn uống, Di chuyển)"},
                        "txn_type": {"type": "string", "description": "Loại giao dịch: income, expense hoặc saving"},
                        "keyword": {"type": "string", "description": "Từ khóa cần lọc trong ghi chú giao dịch"},
                    },
                },
            },
            {
                "name": "compare_periods",
                "description": (
                    "So sánh thu nhập, chi tiêu, tiết kiệm, dòng tiền ròng và biến động từng danh mục chi tiêu "
                    "giữa hai khoảng thời gian (kỳ gốc vs kỳ so sánh)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "base_from": {"type": "string", "description": "Ngày bắt đầu kỳ gốc (YYYY-MM-DD)"},
                        "base_to": {"type": "string", "description": "Ngày kết thúc kỳ gốc (YYYY-MM-DD)"},
                        "compare_from": {"type": "string", "description": "Ngày bắt đầu kỳ so sánh (YYYY-MM-DD)"},
                        "compare_to": {"type": "string", "description": "Ngày kết thúc kỳ so sánh (YYYY-MM-DD)"},
                    },
                    "required": ["base_from", "base_to", "compare_from", "compare_to"],
                },
            },
            {
                "name": "get_monthly_trend",
                "description": (
                    "Lấy chuỗi xu hướng thu, chi, tiết kiệm từng tháng trong N tháng gần nhất (2..24), "
                    "kèm tỷ lệ % tăng/giảm chi tiêu giữa các tháng, tháng chi cao nhất và thấp nhất."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "months": {"type": "integer", "description": "Số tháng gần nhất cần xem (mặc định 6, từ 2 đến 24)"},
                    },
                },
            },
            {
                "name": "get_spending_habits",
                "description": (
                    "Phân tích thói quen chi tiêu trong khoảng ngày: chi ngày thường vs cuối tuần, "
                    "trung bình mỗi ngày, top 5 khoản chi lớn nhất và các nội dung chi lặp lại nhiều lần."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "from_date": {"type": "string", "description": "Ngày bắt đầu YYYY-MM-DD (mặc định đầu tháng hiện tại)"},
                        "to_date": {"type": "string", "description": "Ngày kết thúc YYYY-MM-DD (mặc định cuối tháng hiện tại)"},
                    },
                },
            },
            {
                "name": "search_transactions",
                "description": (
                    "Tìm kiếm và liệt kê chi tiết từng giao dịch (tối đa 50 dòng/lần) theo khoảng ngày, "
                    "danh mục, loại thu/chi/tiết kiệm hoặc từ khóa trong ghi chú."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "from_date": {"type": "string", "description": "Từ ngày YYYY-MM-DD"},
                        "to_date": {"type": "string", "description": "Đến ngày YYYY-MM-DD"},
                        "category_name": {"type": "string", "description": "Tên danh mục tiếng Việt"},
                        "txn_type": {"type": "string", "description": "Loại: income, expense hoặc saving"},
                        "keyword": {"type": "string", "description": "Từ khóa tìm trong ghi chú"},
                        "page": {"type": "integer", "description": "Số trang (mặc định 1)"},
                        "size": {"type": "integer", "description": "Số giao dịch tối đa trả về (1..50, mặc định 20)"},
                    },
                },
            },
            {
                "name": "get_smart_analytics",
                "description": (
                    "Lấy phân tích tài chính thông minh của tháng hiện tại từ SmartFin Analytics: "
                    "cảnh báo sớm ngân sách sắp vượt (early_warnings), giao dịch bất thường (anomalies), "
                    "insights chi tiêu, dự báo chi tiêu tháng tới (forecast) và gợi ý chia ngân sách 50/30/20."
                ),
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "get_budgets_status",
                "description": (
                    "Lấy danh sách ngân sách hiện tại của người dùng, gồm hạn mức, tổng đã chi lũy kế, "
                    "số tiền còn lại, phần trăm đã dùng và trạng thái vượt/gần vượt hạn mức."
                ),
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "get_saving_goals",
                "description": (
                    "Lấy danh sách mục tiêu tiết kiệm hiện có (số mục tiêu, đã tiết kiệm, còn thiếu, tiến độ %, "
                    "hạn chót, trạng thái). Nếu truyền goal_name khớp tên mục tiêu sẽ trả thêm lịch sử các lần nộp tiền."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "goal_name": {"type": "string", "description": "Tên hoặc một phần tên mục tiêu tiết kiệm cần xem chi tiết"},
                    },
                },
            },
            {
                "name": "simulate_saving_plan",
                "description": (
                    "Tính toán kế hoạch tiết kiệm chính xác cho một mục tiêu tài chính dựa trên dữ liệu thực tế của user: "
                    "số tiền cần tích lũy thêm (chỉ trừ tiền đã góp nếu khớp đúng mục tiêu sẵn có), số tiền cần để dành mỗi tháng, "
                    "và ước tính số tháng hoàn thành theo thặng dư hiện tại."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "target_amount": {"type": "integer", "description": "Tổng số tiền mục tiêu bằng VND (vd: 25000000)"},
                        "months": {"type": "integer", "description": "Số tháng mong muốn hoàn thành (1..120, tùy chọn)"},
                        "goal_name": {"type": "string", "description": "Tên mục tiêu (nếu đang góp cho mục tiêu có sẵn trong saving_goals)"},
                    },
                    "required": ["target_amount"],
                },
            },
            {
                "name": "get_notifications_and_categories",
                "description": (
                    "Lấy các thông báo cảnh báo gần đây (vượt ngân sách 80%/100%, mục tiêu tiết kiệm) "
                    "cùng danh sách danh mục thu/chi/tiết kiệm hợp lệ trên hệ thống SmartFin."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "unread_only": {"type": "boolean", "description": "Chỉ lọc thông báo chưa đọc"},
                        "limit": {"type": "integer", "description": "Số thông báo tối đa cần lấy (1..20, mặc định 10)"},
                    },
                },
            },
        ]
    }
]
