"""Zero-token deterministic local phrase scorer & intent router."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from engine.knowledge_loader import KnowledgeBase

DOMAIN_PHRASES: dict[str, list[tuple[str, int]]] = {
    "ui_ux": [
        ("ui", 18), ("ux", 18), ("arayüz", 20), ("arayuz", 20), ("pop-up", 18), ("popup", 18),
        ("ekran", 12), ("tasarım", 14), ("tasarim", 14), ("sekme", 14), ("buton", 12),
        ("kısayol", 14), ("kisayol", 14), ("kivy", 16), ("html", 12), ("css", 12),
        ("kullanıcı deneyimi", 20), ("kullanici deneyimi", 20),
    ],
    "database": [
        ("veritabanı", 20), ("veritabani", 20), ("database", 20), ("sqlite", 20), ("sql", 16),
        ("tablo", 14), ("şema", 16), ("sema", 16), ("sqlalchemy", 18), ("fts5", 18),
        ("wal", 16), ("paralel okuma", 18), ("paralel yazma", 18), ("memory", 10),
    ],
    "backend_api": [
        ("api", 16), ("backend", 18), ("fastapi", 18), ("websocket", 18), ("endpoint", 16),
        ("servis", 14), ("daemon", 16), ("arka plan", 12), ("stt", 14), ("ses", 10),
    ],
    "agent_prompt": [
        ("agent", 18), ("ajan", 18), ("subagent", 20), ("alt ajan", 20), ("alt-ajan", 20),
        ("prompt", 18), ("workflow", 18), ("rule", 14), ("skill", 14), ("tool", 14),
        ("vizyon", 18), ("chatgpt", 16), ("antigravity", 18), ("opencode", 16),
        ("puan", 14), ("çıkarım", 14), ("cikarim", 14), ("dikte", 14),
    ],
    "web_research": [
        ("web", 18), ("internet", 20), ("araştır", 20), ("arastir", 20), ("örnek web", 24),
        ("ornek web", 24), ("site", 14), ("dokümantasyon", 16), ("güncel", 14),
        ("guncel", 14), ("link", 12), ("url", 14), ("http", 14),
    ],
    "bug_debug": [
        ("hata", 18), ("bug", 20), ("çalışmıyor", 20), ("calismiyor", 20), ("bozuk", 18),
        ("çöküyor", 20), ("cokuyor", 20), ("düzelt", 14), ("duzelt", 14), ("traceback", 20),
    ],
    "clean_summary": [
        ("özet", 18), ("ozet", 18), ("kısa öz", 20), ("kisa oz", 20), ("temizle", 16),
        ("düzenle", 12), ("duzenle", 12), ("toparla", 16),
    ],
}

WEB_TRIGGERS = (
    "web", "internet", "araştır", "arastir", "örnek web", "ornek web", "siteye bak",
    "güncel", "guncel", "dokümantasyon", "http://", "https://", "bulup getir",
)
MCP_TRIGGERS = ("mcp", "memory bank", "memory-bank", "proje durumu", "bileşen", "bilesen", "kobi_altyap")
LOCAL_FILE_TRIGGERS = ("dosya", "kod tabanı", "kod tabani", "klasör", "klasor", "repo", "proje", "oku")


def _normalize_tr(text: str) -> str:
    table = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosucgiosu")
    return re.sub(r"\s+", " ", text.lower().translate(table)).strip()


@dataclass
class RoutingDecision:
    domain_scores: dict[str, int]
    primary_domain: str
    secondary_domains: list[str]
    selected_workflows: list[str]
    selected_rules: list[str]
    selected_skills: list[str]
    needs_web_search: bool
    web_query_hint: str
    needs_local_files: bool
    needs_mcp: bool
    detected_project_path: str | None
    recommended_mode: str
    matched_phrases: dict[str, list[str]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain_scores": self.domain_scores,
            "primary_domain": self.primary_domain,
            "secondary_domains": self.secondary_domains,
            "selected_workflows": self.selected_workflows,
            "selected_rules": self.selected_rules,
            "selected_skills": self.selected_skills,
            "needs_web_search": self.needs_web_search,
            "web_query_hint": self.web_query_hint,
            "needs_local_files": self.needs_local_files,
            "needs_mcp": self.needs_mcp,
            "detected_project_path": self.detected_project_path,
            "recommended_mode": self.recommended_mode,
            "matched_phrases": self.matched_phrases,
        }


class LocalScorer:
    """Scores raw dictation text locally without spending LLM tokens."""

    def __init__(self, kb: KnowledgeBase) -> None:
        self.kb = kb

    def route(self, text: str, project_path: str | None = None, forced_mode: str | None = None) -> RoutingDecision:
        norm = _normalize_tr(text)
        raw_lower = text.lower()

        domain_scores: dict[str, int] = {}
        matched_phrases: dict[str, list[str]] = {}

        for domain, pairs in DOMAIN_PHRASES.items():
            score = 0
            hits: list[str] = []
            for phrase, weight in pairs:
                p_norm = _normalize_tr(phrase)
                if p_norm in norm or phrase in raw_lower:
                    score += weight
                    hits.append(phrase)
            domain_scores[domain] = min(100, score)
            if hits:
                matched_phrases[domain] = hits

        sorted_domains = sorted(domain_scores.items(), key=lambda kv: kv[1], reverse=True)
        primary_domain = sorted_domains[0][0] if sorted_domains and sorted_domains[0][1] > 0 else "agent_prompt"
        secondary_domains = [d for d, s in sorted_domains[1:3] if s >= 20]

        # Select matching rules, workflows, and skills
        active_domains = {primary_domain, *secondary_domains, "general"}
        selected_rules = [r.id for r in self.kb.rules if r.domain in active_domains][:4]
        if "rule_global" not in selected_rules:
            selected_rules.insert(0, "rule_global")

        selected_workflows = [w.id for w in self.kb.workflows if w.domain in {primary_domain, *secondary_domains}][:2]
        if not selected_workflows:
            selected_workflows = ["wf_coding_agent_brief"]

        selected_skills = ["skill_prompt_compiler", "skill_vision_alignment", "skill_detail_auditor"]

        needs_web_search = any(_normalize_tr(t) in norm for t in WEB_TRIGGERS) or domain_scores.get("web_research", 0) >= 24
        if needs_web_search and "skill_web_fact_integration" not in selected_skills:
            selected_skills.append("skill_web_fact_integration")

        needs_mcp = any(_normalize_tr(t) in norm for t in MCP_TRIGGERS) or bool(project_path)
        needs_local_files = any(_normalize_tr(t) in norm for t in LOCAL_FILE_TRIGGERS) or bool(project_path)

        detected_path = project_path
        path_match = re.search(r"(/home/[^\s,;\"']+)", text)
        if path_match and not detected_path:
            detected_path = path_match.group(1)

        # Build concise web query hint from key nouns/tokens
        words = [w for w in re.findall(r"[0-9A-Za-zçğıöşüÇĞİÖŞÜ_-]{3,}", text) if len(w) >= 3]
        web_query_hint = " ".join(words[:10]) if needs_web_search else ""

        if forced_mode in ("fast", "deep"):
            recommended_mode = forced_mode
        else:
            word_count = len(text.split())
            recommended_mode = "deep" if (word_count >= 18 or needs_web_search or needs_mcp or len(secondary_domains) >= 1) else "fast"

        return RoutingDecision(
            domain_scores=domain_scores,
            primary_domain=primary_domain,
            secondary_domains=secondary_domains,
            selected_workflows=selected_workflows,
            selected_rules=selected_rules,
            selected_skills=selected_skills,
            needs_web_search=needs_web_search,
            web_query_hint=web_query_hint,
            needs_local_files=needs_local_files,
            needs_mcp=needs_mcp,
            detected_project_path=detected_path,
            recommended_mode=recommended_mode,
            matched_phrases=matched_phrases,
        )
