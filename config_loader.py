"""Configuration loader combining config.yaml and .env secrets."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent


class LLMConfig(BaseModel):
    fast_model: str = "gemini-3.1-flash-lite"
    synthesis_model: str = "gemini-3-flash"
    evaluator_model: str = "gemini-3-flash"
    temperature: float = 0.2
    subagent_max_tokens: int = 550
    synthesis_max_tokens: int = 1100
    evaluator_max_tokens: int = 650
    max_refinement_rounds: int = 2
    target_score: float = 12.0
    base_url: str = "http://127.0.0.1:8317/v1"
    api_key: str = ""


class STTConfig(BaseModel):
    model_size: str = "base"
    compute_type: str = "int8"
    language: str = "tr"
    cpu_threads: int = 4
    idle_unload_seconds: int = 300
    sample_rate: int = 16000
    vad_silence_ms: int = 750
    max_chunk_seconds: float = 6.0


class ServerConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8795
    ipc_socket: str = "/tmp/dictate_agent.sock"


class SecurityConfig(BaseModel):
    allowed_read_roots: list[str] = Field(default_factory=lambda: ["/home/me/kod"])
    mcp_config_path: str = "/home/me/.gemini/config/mcp_config.json"
    mcp_readonly_allowlist: list[str] = Field(
        default_factory=lambda: [
            "project_status",
            "code_search",
            "architecture_map",
            "memory_query",
            "file_brief",
            "impact_analysis",
        ]
    )


class ClipboardConfig(BaseModel):
    auto_copy: bool = True


class AppConfig(BaseModel):
    llm: LLMConfig = Field(default_factory=LLMConfig)
    stt: STTConfig = Field(default_factory=STTConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    clipboard: ClipboardConfig = Field(default_factory=ClipboardConfig)
    db_path: Path = BASE_DIR / "data" / "dictate_memory.sqlite"
    knowledge_dir: Path = BASE_DIR / "knowledge"


def load_config(config_path: Path | None = None, env_path: Path | None = None) -> AppConfig:
    """Load YAML configuration and overlay environment secrets."""
    load_dotenv(env_path or (BASE_DIR / ".env"), override=False)
    cfg_file = config_path or (BASE_DIR / "config.yaml")
    raw: dict[str, Any] = {}
    if cfg_file.exists():
        raw = yaml.safe_load(cfg_file.read_text(encoding="utf-8")) or {}

    llm_data = dict(raw.get("llm") or {})
    llm_data["base_url"] = os.getenv("LLM_BASE_URL", llm_data.get("base_url", "http://127.0.0.1:8317/v1"))
    llm_data["api_key"] = os.getenv("LLM_API_KEY", llm_data.get("api_key", ""))
    raw["llm"] = llm_data

    return AppConfig(**raw)
