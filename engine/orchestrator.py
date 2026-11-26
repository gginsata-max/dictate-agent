"""Multi-agent orchestrator: routing -> parallel subagents -> streaming synthesis -> 0-15 refinement -> clipboard."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from config_loader import AppConfig
from engine.evaluator import OutcomeEvaluator
from engine.knowledge_loader import KnowledgeBase
from engine.llm_client import LLMClient
from engine.scorer import LocalScorer, RoutingDecision
from engine.scoring_rubric import compute_evaluation_score
from engine.subagents import ContextProjectSubagent, IntentVisionSubagent, WebResearchSubagent
from memory.store import MemoryStore
from tools.clipboard import copy_to_clipboard, notify_desktop
from tools.registry import ToolRegistry

EventCallback = Callable[[str, dict[str, Any]], Awaitable[None]]


def _extract_final_prompt_block(text: str) -> str:
    m = re.search(r"```(?:markdown|prompt|text)?\s*([\s\S]*?)\s*```", text)
    if m and len(m.group(1).strip()) > 30:
        return m.group(1).strip()
    return text.strip()


class Orchestrator:
    """Coordinates the full dictation-to-prompt pipeline and interactive chat refinement."""

    def __init__(
        self,
        cfg: AppConfig,
        store: MemoryStore,
        kb: KnowledgeBase,
        llm: LLMClient | None = None,
        tools: ToolRegistry | None = None,
    ) -> None:
        self.cfg = cfg
        self.store = store
        self.kb = kb
        self.llm = llm or LLMClient(cfg.llm)
        self.tools = tools or ToolRegistry(cfg)
        self.scorer = LocalScorer(kb)
        self.intent_agent = IntentVisionSubagent(self.llm, kb)
        self.context_agent = ContextProjectSubagent(store, self.tools)
        self.web_agent = WebResearchSubagent(self.llm, self.tools)
        self.evaluator = OutcomeEvaluator(self.llm)
        self._listeners: list[EventCallback] = []

    def add_listener(self, cb: EventCallback) -> None:
        if cb not in self._listeners:
            self._listeners.append(cb)

    def remove_listener(self, cb: EventCallback) -> None:
        if cb in self._listeners:
            self._listeners.remove(cb)

    async def emit(self, event_type: str, payload: dict[str, Any]) -> None:
        for cb in list(self._listeners):
            try:
                await cb(event_type, payload)
            except Exception:
                pass

    def _build_knowledge_snippet(self, routing: RoutingDecision) -> str:
        docs = self.kb.get_by_ids(
            [*routing.selected_workflows, *routing.selected_rules, *routing.selected_skills]
        )
        parts = [f"[{d.kind.upper()}: {d.id}]\n{d.body}" for d in docs]
        return "\n\n".join(parts)

    async def _stream_synthesis(
        self,
        session_id: int,
        raw_text: str,
        routing: RoutingDecision,
        intent_out: dict[str, Any],
        context_out: dict[str, Any],
        web_out: dict[str, Any],
        visions: list[dict[str, Any]],
        refinement_feedback: dict[str, Any] | None = None,
        previous_candidate: str = "",
    ) -> tuple[str, dict[str, Any]]:
        knowledge_text = self._build_knowledge_snippet(routing)
        vision_text = "\n".join(f"- {v['title']}: {v['statement']}" for v in visions[:2])

        if refinement_feedback:
            user_prompt = (
                "Önceki aday çıktıyı, kullanıcının ASIL NİYETİNDEN SAPMADAN sadece aşağıdaki eksik ve uyarıları gidererek revize et.\n"
                f"Ham İstek:\n{raw_text}\n\n"
                f"Önceki Çıktı:\n{previous_candidate}\n\n"
                f"Eksik Ayrıntılar: {json.dumps(refinement_feedback.get('missing_details', []), ensure_ascii=False)}\n"
                f"Sapma Notu: {refinement_feedback.get('drift_notes', '')}\n"
                f"İyileştirme Talimatı: {refinement_feedback.get('improvement_instructions', '')}\n\n"
                "Doğrudan kopyalanıp yapıştırılabilir nihai temiz promptu üret."
            )
        else:
            user_prompt = (
                "Aşağıdaki ham dikteyi, alt-ajan bulguları, aktif vizyon ve seçili kurallar/iş akışlarıyla birleştirerek "
                "bir kodlama ajanına (Antigravity / ChatGPT / OpenCode) verilecek net, eksiksiz ve sadık nihai prompta dönüştür.\n\n"
                f"Vizyon:\n{vision_text}\n\n"
                f"Seçili Kurallar & İş Akışları:\n{knowledge_text}\n\n"
                f"Niyet & Detay Kontrol Listesi:\n{json.dumps(intent_out, ensure_ascii=False)}\n\n"
                f"Hafıza & Proje/MCP Bağlamı:\n{json.dumps(context_out, ensure_ascii=False)}\n\n"
                f"Web Araştırması:\n{json.dumps(web_out, ensure_ascii=False)}\n\n"
                f"Ham Dikte:\n{raw_text}\n\n"
                "Doğrudan panoya alınıp ajana yapıştırılacak temiz Türkçe çıktıyı üret."
            )

        messages = [
            {"role": "system", "content": self.kb.system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        chunks: list[str] = []
        usage: dict[str, Any] = {}
        async for item in self.llm.stream_chat(
            messages=messages,
            model=self.llm.cfg.synthesis_model,
            max_tokens=self.llm.cfg.synthesis_max_tokens,
        ):
            delta = item.get("delta") or ""
            if delta:
                chunks.append(delta)
                await self.emit(
                    "stream_delta",
                    {"session_id": session_id, "delta": delta, "is_refinement": bool(refinement_feedback)},
                )
            if item.get("usage"):
                usage = item["usage"]

        return "".join(chunks).strip(), usage

    async def _distill_memory_if_valuable(
        self,
        session_id: int,
        domain: str,
        raw_text: str,
        final_text: str,
    ) -> None:
        if len(raw_text.split()) < 15:
            return
        try:
            prompt = (
                "Aşağıdaki oturumdan gelecek diktelerde hatırlanması faydalı 1 kısa kalıcı tercih veya proje gerçeği çıkar. "
                "Yoksa `keep: false` döndür.\n"
                f"Ham: {raw_text[:500]}\nSonuç: {final_text[:500]}\n"
                'JSON: {"keep":true,"category":"preference","title":"...","content":"...","keywords":"..."}'
            )
            parsed, _, _ = await self.llm.complete_json(
                messages=[{"role": "user", "content": prompt}],
                model=self.llm.cfg.fast_model,
                max_tokens=200,
            )
            if parsed.get("keep") and parsed.get("title") and parsed.get("content"):
                await asyncio.to_thread(
                    self.store.add_memory,
                    title=str(parsed["title"]),
                    content=str(parsed["content"]),
                    category=str(parsed.get("category", "summary")),
                    domain=domain,
                    keywords=str(parsed.get("keywords", domain)),
                    session_id=session_id,
                )
        except Exception:
            pass

    async def process_dictation(
        self,
        raw_text: str,
        session_id: int | None = None,
        mode: str | None = None,
        project_path: str | None = None,
    ) -> dict[str, Any]:
        """Full multi-agent pipeline for a dictation or prompt request."""
        if session_id is None:
            sess = await asyncio.to_thread(
                self.store.create_session,
                title=raw_text[:50].strip() or "Yeni Dikte",
                active_project_path=project_path,
                mode=mode or "deep",
            )
            session_id = sess["id"]

        await asyncio.to_thread(self.store.add_message, session_id, "user_dictation", raw_text)
        routing = self.scorer.route(raw_text, project_path=project_path, forced_mode=mode)
        await asyncio.to_thread(
            self.store.update_session,
            session_id,
            detected_domain=routing.primary_domain,
            mode=routing.recommended_mode,
        )
        await self.emit("scoring_routed", {"session_id": session_id, "routing": routing.to_dict()})

        visions = await asyncio.to_thread(self.store.list_visions, True)
        turn_id = uuid.uuid4().hex[:12]

        if routing.recommended_mode == "deep":
            await self.emit("subagent_start", {"session_id": session_id, "agents": ["intent_vision", "context_project", "web_research"]})
            intent_res, context_res, web_res = await asyncio.gather(
                self.intent_agent.run(raw_text, routing, visions),
                self.context_agent.run(raw_text, session_id, routing, project_path),
                self.web_agent.run(raw_text, routing),
            )
            for res in (intent_res, context_res, web_res):
                await asyncio.to_thread(
                    self.store.add_agent_run,
                    session_id=session_id,
                    turn_id=turn_id,
                    agent_name=res["agent_name"],
                    status=res["status"],
                    input_summary=raw_text[:200],
                    output_data=res["output"],
                    tools_used=res["tools_used"],
                    duration_ms=res["duration_ms"],
                    token_usage=res["token_usage"],
                )
                await self.emit("subagent_done", {"session_id": session_id, **res})
        else:
            intent_res = {
                "output": {
                    "raw_intent_summary": raw_text[:250],
                    "desired_outcome": raw_text[:250],
                    "detail_checklist": [raw_text[:250]],
                }
            }
            context_res = await self.context_agent.run(raw_text, session_id, routing, project_path)
            web_res = {"output": {"skipped": True, "facts": []}}

        best_candidate, synth_usage = await self._stream_synthesis(
            session_id=session_id,
            raw_text=raw_text,
            routing=routing,
            intent_out=intent_res["output"],
            context_out=context_res["output"],
            web_out=web_res["output"],
            visions=visions,
        )

        best_eval: dict[str, Any]
        if routing.recommended_mode == "deep":
            best_eval, _ = await self.evaluator.evaluate(
                raw_text=raw_text,
                intent_data=intent_res["output"],
                context_data=context_res["output"],
                web_data=web_res["output"],
                candidate_output=best_candidate,
                iteration=1,
            )
            await asyncio.to_thread(
                self.store.add_evaluation,
                session_id=session_id,
                iteration=1,
                raw_intent_summary=best_eval["raw_intent_summary"],
                desired_outcome=best_eval["desired_outcome"],
                predicted_outcome=best_eval["predicted_outcome"],
                drift_detected=best_eval["drift_detected"],
                drift_notes=best_eval["drift_notes"],
                sub_scores=best_eval["sub_scores"],
                total_score=best_eval["total_score"],
                tier_code=best_eval["tier_code"],
                tier_label=best_eval["tier_label"],
                missing_details=best_eval["missing_details"],
                improvement_instructions=best_eval["improvement_instructions"],
            )
            await self.emit("evaluation_done", {"session_id": session_id, "evaluation": best_eval})

            for rnd in range(2, self.cfg.llm.max_refinement_rounds + 2):
                if not best_eval["needs_refinement"]:
                    break
                refined, _ = await self._stream_synthesis(
                    session_id=session_id,
                    raw_text=raw_text,
                    routing=routing,
                    intent_out=intent_res["output"],
                    context_out=context_res["output"],
                    web_out=web_res["output"],
                    visions=visions,
                    refinement_feedback=best_eval,
                    previous_candidate=best_candidate,
                )
                new_eval, _ = await self.evaluator.evaluate(
                    raw_text=raw_text,
                    intent_data=intent_res["output"],
                    context_data=context_res["output"],
                    web_data=web_res["output"],
                    candidate_output=refined,
                    iteration=rnd,
                )
                await asyncio.to_thread(
                    self.store.add_evaluation,
                    session_id=session_id,
                    iteration=rnd,
                    raw_intent_summary=new_eval["raw_intent_summary"],
                    desired_outcome=new_eval["desired_outcome"],
                    predicted_outcome=new_eval["predicted_outcome"],
                    drift_detected=new_eval["drift_detected"],
                    drift_notes=new_eval["drift_notes"],
                    sub_scores=new_eval["sub_scores"],
                    total_score=new_eval["total_score"],
                    tier_code=new_eval["tier_code"],
                    tier_label=new_eval["tier_label"],
                    missing_details=new_eval["missing_details"],
                    improvement_instructions=new_eval["improvement_instructions"],
                )
                await self.emit("evaluation_done", {"session_id": session_id, "evaluation": new_eval})
                if new_eval["total_score"] >= best_eval["total_score"]:
                    best_candidate = refined
                    best_eval = new_eval
        else:
            fast_score = compute_evaluation_score(
                {"intent_fidelity": 3.0, "detail_coverage": 2.2, "vision_context_fit": 2.2, "outcome_convergence": 2.2, "agent_clarity": 1.6},
                drift_detected=False,
                target_score=self.cfg.llm.target_score,
            )
            best_eval = {
                "iteration": 1,
                "raw_intent_summary": raw_text[:200],
                "desired_outcome": raw_text[:200],
                "predicted_outcome": "Hızlı mod temiz prompt.",
                "drift_detected": False,
                "drift_notes": "",
                **fast_score,
                "missing_details": [],
                "improvement_instructions": "",
            }

        copied = False
        if self.cfg.clipboard.auto_copy:
            copied = await asyncio.to_thread(copy_to_clipboard, best_candidate)
            if copied:
                await asyncio.to_thread(notify_desktop, "Dictate Agent", f"Panoya kopyalandı ({best_eval['total_score']}/15)")

        final_out = await asyncio.to_thread(
            self.store.add_final_output,
            session_id,
            best_candidate,
            best_eval["total_score"],
            best_eval["tier_label"],
            copied,
        )
        await asyncio.to_thread(
            self.store.add_message,
            session_id,
            "assistant",
            best_candidate,
            {"score": best_eval["total_score"], "tier": best_eval["tier_code"], "usage": synth_usage},
        )

        await self.emit(
            "final_output_ready",
            {
                "session_id": session_id,
                "final_output": final_out,
                "evaluation": best_eval,
                "copied": copied,
            },
        )
        asyncio.create_task(self._distill_memory_if_valuable(session_id, routing.primary_domain, raw_text, best_candidate))

        return {
            "session_id": session_id,
            "routing": routing.to_dict(),
            "final_output": final_out,
            "evaluation": best_eval,
            "copied_to_clipboard": copied,
        }

    async def process_chat_turn(self, session_id: int, user_text: str) -> dict[str, Any]:
        """Interactive pop-up chat to refine the current FinalOutput (supports web/MCP tools)."""
        await asyncio.to_thread(self.store.add_message, session_id, "user_chat", user_text)
        detail = await asyncio.to_thread(self.store.get_session_detail, session_id)
        if not detail:
            raise ValueError(f"Oturum bulunamadı: {session_id}")

        project_path = detail["session"].get("active_project_path")
        routing = self.scorer.route(user_text, project_path=project_path, forced_mode="fast")

        tool_context: dict[str, Any] = {}
        tools_used: list[str] = []
        if routing.needs_web_search and routing.web_query_hint:
            tools_used.append("web_search")
            tool_context["web"] = await self.tools.run_web_research(routing.web_query_hint, max_results=3, fetch_top=1)
        if routing.needs_mcp and project_path:
            tools_used.append("mcp:project_status")
            tool_context["mcp"] = await self.tools.run_mcp_status(project_path)

        latest_out = detail["final_outputs"][0]["content"] if detail["final_outputs"] else ""
        history = [{"role": "user" if m["role"].startswith("user") else "assistant", "content": m["content"][:600]} for m in detail["messages"][-6:-1]]

        system_msg = (
            "Sen Dictate Agent'ın etkileşimli geliştirme asistanısın. "
            "Kullanıcı mevcut nihai promptu seninle sohbet ederek geliştirmek istiyor. "
            "Önce kısa bir yanıt ver, ardından güncellenmiş tam promptu mutlaka ```markdown ... ``` kod bloğu içinde yaz."
        )
        user_msg = (
            f"Mevcut Nihai Çıktı:\n{latest_out}\n\n"
            f"Araç Bulguları:\n{json.dumps(tool_context, ensure_ascii=False)[:1500]}\n\n"
            f"Kullanıcı İsteği:\n{user_text}"
        )

        chunks: list[str] = []
        async for item in self.llm.stream_chat(
            messages=[{"role": "system", "content": system_msg}, *history, {"role": "user", "content": user_msg}],
            model=self.llm.cfg.synthesis_model,
            max_tokens=self.llm.cfg.synthesis_max_tokens,
        ):
            delta = item.get("delta") or ""
            if delta:
                chunks.append(delta)
                await self.emit("stream_delta", {"session_id": session_id, "delta": delta, "is_chat": True})

        full_reply = "".join(chunks).strip()
        updated_prompt = _extract_final_prompt_block(full_reply)

        copied = False
        if self.cfg.clipboard.auto_copy and updated_prompt:
            copied = await asyncio.to_thread(copy_to_clipboard, updated_prompt)

        prev_score = detail["final_outputs"][0]["score_total"] if detail["final_outputs"] else 10.0
        prev_tier = detail["final_outputs"][0]["score_tier"] if detail["final_outputs"] else "Chat Güncellemesi"
        final_out = await asyncio.to_thread(
            self.store.add_final_output,
            session_id,
            updated_prompt,
            prev_score,
            prev_tier,
            copied,
        )
        await asyncio.to_thread(
            self.store.add_message,
            session_id,
            "assistant",
            full_reply,
            {"tools_used": tools_used, "updated_output_id": final_out["id"]},
        )
        await self.emit(
            "final_output_ready",
            {"session_id": session_id, "final_output": final_out, "copied": copied, "tools_used": tools_used},
        )
        return {
            "session_id": session_id,
            "reply": full_reply,
            "final_output": final_out,
            "copied_to_clipboard": copied,
            "tools_used": tools_used,
        }
