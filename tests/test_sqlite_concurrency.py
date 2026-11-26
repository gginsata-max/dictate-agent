"""Tests for SQLite WAL mode, concurrent multi-threaded R/W, and FTS5 memory search."""

from __future__ import annotations

import concurrent.futures
from pathlib import Path

from sqlalchemy import text

from memory.store import MemoryStore


def test_wal_and_concurrent_rw(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "test_mem.sqlite")
    try:
        with store.engine.connect() as conn:
            mode = conn.execute(text("PRAGMA journal_mode;")).scalar_one()
            assert str(mode).lower() == "wal"

        sess = store.create_session(title="Eşzamanlı Test")

        def _worker(idx: int) -> int:
            store.add_message(sess["id"], "user_chat", f"Mesaj {idx}")
            mem = store.add_memory(
                title=f"Tercih {idx}",
                content=f"FastAPI ve SQLite WAL tercihi numara {idx}",
                domain="database",
                keywords="fastapi sqlite wal",
                session_id=sess["id"],
            )
            found = store.search_memories("sqlite wal", limit=5)
            assert len(found) >= 1
            return mem["id"]

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            ids = list(pool.map(_worker, range(20)))

        assert len(ids) == 20
        detail = store.get_session_detail(sess["id"])
        assert detail is not None
        assert len(detail["messages"]) == 20
        assert len(store.list_visions(active_only=True)) >= 1
    finally:
        store.close()
