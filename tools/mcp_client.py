"""Read-only MCP JSON-RPC 2.0 over stdio client."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any


class MCPReadOnlyClient:
    """Connects to configured MCP stdio servers strictly for allowlisted read-only tools."""

    def __init__(self, mcp_config_path: str, allowlist: list[str]) -> None:
        self.mcp_config_path = Path(mcp_config_path)
        self.allowlist = set(allowlist)

    def _load_server_spec(self, server_name: str = "memory-bank") -> dict[str, Any] | None:
        if not self.mcp_config_path.exists():
            return None
        try:
            data = json.loads(self.mcp_config_path.read_text(encoding="utf-8"))
            servers = data.get("mcpServers") or {}
            return servers.get(server_name)
        except Exception:
            return None

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        server_name: str = "memory-bank",
        timeout_sec: float = 10.0,
    ) -> dict[str, Any]:
        """Invoke an allowlisted read-only MCP tool over stdio."""
        if tool_name not in self.allowlist:
            return {
                "ok": False,
                "error": f"Araç '{tool_name}' salt-okunur izin listesinde değil.",
                "data": None,
            }

        spec = self._load_server_spec(server_name)
        if not spec or not spec.get("command"):
            return {"ok": False, "error": f"MCP sunucusu '{server_name}' yapılandırmada yok.", "data": None}

        env = os.environ.copy()
        for k, v in (spec.get("env") or {}).items():
            env[str(k)] = str(v)

        proc = await asyncio.create_subprocess_exec(
            spec["command"],
            *(spec.get("args") or []),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )

        async def _send(msg: dict[str, Any]) -> None:
            assert proc.stdin is not None
            payload = (json.dumps(msg) + "\n").encode("utf-8")
            proc.stdin.write(payload)
            await proc.stdin.drain()

        async def _read_response(expected_id: int) -> dict[str, Any]:
            assert proc.stdout is not None
            while True:
                line = await proc.stdout.readline()
                if not line:
                    raise EOFError("MCP sunucusu bağlantıyı kapattı.")
                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    obj = json.loads(text)
                except json.JSONDecodeError:
                    continue
                if obj.get("id") == expected_id:
                    return obj

        try:
            await _send(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "dictate_agent", "version": "1.0.0"},
                    },
                }
            )
            await asyncio.wait_for(_read_response(1), timeout=timeout_sec)
            await _send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            await _send(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": tool_name, "arguments": arguments or {}},
                }
            )
            resp = await asyncio.wait_for(_read_response(2), timeout=timeout_sec)
            if "error" in resp:
                return {"ok": False, "error": str(resp["error"]), "data": None}
            result = resp.get("result") or {}
            content_blocks = result.get("content") or []
            texts = [b.get("text", "") for b in content_blocks if isinstance(b, dict) and b.get("type") == "text"]
            joined = "\n".join(texts).strip()
            try:
                parsed = json.loads(joined) if joined else result
            except json.JSONDecodeError:
                parsed = joined or result
            return {"ok": True, "tool": tool_name, "data": parsed}
        except Exception as exc:
            return {"ok": False, "tool": tool_name, "error": str(exc), "data": None}
        finally:
            try:
                if proc.returncode is None:
                    proc.terminate()
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
