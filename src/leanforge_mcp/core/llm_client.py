"""
Multi-tier LLM client.
Supports Ollama (local), OpenAI-compatible (DeepSeek), Anthropic.
Handles per-subagent tier escalation, timeouts, retries, and token/cost
accounting against a job-wide budget.
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

import anthropic
from anthropic.types import TextBlock
from openai import AsyncOpenAI

from leanforge_mcp.core.config import LLMConfig, LLMTierConfig

logger = logging.getLogger(__name__)

# HTTP statuses where retrying cannot help (bad request, auth, unknown model).
_NO_RETRY_STATUS = {400, 401, 403, 404, 422}


def resolve_api_key(cfg: LLMTierConfig) -> str:
    """The tier's API key: the environment variable if set, else the first
    line of `api_key_file` (with `~` expanded). Empty string if neither.
    The key itself is never logged."""
    if cfg.api_key_env:
        value = os.environ.get(cfg.api_key_env, "").strip()
        if value:
            return value
    key_file = getattr(cfg, "api_key_file", "")
    if key_file:
        try:
            text = Path(key_file).expanduser().read_text(encoding="utf-8")
        except OSError:
            return ""
        lines = text.strip().splitlines()
        return lines[0].strip() if lines else ""
    return ""


def _key_sources(cfg: LLMTierConfig) -> str:
    parts = []
    if cfg.api_key_env:
        parts.append(f"environment variable {cfg.api_key_env}")
    if getattr(cfg, "api_key_file", ""):
        parts.append(f"key file {cfg.api_key_file}")
    return " or ".join(parts) or "no api_key_env or api_key_file configured"


class BudgetExceeded(RuntimeError):
    """The job's cost cap is used up. Not retryable, not a turn."""


class NoUsableTier(RuntimeError):
    """No configured tier can run (missing API keys and no local model)."""


@dataclass
class Budget:
    """Token and cost meter shared by every subagent of one job."""

    max_cost_usd: float = 0.0  # 0 = no cap
    prompt_tokens: int = 0
    completion_tokens: int = 0
    calls: int = 0
    cost_usd: float = 0.0
    by_model: dict[str, dict[str, float]] = field(default_factory=dict)

    @property
    def exceeded(self) -> bool:
        return self.max_cost_usd > 0 and self.cost_usd >= self.max_cost_usd

    def add(self, model: str, prompt: int, completion: int, cost: float) -> None:
        self.prompt_tokens += prompt
        self.completion_tokens += completion
        self.calls += 1
        self.cost_usd += cost
        m = self.by_model.setdefault(model, {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0})
        m["calls"] += 1
        m["prompt_tokens"] += prompt
        m["completion_tokens"] += completion
        m["cost_usd"] += cost

    def as_dict(self) -> dict:
        return {
            "llm_calls": self.calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cost_usd": round(self.cost_usd, 6),
            "by_model": self.by_model,
        }


