"""Three parallel research subagents running concurrently on fast_model."""

from __future__ import annotations

import json
import time
from typing import Any

from engine.knowledge_loader import KnowledgeBase
from engine.llm_client import LLMClient
from engine.scorer import RoutingDecision
from memory.store import MemoryStore
from tools.registry import ToolRegistry


class IntentVisionSubagent:
    """Extracts exact user intent, desired outcome, micro-detail checklist, and vision fit."""

    name = "intent_vision_subagent"

    def __init__(self, llm: LLMClient, kb: KnowledgeBase) -> None:
        self.llm = llm
        self.kb = kb

    async def run(
        self,
        raw_text: str,
        routing: RoutingDecision,
        visions: list[dict[str, Any]],
    ) -> dict[str, Any]:
        t0 = time.monotonic()
        vision_text = "\n".join(
            f"- {v['title']} ({v['scope']}): {v['statement']}" for v in visions[:3]
        ) or "Varsayılan: Kullanıcının teknik niyetine ve detaylarına %100 sadık kal."

        prompt = (
            "Sen Niyet ve Vizyon Analiz Alt-Ajanısın. Görevin ham dikteyi analiz edip sadece JSON döndürmek.\n"
            "Kurallar:\n"
            "1. Ham metindeki EN UFAK ayrıntıyı bile (sayı, eşik, kısayol, araç, kısıt) `detail_checklist` listesine yaz.\n"
            "2. Dikte hatalarını (örn. 'ELK' -> 'LLM') bağlamdan anla ama asla farklı bir özellik uydurma.\n"
            "3. Geçmiş-şimdi-gelecek vizyonu ile bağlantıyı kur.\n\n"
            f"Aktif Vizyonlar:\n{vision_text}\n\n"
            f"Yerel Yönlendirme: domain={routing.primary_domain}, workflows={routing.selected_workflows}\n\n"
            f"Ham Metin:\n{raw_text}\n\n"
            "Sadece şu JSON şemasını döndür:\n"
            '{"raw_intent_summary":"...","desired_outcome":"...","detail_checklist":["..."],"vision_alignment_notes":"...","corrected_terms":{"eski":"yeni"}}'
        )
        parsed, usage, raw_resp = await self.llm.complete_json(
            messages=[{"role": "user", "content": prompt}],
            model=self.llm.cfg.fast_model,
            max_tokens=self.llm.cfg.subagent_max_tokens,
        )
        if not parsed:
            parsed = {
                "raw_intent_summary": raw_text[:280],
                "desired_outcome": "Kullanıcının belirttiği tüm gereksinimlerin eksiksiz uygulanması.",
                "detail_checklist": [raw_text[:200]],
                "vision_alignment_notes": vision_text[:200],
                "corrected_terms": {},
                "fallback_raw": raw_resp[:200],
            }
        return {
            "agent_name": self.name,
            "status": "completed",
            "output": parsed,
            "tools_used": [],
            "duration_ms": int((time.monotonic() - t0) * 1000),
            "token_usage": usage,
        }


