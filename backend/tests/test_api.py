import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402

client = TestClient(main.app)


def test_health_shape():
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["phase"] == 0
    assert body["version"] == main.VERSION
    assert set(body["checks"]) == {"config", "autogen", "torch_mps", "chain", "ollama"}
    for check in body["checks"].values():
        assert isinstance(check["ok"], bool)
        assert isinstance(check["detail"], str)
    assert body["checks"]["config"]["ok"] is True


def test_optional_failure_does_not_break_health(monkeypatch):
    bad = {"ok": False, "detail": "forced failure"}
    for name in ("check_autogen", "check_torch", "check_chain", "check_ollama"):
        monkeypatch.setattr(main, name, lambda: bad)
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["checks"]["chain"] == bad


def test_ws_hello():
    with client.websocket_connect("/api/ws") as conn:
        msg = conn.receive_json()
    assert msg == {"type": "hello", "version": main.VERSION}
