"""Loads Markdown knowledge files (system prompt, rules, workflows, skills) with YAML frontmatter."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class KnowledgeDoc:
    id: str
    kind: str  # rule, workflow, skill, system
    domain: str
    priority: int
    keywords: list[str]
    tools: list[str]
    body: str
    path: str
    meta: dict[str, Any] = field(default_factory=dict)


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            meta = yaml.safe_load(parts[1]) or {}
            return meta, parts[2].strip()
    return {}, text.strip()


class KnowledgeBase:
    """In-memory cache of knowledge Markdown files."""

    def __init__(self, knowledge_dir: str | Path) -> None:
        self.knowledge_dir = Path(knowledge_dir)
        self.system_prompt: str = ""
        self.rules: list[KnowledgeDoc] = []
        self.workflows: list[KnowledgeDoc] = []
        self.skills: list[KnowledgeDoc] = []
        self.reload()

    def reload(self) -> None:
        sys_file = self.knowledge_dir / "system_prompt.md"
        if sys_file.exists():
            _, self.system_prompt = _parse_frontmatter(sys_file.read_text(encoding="utf-8"))

        self.rules = self._load_dir(self.knowledge_dir / "rules", "rule")
        self.workflows = self._load_dir(self.knowledge_dir / "workflows", "workflow")
        self.skills = self._load_dir(self.knowledge_dir / "skills", "skill")

    def _load_dir(self, folder: Path, kind: str) -> list[KnowledgeDoc]:
        docs: list[KnowledgeDoc] = []
        if not folder.exists():
            return docs
        for p in sorted(folder.glob("*.md")):
            meta, body = _parse_frontmatter(p.read_text(encoding="utf-8"))
            docs.append(
                KnowledgeDoc(
                    id=str(meta.get("id", p.stem)),
                    kind=kind,
                    domain=str(meta.get("domain", "general")),
                    priority=int(meta.get("priority", 50)),
                    keywords=[str(k).lower() for k in (meta.get("keywords") or [])],
                    tools=[str(t) for t in (meta.get("tools") or [])],
                    body=body,
                    path=str(p),
                    meta=meta,
                )
            )
        return sorted(docs, key=lambda d: d.priority, reverse=True)

    def get_by_ids(self, ids: list[str]) -> list[KnowledgeDoc]:
        wanted = set(ids)
        return [d for d in (*self.rules, *self.workflows, *self.skills) if d.id in wanted]

    def summary(self) -> dict[str, list[dict[str, Any]]]:
        def _ser(items: list[KnowledgeDoc]) -> list[dict[str, Any]]:
            return [
                {
                    "id": d.id,
                    "domain": d.domain,
                    "priority": d.priority,
                    "keywords": d.keywords,
                    "tools": d.tools,
                    "body": d.body,
                }
                for d in items
            ]

        return {
            "system_prompt": [{"id": "master_system_prompt", "body": self.system_prompt}],
            "rules": _ser(self.rules),
            "workflows": _ser(self.workflows),
            "skills": _ser(self.skills),
        }
