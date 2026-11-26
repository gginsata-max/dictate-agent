"""Tests for deterministic 0-15 outcome-prediction scoring rubric."""

from __future__ import annotations

from engine.scoring_rubric import classify_score, compute_evaluation_score


def test_score_tiers_and_clamping() -> None:
    assert classify_score(0.0).code == "below_mediocre"
    assert classify_score(5.9).code == "below_mediocre"
    assert classify_score(6.0).code == "mediocre"
    assert classify_score(7.9).code == "mediocre"
    assert classify_score(8.0).code == "acceptable"
    assert classify_score(9.9).code == "acceptable"
    assert classify_score(10.0).code == "good"
    assert classify_score(11.9).code == "good"
    assert classify_score(12.0).code == "very_good"
    assert classify_score(14.5).code == "very_good"
    assert classify_score(15.0).code == "peak"

    res = compute_evaluation_score(
        {
            "intent_fidelity": 99,  # clamped to 4.0
            "detail_coverage": 3.0,
            "vision_context_fit": 3.0,
            "outcome_convergence": 3.0,
            "agent_clarity": 2.0,
        },
        drift_detected=False,
        target_score=12.0,
    )
    assert res["total_score"] == 15.0
    assert res["tier_code"] == "peak"
    assert res["needs_refinement"] is False


def test_drift_forces_refinement_even_high_score() -> None:
    res = compute_evaluation_score(
        {
            "intent_fidelity": 3.5,
            "detail_coverage": 2.5,
            "vision_context_fit": 2.5,
            "outcome_convergence": 2.5,
            "agent_clarity": 2.0,
        },
        drift_detected=True,
        target_score=12.0,
    )
    assert res["total_score"] == 13.0
    assert res["needs_refinement"] is True
