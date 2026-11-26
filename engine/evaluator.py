"""Outcome-prediction and fidelity evaluator agent scoring candidates on 0-15."""

from __future__ import annotations

import json
from typing import Any

from engine.llm_client import LLMClient
from engine.scoring_rubric import compute_evaluation_score


class OutcomeEvaluator:
    """Predicts what a coding agent would produce from candidate_output and scores 0-15."""

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    async def evaluate(
        self,
        raw_text: str,
        intent_data: dict[str, Any],
        context_data: dict[str, Any],
        web_data: dict[str, Any],
        candidate_output: str,
        iteration: int = 1,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        checklist = intent_data.get("detail_checklist") or []
        desired = intent_data.get("desired_outcome") or ""
        prompt = (
            "Sen Çıktı Değerlendirme ve Sonuç Tahmin Denetçisisin.\n"
            "Görevin:\n"
            "1. Aday metin bir kodlama ajanına (Antigravity/ChatGPT/OpenCode) verilirse **tam olarak ne üreteceğini** tahmin et (`predicted_outcome`).\n"
            "2. `predicted_outcome` ile kullanıcının asıl hedefini (`desired_outcome`) ve `detail_checklist` maddelerini en ufak ayrıntısına kadar karşılaştır.\n"
            "3. Metin kullanıcının ilk isteğinden başka bir yöne sapmışsa `drift_detected: true` işaretle.\n"
            "4. Her alt kriteri nesnel puanla (tam puan=15 çok nadir; sadece olasılığı en yüksek ve eksiksiz metne verilir; 8 altı vasat/eksik):\n"
            "   - intent_fidelity (0..4): İlk metnin niyetine sadakat\n"
            "   - detail_coverage (0..3): En ufak ayrıntıların korunması\n"
            "   - vision_context_fit (0..3): Vizyon + hafıza/MCP/web bağlam uyumu\n"
            "   - outcome_convergence (0..3): Tahmini çıktının istenilen sonuca yaklaşma olasılığı\n"
            "   - agent_clarity (0..2): Kodlama ajanı için netlik ve uygulanabilirlik\n\n"
            f"Ham İstek:\n{raw_text[:1200]}\n\n"
            f"İstenilen Sonuç: {desired}\n"
            f"Detay Kontrol Listesi: {json.dumps(checklist[:15], ensure_ascii=False)}\n"
            f"Web Bulguları: {json.dumps(web_data.get('facts', [])[:5], ensure_ascii=False)}\n"
            f"Hafıza/Proje Bağlamı: {json.dumps(context_data.get('memories', [])[:3], ensure_ascii=False)}\n\n"
            f"Aday Çıktı (İterasyon {iteration}):\n{candidate_output[:2400]}\n\n"
            "Sadece şu JSON şemasını döndür:\n"
            '{"predicted_outcome":"...","drift_detected":false,"drift_notes":"...",'
            '"sub_scores":{"intent_fidelity":3.2,"detail_coverage":2.4,"vision_context_fit":2.3,"outcome_convergence":2.4,"agent_clarity":1.7},'
            '"missing_details":["..."],"improvement_instructions":"..."}'
        )

        parsed, usage, _ = await self.llm.complete_json(
            messages=[{"role": "user", "content": prompt}],
            model=self.llm.cfg.evaluator_model,
            max_tokens=self.llm.cfg.evaluator_max_tokens,
        )

        drift = bool(parsed.get("drift_detected", False))
        raw_subs = parsed.get("sub_scores") if isinstance(parsed.get("sub_scores"), dict) else {}
        if not raw_subs:
            raw_subs = {
                "intent_fidelity": 2.5,
                "detail_coverage": 2.0,
                "vision_context_fit": 2.0,
                "outcome_convergence": 2.0,
                "agent_clarity": 1.5,
            }

        scored = compute_evaluation_score(
            raw_subs,
            drift_detected=drift,
            target_score=self.llm.cfg.target_score,
        )

        result = {
            "iteration": iteration,
            "raw_intent_summary": intent_data.get("raw_intent_summary", raw_text[:200]),
            "desired_outcome": desired,
            "predicted_outcome": parsed.get("predicted_outcome", ""),
            "drift_detected": drift,
            "drift_notes": parsed.get("drift_notes", ""),
            "sub_scores": scored["sub_scores"],
            "total_score": scored["total_score"],
            "tier_code": scored["tier_code"],
            "tier_label": scored["tier_label"],
            "needs_refinement": scored["needs_refinement"],
            "missing_details": parsed.get("missing_details") or [],
            "improvement_instructions": parsed.get("improvement_instructions", ""),
        }
        return result, usage
