"""Config loader -- reads config.toml into typed dataclasses."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

TransportName = Literal["stdio", "http", "sse", "streamable-http"]

# Repo checkout root (src/leanforge_mcp/core/config.py -> parents[3]).
_REPO_ROOT = Path(__file__).resolve().parents[3]


@dataclass
class LeanConfig:
    # We invoke `lake env lean <file>`, not `lean` directly, so Mathlib resolves.
    # Default is where elan-init installs it for the current user.
    lake_path: str = str(Path.home() / ".elan" / "bin" / "lake.exe")
    # Lake project dir with Mathlib dependency + cached oleans (one-time setup).
    workspace_dir: str = str(_REPO_ROOT / "workspace" / "leanforge_workspace")
    compile_timeout: int = 120
    # Cap concurrent Lean processes -- each loads Mathlib, uses GBs of RAM.
    max_concurrent_compiles: int = 4
    retain_workspace: bool = False
    # External kernel re-verification (verify_proof tool). Per-stage timeout in
    # seconds: build, export, and each checker get this budget separately, since
    # a Mathlib proof's export covers the whole dependency closure (minutes).
    verify_timeout: int = 600
    # Checker binaries to run, resolved from the toolchain's bin/ dir.
    external_checkers: list[str] = field(default_factory=lambda: ["con-leche", "con-ron"])
    # Lake lib the temp verify module is built under (<verify_lib>.LfVerify<hex>).
    verify_lib: str = "LeanforgeWorkspace"


@dataclass
class DatabaseConfig:
    path: str = str(_REPO_ROOT / "data" / "jobs.db")


@dataclass
class LLMTierConfig:
    provider: str = "ollama"
    model: str = "qwen3.8:27b"
    base_url: str = "http://localhost:11434/v1"
    api_key_env: str = ""
    # Optional file holding the key (first line, whitespace trimmed), e.g.
    # "~/.secrets/deepseek". Used when the environment variable is unset, so
    # a key can be shared with other tools without copying it into the env.
    api_key_file: str = ""
    max_tokens: int = 4096
    temperature: float = 0.7
    # USD per 1M tokens, for the job cost meter. 0 for local models.
    price_in: float = 0.0
    price_out: float = 0.0
    # Seconds before one LLM call is abandoned, and how often it is retried.
    timeout: int = 300
    retries: int = 2
    # "edit": one search-replace block per call (general chat models).
    # "whole": plan, then the complete file (dedicated prover models such as
    # Goedel-Prover-V2). See agent.py, whole-proof mode.
    mode: str = "edit"


@dataclass
class LLMConfig:
    tier1: LLMTierConfig = field(default_factory=LLMTierConfig)
    tier2: LLMTierConfig = field(
        default_factory=lambda: LLMTierConfig(
            provider="openai_compat",
            model="deepseek-flash",
            base_url="https://api.deepseek.com",
            api_key_env="DEEPSEEK_API_KEY",
            max_tokens=8192,
            price_in=0.15,
            price_out=0.60,
        )
    )
    tier3: LLMTierConfig = field(
        default_factory=lambda: LLMTierConfig(
            provider="anthropic",
            model="claude-fable-5-2",
            api_key_env="ANTHROPIC_API_KEY",
            max_tokens=8192,
            temperature=1.0,
            price_in=10.0,
            price_out=50.0,
        )
    )


@dataclass
class AgentConfig:
    parallel_agents: int = 4
    max_turns: int = 100
    escalate_to_tier2_after: int = 20
    escalate_to_tier3_after: int = 60
    # Highest tier automatic escalation may reach. Tier 3 only when a job
    # explicitly starts there or this is raised to 3.
    max_tier: int = 2
    # Hard cost cap per job in USD (0 = no cap). Enforced before every LLM call.
    max_cost_usd: float = 1.0
    # Zero-token automation pass before any LLM call.
    hammer: bool = True
    # Acceptance audit (core/audit.py): lexical guard plus Lean-side check of
    # statements, definitions and axioms on every candidate. Turning this off
    # brings back the 2026-11-02 exploits; a job run without it records
    # "audit": "disabled" in its stats and must not be reported as verified.
    audit: bool = True


@dataclass
class ServerConfig:
    transport: TransportName = "stdio"
    host: str = "127.0.0.1"
    port: int = 8765


@dataclass
class LoggingConfig:
    level: str = "INFO"
    log_file: str = str(_REPO_ROOT / "logs" / "leanforge.log")


@dataclass
class Config:
    lean: LeanConfig = field(default_factory=LeanConfig)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    agent: AgentConfig = field(default_factory=AgentConfig)
    server: ServerConfig = field(default_factory=ServerConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)


def _from_dict(cls: type, data: dict):
    """Recursively populate a dataclass from a dict."""
    import dataclasses

    if not dataclasses.is_dataclass(cls):
        return data
    kwargs = {}
    for f in dataclasses.fields(cls):
        if f.name in data:
            val = data[f.name]
            if isinstance(f.type, type) and dataclasses.is_dataclass(f.type):
                kwargs[f.name] = _from_dict(f.type, val)
            else:
                kwargs[f.name] = val
    return cls(**kwargs)


def load_config(path: Path) -> Config:
    with path.open("rb") as f:
        raw = tomllib.load(f)

    config = Config()

    if "lean" in raw:
        config.lean = LeanConfig(**{k: v for k, v in raw["lean"].items() if k in LeanConfig.__dataclass_fields__})
    if "database" in raw:
        config.database = DatabaseConfig(**raw["database"])
    if "agent" in raw:
        config.agent = AgentConfig(**{k: v for k, v in raw["agent"].items() if k in AgentConfig.__dataclass_fields__})
    if "server" in raw:
        config.server = ServerConfig(**raw["server"])
    if "logging" in raw:
        config.logging = LoggingConfig(**raw["logging"])
    if "llm" in raw:
        llm_raw = raw["llm"]
        for name in ("tier1", "tier2", "tier3"):
            if name in llm_raw:
                known = {k: v for k, v in llm_raw[name].items() if k in LLMTierConfig.__dataclass_fields__}
                setattr(config.llm, name, LLMTierConfig(**known))

    return config
