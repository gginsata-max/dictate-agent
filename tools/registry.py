"""Central read-only tool registry for agents."""

from __future__ import annotations

import asyncio
from typing import Any

from config_loader import AppConfig
from tools.local_files import LocalFileTools
from tools.mcp_client import MCPReadOnlyClient
from tools.web_search import fetch_page_summary, web_search


class ToolRegistry:
    """Dispatches read-only local file, MCP, and web research tools."""

    def __init__(self, cfg: AppConfig) -> None:
        self.files = LocalFileTools(cfg.security.allowed_read_roots)
        self.mcp = MCPReadOnlyClient(cfg.security.mcp_config_path, cfg.security.mcp_readonly_allowlist)

    async def run_web_research(self, query: str, max_results: int = 4, fetch_top: int = 2) -> dict[str, Any]:
        search_res = await web_search(query, max_results=max_results)
        if not search_res.get("ok") or not search_res.get("results"):
            return {"ok": False, "query": query, "results": [], "pages": [], "error": search_res.get("error")}

        top_urls = [r["url"] for r in search_res["results"][:fetch_top] if r.get("url")]
        pages = await asyncio.gather(*(fetch_page_summary(u) for u in top_urls))
        return {
            "ok": True,
            "query": query,
            "results": search_res["results"],
            "pages": [p for p in pages if p.get("ok")],
        }

    async def run_mcp_status(self, project_path: str) -> dict[str, Any]:
        return await self.mcp.call_tool("project_status", {"project_path": project_path})

    async def run_mcp_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return await self.mcp.call_tool(tool_name, arguments)

    async def list_dir(self, path: str) -> dict[str, Any]:
        return await asyncio.to_thread(self.files.list_dir, path)

    async def read_file(self, path: str) -> dict[str, Any]:
        return await asyncio.to_thread(self.files.read_file, path)

    async def search_code(self, root_dir: str, query: str) -> dict[str, Any]:
        return await asyncio.to_thread(self.files.search_code, root_dir, query)
