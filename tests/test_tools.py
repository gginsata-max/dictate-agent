"""Tests for read-only local file sandboxing and MCP allowlist enforcement."""

from __future__ import annotations

import asyncio
from pathlib import Path

from tools.local_files import LocalFileTools
from tools.mcp_client import MCPReadOnlyClient


def test_local_file_sandbox_and_secrets(tmp_path: Path) -> None:
    allowed = tmp_path / "kod"
    allowed.mkdir()
    ok_file = allowed / "hello.py"
    ok_file.write_text("print('hi')\n", encoding="utf-8")
    env_file = allowed / ".env"
    env_file.write_text("SECRET=123\n", encoding="utf-8")

    outside = tmp_path / "outside.txt"
    outside.write_text("nope", encoding="utf-8")

    tools = LocalFileTools([str(allowed)])
    assert tools.read_file(str(ok_file))["ok"] is True
    assert tools.read_file(str(env_file))["ok"] is False
    assert tools.read_file(str(outside))["ok"] is False
    assert tools.list_dir(str(allowed))["ok"] is True


def test_mcp_allowlist_blocks_write_tools(tmp_path: Path) -> None:
    client = MCPReadOnlyClient(str(tmp_path / "missing.json"), ["project_status"])
    res = asyncio.run(client.call_tool("delete_everything", {}))
    assert res["ok"] is False
    assert "izin listesinde değil" in res["error"]