@dataclass
class LLMClient:
    config: LLMConfig
    start_tier: int = 1
    escalate_to_tier2_after: int = 20
    escalate_to_tier3_after: int = 60
    # Highest tier this client may escalate to. Tier 3 is priced two orders of
    # magnitude above tier 2, so reaching it is opt-in, never automatic.
    max_tier: int = 3
    budget: Budget | None = None
    # _current_tier is internal state, not an init argument.
    # field(init=False) keeps it out of __init__ and repr comparisons.
    _current_tier: int = field(init=False)
    _clients: dict = field(init=False, default_factory=dict, repr=False)

    def __post_init__(self):
        self._current_tier = self.start_tier
        if not self.tier_available(self._current_tier):
            usable = [t for t in (1, 2, 3) if self.tier_available(t) and t <= max(self.max_tier, self.start_tier)]
            if usable:
                # Prefer the nearest usable tier at or above the requested one.
                above = [t for t in usable if t >= self.start_tier]
                chosen = above[0] if above else usable[-1]
                logger.warning(
                    "Tier %d is not usable (%s); starting on tier %d instead",
                    self.start_tier,
                    self.tier_problem(self.start_tier),
                    chosen,
                )
                self._current_tier = chosen

    def _cfg(self, tier: int) -> LLMTierConfig:
        if tier == 1:
            return self.config.tier1
        if tier == 2:
            return self.config.tier2
        return self.config.tier3

    def tier_problem(self, tier: int) -> str:
        """Why a tier cannot run, or '' if it can (as far as config tells)."""
        cfg = self._cfg(tier)
        if cfg.provider == "ollama":
            return ""
        if not cfg.api_key_env and not getattr(cfg, "api_key_file", ""):
            return "" if cfg.provider == "openai_compat" else "no api_key_env or api_key_file configured"
        if not resolve_api_key(cfg):
            return f"no API key found ({_key_sources(cfg)})"
        return ""

    def tier_available(self, tier: int) -> bool:
        return self.tier_problem(tier) == ""

    @property
    def usable(self) -> bool:
        return self.tier_available(self._current_tier)

    @property
    def current_tier(self) -> int:
        return self._current_tier

    @property
    def current_mode(self) -> str:
        """Prompt protocol of the current tier: "edit" or "whole"."""
        return getattr(self._tier_config, "mode", "edit") or "edit"

    @property
    def current_model(self) -> str:
        return self._tier_config.model

    @property
    def _tier_config(self) -> LLMTierConfig:
        return self._cfg(self._current_tier)

    async def maybe_escalate(self, turn: int) -> None:
        target = self._current_tier
        if self._current_tier == 1 and turn >= self.escalate_to_tier2_after:
            target = 2
        elif self._current_tier == 2 and turn >= self.escalate_to_tier3_after:
            target = 3
        if target == self._current_tier or target > self.max_tier:
            return
        if not self.tier_available(target):
            logger.debug("Not escalating to tier %d: %s", target, self.tier_problem(target))
            return
        logger.info("Escalating to tier %d at turn %d (model: %s)", target, turn, self._cfg(target).model)
        self._current_tier = target

    async def complete(self, system: str, user: str) -> str:
        cfg = self._tier_config
        if self.budget is not None and self.budget.exceeded:
            raise BudgetExceeded(
                f"Job cost cap of ${self.budget.max_cost_usd:.2f} reached (${self.budget.cost_usd:.4f} spent)."
            )
        problem = self.tier_problem(self._current_tier)
        if problem:
            raise NoUsableTier(f"Tier {self._current_tier} ({cfg.model}) cannot run: {problem}.")

        last_exc: Exception | None = None
        for attempt in range(cfg.retries + 1):
            try:
                if cfg.provider in ("ollama", "openai_compat"):
                    coro = self._complete_openai_compat(cfg, system, user)
                elif cfg.provider == "anthropic":
                    coro = self._complete_anthropic(cfg, system, user)
                else:
                    raise ValueError(f"Unknown LLM provider: {cfg.provider!r}")
                text, p_tok, c_tok = await asyncio.wait_for(coro, timeout=cfg.timeout)
                cost = (p_tok * cfg.price_in + c_tok * cfg.price_out) / 1_000_000
                if self.budget is not None:
                    self.budget.add(cfg.model, p_tok, c_tok, cost)
                return text
            except ValueError:
                raise
            except TimeoutError as exc:
                last_exc = TimeoutError(f"{cfg.model} did not answer within {cfg.timeout}s")
                logger.warning("LLM timeout (%s), attempt %d/%d", cfg.model, attempt + 1, cfg.retries + 1)
                del exc
            except Exception as exc:
                if getattr(exc, "status_code", None) in _NO_RETRY_STATUS:
                    raise
                last_exc = exc
                logger.warning("LLM error (%s), attempt %d/%d: %s", cfg.model, attempt + 1, cfg.retries + 1, exc)
            if attempt < cfg.retries:
                await asyncio.sleep(2.0 * (2**attempt))
        assert last_exc is not None
        raise last_exc

    def _openai_client(self, cfg: LLMTierConfig) -> AsyncOpenAI:
        key = ("openai", cfg.base_url, cfg.api_key_env)
        if key not in self._clients:
            api_key = "ollama"
            if cfg.api_key_env or getattr(cfg, "api_key_file", ""):
                api_key = resolve_api_key(cfg)
                if not api_key:
                    raise ValueError(f"No API key found ({_key_sources(cfg)}).")
            self._clients[key] = AsyncOpenAI(api_key=api_key, base_url=cfg.base_url, max_retries=0)
        return self._clients[key]

    def _anthropic_client(self, cfg: LLMTierConfig) -> anthropic.AsyncAnthropic:
        key = ("anthropic", cfg.api_key_env)
        if key not in self._clients:
            api_key = resolve_api_key(cfg)
            if not api_key:
                raise ValueError(f"Anthropic API key not found ({_key_sources(cfg)}).")
            self._clients[key] = anthropic.AsyncAnthropic(api_key=api_key, max_retries=0)
        return self._clients[key]

    async def _complete_openai_compat(self, cfg: LLMTierConfig, system: str, user: str) -> tuple[str, int, int]:
        client = self._openai_client(cfg)
        response = await client.chat.completions.create(
            model=cfg.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            max_tokens=cfg.max_tokens,
            temperature=cfg.temperature,
        )
        usage = getattr(response, "usage", None)
        p_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
        c_tok = int(getattr(usage, "completion_tokens", 0) or 0)
        if not response.choices:
            return "", p_tok, c_tok
        msg = response.choices[0].message
        content = msg.content or ""
        # Thinking-capable models served by Ollama (and some OpenAI-compatible
        # providers) return the chain of thought in a separate field, and a
        # model that never closes its thinking block leaves `content` empty
        # with the whole answer, code included, in that field (observed with
        # Goedel-Prover-V2 on Ollama, 2026-11-21). Keep both so the caller can
        # find the final code block wherever it landed.
        reasoning = getattr(msg, "reasoning", None) or getattr(msg, "reasoning_content", None)
        if reasoning is None:
            extra = getattr(msg, "model_extra", None) or {}
            reasoning = extra.get("reasoning") or extra.get("reasoning_content")
        if reasoning:
            content = f"<think>{reasoning}</think>\n{content}" if content.strip() else str(reasoning)
        return content, p_tok, c_tok

    async def _complete_anthropic(self, cfg: LLMTierConfig, system: str, user: str) -> tuple[str, int, int]:
        client = self._anthropic_client(cfg)
        message = await client.messages.create(
            model=cfg.model,
            max_tokens=cfg.max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        usage = getattr(message, "usage", None)
        p_tok = int(getattr(usage, "input_tokens", 0) or 0)
        c_tok = int(getattr(usage, "output_tokens", 0) or 0)
        text = "".join(b.text for b in (message.content or []) if isinstance(b, TextBlock))
        return text, p_tok, c_tok
