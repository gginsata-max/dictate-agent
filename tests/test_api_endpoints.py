"""FastAPI REST & WebSocket integration tests with mocked orchestrator."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from config_loader import BASE_DIR, load_config
from daemon.server import create_app
from engine.knowledge_loader import KnowledgeBase
from engine.orchestrator import Orchestrator
from memory.store import MemoryStore
from tests.test_orchestrator_mocked import MockLLMClient


def test_api_routes_and_websocket(tmp_path: Path) -> None:
    cfg = load_config()
    cfg.db_path = tmp_path / "api_test.sqlite"
    cfg.clipboard.auto_copy = False
    store = MemoryStore(cfg.db_path)
    kb = KnowledgeBase(BASE_DIR / "knowledge")
    orch = Orchestrator(cfg=cfg, store=store, kb=kb, llm=MockLLMClient(cfg.llm))  # type: ignore[arg-type]
    app = create_app(cfg=cfg, orchestrator=orch)

    with TestClient(app) as client:
        h = client.get("/api/health")
        assert h.status_code == 200
        assert h.json()["ok"] is True

        p = client.post("/api/dictate/process", json={"text": "Kivy pop-up ve SQLite WAL tasarla.", "mode": "deep"})
        assert p.status_code == 200
        data = p.json()
        sid = data["session_id"]
        assert data["evaluation"]["total_score"] == 14.0

        c = client.post(f"/api/sessions/{sid}/chat", json={"text": "Esc ile gizlensin."})
        assert c.status_code == 200

        s_list = client.get("/api/sessions").json()
        assert len(s_list) == 1

        mem = client.post("/api/memories", json={"title": "Stil", "content": "Vanilla JS kullan", "domain": "ui_ux"})
        assert mem.status_code == 200
        assert len(client.get("/api/memories/search", params={"q": "Vanilla"}).json()) >= 1

        vis = client.post("/api/visions", json={"title": "Test Vizyon", "statement": "Yüksek doğruluk"})
        assert vis.status_code == 200

        assert client.get("/api/knowledge").status_code == 200
        assert client.get("/").status_code == 200

        with client.websocket_connect("/ws/live") as ws:
            res = client.post("/api/popup/command", json={"command": "show"})
            assert res.json()["clients"] >= 1
            msg = ws.receive_json()
            assert msg["event"] == "popup_command"
            assert msg["data"]["command"] == "show"
