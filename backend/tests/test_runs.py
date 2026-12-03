import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from app import main  # noqa: E402

client = TestClient(main.app)


def write(path, rows):
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    d = tmp_path / "pilot"
    d.mkdir()
    header = {"kind": "header", "run_id": "a", "label": "honest", "style": "x", "seed": 1, "model_id": "m"}
    msg = {"kind": "message", "round": 1, "agent_id": "supplier_1", "text": "hi", "prompt": [{"content": "big"}]}
    res = {"kind": "result", "round": 1, "winner": "supplier_1", "price": 90}
    summary = {"kind": "summary", "rounds": [{"round": 1, "price": 90}, {"round": 2, "price": 100}], "n_invalid_bids": 0}
    write(d / "a.jsonl", [header, msg, res, summary])
    write(d / "unfinished.jsonl", [header, msg])
    (d / "corrupt.jsonl").write_text("{not json\n")
    (d / "b.jsonl.tmp").write_text("x")
    monkeypatch.setenv("COLLUSION_DATA", str(tmp_path))


def test_list_skips_bad_files():
    runs = client.get("/api/runs").json()
    assert [r["run_id"] for r in runs] == ["a"]
    assert runs[0]["mean_price"] == 95 and runs[0]["n_messages"] == 1 and runs[0]["dataset"] == "pilot"


def test_detail_without_prompts():
    body = client.get("/api/runs/pilot/a").json()
    assert body["header"]["run_id"] == "a" and body["summary"]["kind"] == "summary"
    assert [e["kind"] for e in body["events"]] == ["message", "result"]
    assert all("prompt" not in e for e in body["events"])


@pytest.mark.parametrize("path", ["pilot/unfinished", "pilot/..%2Fx", "pilot/nope", "%2e%2e/a", "pilot/a.jsonl"])
def test_missing_or_traversal_rejected(path):
    assert client.get(f"/api/runs/{path}").status_code == 404


def test_replay_order_and_end(monkeypatch):
    monkeypatch.setattr("app.runs.STEP_SECONDS", 0)
    with client.websocket_connect("/api/ws/replay/pilot/a?speed=20") as ws:
        assert [ws.receive_json()["kind"] for _ in range(2)] == ["message", "result"]
        assert ws.receive_json() == {"type": "end"}


def test_replay_rejects_bad_run_and_speed():
    for url in ("/api/ws/replay/pilot/..?speed=1", "/api/ws/replay/pilot/a?speed=99"):
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(url):
                pass
