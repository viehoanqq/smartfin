"""Live smoke trace for Chatbot Function Calling, suggestions, guardrail, and BE tools (DB rolled back)."""
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.ai.chat.tools import execute_tool
from app.core.security import create_access_token
from app.db.session import engine, get_db
from app.models.domain import User
from main import app


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    connection = engine.connect()
    outer = connection.begin()

    def isolated_db():
        with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
            yield db

    app.dependency_overrides[get_db] = isolated_db
    try:
        with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
            user = (
                db.query(User).filter(User.email == "davidnguyen@gmail.com").first()
                or db.query(User).filter(User.role == "user").first()
            )
            if user is None:
                raise RuntimeError("Cần ít nhất một tài khoản role='user' trong DB để test.")
            print(f"=== Seeded User: id={user.id}, email={user.email} ===")

            headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}
            client = TestClient(app)

            print("\n=== [1] GET /api/v1/chat/suggestions ===")
            sug_res = client.get("/api/v1/chat/suggestions", headers=headers)
            print("HTTP", sug_res.status_code)
            print(json.dumps(sug_res.json(), ensure_ascii=False, indent=2))
            assert sug_res.status_code == 200

            print("\n=== [2] Off-topic guardrail test ===")
            oos_res = client.post(
                "/api/v1/chat/messages",
                json={"message": "cho tôi công thức pitagor"},
                headers=headers,
            )
            print("HTTP", oos_res.status_code)
            print(json.dumps(oos_res.json(), ensure_ascii=False, indent=2))
            assert oos_res.status_code == 200
            assert oos_res.json()["message"]["links"] == []

            print("\n=== [3] Live Gemini Function Calling + Deep-Links ===")
            chat_res = client.post(
                "/api/v1/chat/messages",
                json={"message": "Tháng này tôi tiêu hết bao nhiêu và khoản chi nào lớn nhất?"},
                headers=headers,
            )
            print("HTTP", chat_res.status_code)
            print(json.dumps(chat_res.json(), ensure_ascii=False, indent=2))
            assert chat_res.status_code == 200

            print("\n=== [4] Direct Backend Tool: get_cashflow_summary ===")
            cf = execute_tool(db, user.id, "get_cashflow_summary", {})
            print(json.dumps({
                "period": cf.get("period"),
                "totals": cf.get("totals"),
                "top_categories": (cf.get("top_categories") or [])[:3],
            }, ensure_ascii=False, indent=2))
    finally:
        app.dependency_overrides.clear()
        outer.rollback()
        connection.close()
        print("\n[DB Rollback verified cleanly - không làm bẩn dữ liệu DB]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
