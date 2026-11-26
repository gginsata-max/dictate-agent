"""Web search and page content extraction tools."""

from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx
from bs4 import BeautifulSoup
from ddgs import DDGS


def _sync_ddgs_search(query: str, max_results: int = 5) -> list[dict[str, str]]:
    results: list[dict[str, str]] = []
    with DDGS() as ddgs:
        for item in ddgs.text(query, max_results=max_results):
            results.append(
                {
                    "title": str(item.get("title", "")).strip(),
                    "url": str(item.get("href", "") or item.get("link", "")).strip(),
                    "snippet": str(item.get("body", "") or item.get("snippet", "")).strip()[:320],
                }
            )
    return results


async def web_search(query: str, max_results: int = 5) -> dict[str, Any]:
    """Search the web using DDGS with bounded results."""
    if not query.strip():
        return {"ok": False, "error": "Boş arama sorgusu.", "results": []}
    try:
        results = await asyncio.to_thread(_sync_ddgs_search, query, max_results)
        return {"ok": True, "query": query, "results": results}
    except Exception as exc:
        return {"ok": False, "query": query, "error": str(exc), "results": []}


async def fetch_page_summary(url: str, max_chars: int = 2400) -> dict[str, Any]:
    """Fetch a web page and extract clean readable text."""
    if not url.startswith(("http://", "https://")):
        return {"ok": False, "url": url, "error": "Geçersiz URL.", "text": ""}
    headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) DictateAgent/1.0"}
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            ctype = resp.headers.get("content-type", "")
            if "html" not in ctype and "text" not in ctype:
                return {"ok": False, "url": url, "error": f"Desteklenmeyen içerik: {ctype}", "text": ""}
            soup = BeautifulSoup(resp.text, "html.parser")
            for tag in soup(["script", "style", "nav", "footer", "header", "noscript", "svg"]):
                tag.decompose()
            title = soup.title.string.strip() if soup.title and soup.title.string else ""
            raw_text = soup.get_text(separator=" ", strip=True)
            cleaned = re.sub(r"\s+", " ", raw_text).strip()
            return {
                "ok": True,
                "url": url,
                "title": title[:160],
                "text": cleaned[:max_chars],
            }
    except Exception as exc:
        return {"ok": False, "url": url, "error": str(exc), "text": ""}
