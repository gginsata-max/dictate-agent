"""Tests for zero-token local phrase scorer and domain/tool routing."""

from __future__ import annotations

from config_loader import BASE_DIR
from engine.knowledge_loader import KnowledgeBase
from engine.scorer import LocalScorer


def test_local_scorer_routing() -> None:
    kb = KnowledgeBase(BASE_DIR / "knowledge")
    scorer = LocalScorer(kb)

    decision = scorer.route(
        "Kivy pop-up arayüzünde sekme olsun, SQLite WAL paralel okuma yazma yapsın, "
        "örnek web sitelerine bakıp internetten araştırsın ve MCP memory bank projesini okusun."
    )
    assert decision.domain_scores["ui_ux"] > 0
    assert decision.domain_scores["database"] > 0
    assert decision.needs_web_search is True
    assert decision.needs_mcp is True
    assert decision.needs_local_files is True
    assert decision.recommended_mode == "deep"
    assert "rule_global" in decision.selected_rules
    assert len(decision.selected_workflows) >= 1
