"""Strictly read-only local filesystem tools sandboxed to allowed_read_roots."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

BLOCKED_FILENAMES = {".env", ".env.local", ".env.production", "id_rsa", "id_ed25519"}
BLOCKED_EXTENSIONS = {".sqlite", ".db", ".pem", ".key", ".p12", ".pyc", ".so", ".png", ".jpg", ".wav", ".mp3", ".onnx"}
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build"}


class LocalFileTools:
    """Read-only file inspection tools with strict path sandboxing."""

    def __init__(self, allowed_roots: list[str]) -> None:
        self.allowed_roots = [Path(r).resolve() for r in allowed_roots]

    def _is_allowed(self, target: Path) -> bool:
        try:
            resolved = target.resolve()
        except Exception:
            return False
        for root in self.allowed_roots:
            if resolved == root or root in resolved.parents:
                return True
        return False

    def _is_sensitive(self, target: Path) -> bool:
        name = target.name.lower()
        if name in BLOCKED_FILENAMES or name.startswith(".env"):
            return True
        if target.suffix.lower() in BLOCKED_EXTENSIONS:
            return True
        return False

    def list_dir(self, path: str, max_entries: int = 50) -> dict[str, Any]:
        target = Path(path)
        if not self._is_allowed(target) or not target.exists() or not target.is_dir():
            return {"ok": False, "error": "Erişim izni yok veya klasör bulunamadı.", "entries": []}
        entries: list[dict[str, str]] = []
        for entry in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if entry.name in SKIP_DIRS or self._is_sensitive(entry):
                continue
            entries.append({"name": entry.name, "type": "dir" if entry.is_dir() else "file"})
            if len(entries) >= max_entries:
                break
        return {"ok": True, "path": str(target.resolve()), "entries": entries}

    def read_file(self, path: str, max_chars: int = 3500) -> dict[str, Any]:
        target = Path(path)
        if not self._is_allowed(target) or not target.exists() or not target.is_file():
            return {"ok": False, "error": "Erişim izni yok veya dosya bulunamadı.", "content": ""}
        if self._is_sensitive(target):
            return {"ok": False, "error": "Güvenlik nedeniyle bu dosya türü okunamaz.", "content": ""}
        try:
            text = target.read_text(encoding="utf-8", errors="replace")
            truncated = len(text) > max_chars
            return {
                "ok": True,
                "path": str(target.resolve()),
                "truncated": truncated,
                "content": text[:max_chars],
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc), "content": ""}

    def search_code(self, root_dir: str, query: str, max_hits: int = 20) -> dict[str, Any]:
        target = Path(root_dir)
        if not self._is_allowed(target) or not target.exists() or not target.is_dir():
            return {"ok": False, "error": "Erişim izni yok veya klasör bulunamadı.", "hits": []}
        pattern = re.compile(re.escape(query), re.IGNORECASE)
        hits: list[dict[str, Any]] = []
        for dirpath, dirnames, filenames in os.walk(target):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fname in filenames:
                fpath = Path(dirpath) / fname
                if self._is_sensitive(fpath) or not self._is_allowed(fpath):
                    continue
                try:
                    if fpath.stat().st_size > 300_000:
                        continue
                    for idx, line in enumerate(fpath.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                        if pattern.search(line):
                            hits.append({"file": str(fpath), "line": idx, "snippet": line.strip()[:180]})
                            if len(hits) >= max_hits:
                                return {"ok": True, "hits": hits}
                except Exception:
                    continue
        return {"ok": True, "hits": hits}