class ContextProjectSubagent:
    """Gathers SQLite FTS5 memories, read-only MCP project status, and local file facts."""

    name = "context_project_subagent"

    def __init__(self, store: MemoryStore, tools: ToolRegistry) -> None:
        self.store = store
        self.tools = tools

    async def run(
        self,
        raw_text: str,
        session_id: int,
        routing: RoutingDecision,
        project_path: str | None = None,
    ) -> dict[str, Any]:
        t0 = time.monotonic()
        tools_used: list[str] = ["memory_fts5"]
        target_project = project_path or routing.detected_project_path

        ctx = await self.store.a_get_active_context(raw_text, session_id=session_id, project_path=target_project)
        mcp_data: dict[str, Any] = {}
        local_data: dict[str, Any] = {}

        if routing.needs_mcp and target_project:
            tools_used.append("mcp:project_status")
            mcp_res = await self.tools.run_mcp_status(target_project)
            if mcp_res.get("ok"):
                mcp_data["project_status"] = mcp_res.get("data")

        if routing.needs_local_files and target_project:
            tools_used.append("local_files:list_dir")
            dir_res = await self.tools.list_dir(target_project)
            if dir_res.get("ok"):
                local_data["entries"] = dir_res.get("entries", [])[:25]

        mem_summaries = [
            {"title": m["title"], "domain": m["domain"], "content": m["content"][:220]}
            for m in ctx.get("memories", [])[:5]
        ]
        recent_msgs = [
            {"role": m["role"], "content": m["content"][:180]}
            for m in ctx.get("recent_messages", [])[-4:]
        ]

        return {
            "agent_name": self.name,
            "status": "completed",
            "output": {
                "memories": mem_summaries,
                "recent_messages": recent_msgs,
                "mcp_project_status": mcp_data,
                "local_dir_entries": local_data.get("entries", []),
                "latest_output_preview": (ctx.get("latest_output") or {}).get("content", "")[:300],
            },
            "tools_used": tools_used,
            "duration_ms": int((time.monotonic() - t0) * 1000),
            "token_usage": {},
        }


class WebResearchSubagent:
    """Runs live web search + page extraction only when routing signals require web research."""

    name = "web_research_subagent"

    def __init__(self, llm: LLMClient, tools: ToolRegistry) -> None:
        self.llm = llm
        self.tools = tools

    async def run(self, raw_text: str, routing: RoutingDecision) -> dict[str, Any]:
        t0 = time.monotonic()
        if not routing.needs_web_search or not routing.web_query_hint:
            return {
                "agent_name": self.name,
                "status": "skipped",
                "output": {"skipped": True, "reason": "Web araması tetiklenmedi.", "findings": []},
                "tools_used": [],
                "duration_ms": int((time.monotonic() - t0) * 1000),
                "token_usage": {},
            }

        research = await self.tools.run_web_research(routing.web_query_hint, max_results=4, fetch_top=2)
        if not research.get("ok") or not research.get("results"):
            return {
                "agent_name": self.name,
                "status": "completed",
                "output": {"findings": [], "error": research.get("error", "Sonuç bulunamadı.")},
                "tools_used": ["web_search"],
                "duration_ms": int((time.monotonic() - t0) * 1000),
                "token_usage": {},
            }

        compact_sources = json.dumps(
            {
                "results": research["results"][:4],
                "pages": [{"url": p["url"], "title": p.get("title", ""), "text": p.get("text", "")[:900]} for p in research.get("pages", [])],
            },
            ensure_ascii=False,
        )
        prompt = (
            "Web Araştırma Alt-Ajanısın. Aşağıdaki web sonuçlarından kullanıcının isteğiyle doğrudan ilgili "
            "doğrulanmış gerçekleri ve kaynak URL'lerini kısa JSON olarak özetle.\n"
            f"Kullanıcı İsteği: {raw_text[:300]}\n"
            f"Kaynaklar:\n{compact_sources}\n\n"
            'Sadece JSON döndür: {"summary":"...","facts":["..."],"sources":["url1","url2"]}'
        )
        parsed, usage, _ = await self.llm.complete_json(
            messages=[{"role": "user", "content": prompt}],
            model=self.llm.cfg.fast_model,
            max_tokens=450,
        )
        if not parsed:
            parsed = {
                "summary": "Web araması tamamlandı.",
                "facts": [f"{r['title']}: {r['snippet']}" for r in research["results"][:3]],
                "sources": [r["url"] for r in research["results"][:3]],
            }

        return {
            "agent_name": self.name,
            "status": "completed",
            "output": parsed,
            "tools_used": ["web_search", "fetch_page_summary"],
            "duration_ms": int((time.monotonic() - t0) * 1000),
            "token_usage": usage,
        }
