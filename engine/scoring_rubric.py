"""Deterministic 0-15 outcome-prediction and fidelity scoring rubric."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

CRITERIA_MAX: dict[str, float] = {
    "intent_fidelity": 4.0,
    "detail_coverage": 3.0,
    "vision_context_fit": 3.0,
    "outcome_convergence": 3.0,
    "agent_clarity": 2.0,
}


@dataclass(frozen=True)
class TierInfo:
    code: str
    label: str


def classify_score(total: float) -> TierInfo:
    """Map deterministic 0-15 score to its quality tier."""
    s = round(max(0.0, min(15.0, float(total))), 2)
    if s >= 15.0:
        return TierInfo("peak", "Tam Puan (15/15) — Hedef sonucu üretme olasılığı en yüksek optimal metin")
    if s >= 12.0:
        return TierInfo("very_good", "Çok İyi (12–14.9) — Üst düzey sonuç olasılığı")
    if s >= 10.0:
        return TierInfo("good", "İyi (10–11.9) — Güçlü seviye")
    if s >= 8.0:
        return TierInfo("acceptable", "Kabul Edilebilir (8–9.9) — Temel seviye")
    if s >= 6.0:
        return TierInfo("mediocre", "Vasat (6–7.9) — Eksik/belirsiz, revizyon gerekli")
    return TierInfo("below_mediocre", "Vasat Altı (<6) — Yetersiz, zorunlu revizyon")


def compute_evaluation_score(
    raw_sub_scores: dict[str, Any],
    drift_detected: bool = False,
    target_score: float = 12.0,
) -> dict[str, Any]:
    """Clamp each criterion, compute deterministic sum (0-15), and decide refinement."""
    clamped: dict[str, float] = {}
    for key, max_val in CRITERIA_MAX.items():
        val = raw_sub_scores.get(key, 0.0)
        try:
            num = float(val)
        except (TypeError, ValueError):
            num = 0.0
        clamped[key] = round(max(0.0, min(max_val, num)), 2)

    total = round(sum(clamped.values()), 2)
    tier = classify_score(total)
    needs_refinement = drift_detected or (total < target_score)

    return {
        "sub_scores": clamped,
        "total_score": total,
        "tier_code": tier.code,
        "tier_label": tier.label,
        "needs_refinement": needs_refinement,
    }
