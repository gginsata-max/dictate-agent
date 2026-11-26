"""Tests full orchestrator pipeline (parallel subagents -> synthesis -> 0-15 refinement -> chat) with mocked LLM."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from config_loader import BASE_DIR, load_config
from engine.knowledge_loader import KnowledgeBase
from engine.orchestrator import Orchestrator
from memory.store import MemoryStore


class MockLLMClient:
    def __init__(self, cfg: Any) -> None:
        self.cfg = cfg
        self.eval_calls = 0

    async def complete_json(self, messages: list[dict[str, str]], model: str | None = None, max_tokens: int = 550) -> tuple[dict[str, Any], dict[str, Any], str]:
        content = messages[-1]["content"]
        if "Niyet ve Vizyon Analiz Alt-Ajanısın" in content:
            return (
                {
                    "raw_intent_summary": "Kivy pop-up ve SQLite WAL ile prompt derleyici.",
                    "desired_outcome": "Çalışan bir FastAPI + Kivy + SQLite WAL sistemi.",
                    "detail_checklist": ["SQLite WAL", "0-15 puanlama", "Kivy pop-up"],
                    "vision_alignment_notes": "Global vizyonla tam uyumlu.",
                    "corrected_terms": {"ELK": "LLM"},
                },
                {"total_tokens": 50},
                "{}",
            )
        if "Çıktı Değerlendirme" in content:
            self.eval_calls += 1
            if self.eval_calls == 1:
                return (
                    {
                        "predicted_outcome": "Kısmi çıktı.",
                        "drift_detected": False,
                        "drift_notes": "",
                        "sub_scores": {
                            "intent_fidelity": 2.5,
                            "detail_coverage": 1.8,
                            "vision_context_fit": 2.0,
                            "outcome_convergence": 1.8,
                            "agent_clarity": 1.4,
                        },
                        "missing_details": ["0-15 rubrik alt kriterleri"],
                        "improvement_instructions": "0-15 puanlama detayını ekle.",
                    },
                    {"total_tokens": 40},
                    "{}",
                )
            return (
                {
                    "predicted_outcome": "Tam uyumlu kodlama ajanı promptu.",
                    "drift_detected": False,
                    "drift_notes": "",
                    "sub_scores": {
                        "intent_fidelity": 3.8,
                        "detail_coverage": 2.8,
                        "vision_context_fit": 2.7,
                        "outcome_convergence": 2.8,
                        "agent_clarity": 1.9,
                    },
                    "missing_details": [],
                    "improvement_instructions": "",
                },
                {"total_tokens": 40},
                "{}",
            )
        return ({"keep": False}, {"total_tokens": 10}, "{}")

    async def stream_chat(self, messages: list[dict[str, str]], model: str | None = None, max_tokens: int = 1100, temperature: float | None = None) -> AsyncIterator[dict[str, Any]]:
        text = "```markdown\n# Hedef\nSQLite WAL, 0-15 rubrik ve Kivy pop-up içeren sistem.\n```"
        for ch in (text[:35], text[35:]):
            yield {"delta": ch, "usage": None}
        yield {"delta": "", "usage": {"total_tokens": 60}}


def test_orchestrator_refinement_and_chat(tmp_path: Path) -> None:
    cfg = load_config()
    cfg.db_path = tmp_path / "orch.sqlite"
    cfg.clipboard.auto_copy = False
    store = MemoryStore(cfg.db_path)
    kb = KnowledgeBase(BASE_DIR / "knowledge")
    mock_llm = MockLLMClient(cfg.llm)
    orch = Orchestrator(cfg=cfg, store=store, kb=kb, llm=mock_llm)  # type: ignore[arg-type]

    async def _run() -> None:
        res = await orch.process_dictation(
            raw_text="ELK yerine LLM kullan, SQLite WAL olsun, 0-15 puanla ve Kivy pop-up yap.",
            mode="deep",
        )
        assert res["evaluation"]["total_score"] == 14.0
        assert res["evaluation"]["tier_code"] == "very_good"

        chat_res = await orch.process_chat_turn(res["session_id"], "Buna bir de kısayol ekle.")
        assert chat_res["final_output"]["version"] == 2

    try:
        asyncio.run(_run())
    finally:
        store.close()
