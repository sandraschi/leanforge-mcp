"""Whole-proof mode (prover models write the complete file) - parsing and loop."""

import pytest

from leanforge_mcp.core.agent import extract_whole_proof, run_subagent, whole_proof_prompt
from leanforge_mcp.core.config import LLMConfig, LLMTierConfig
from leanforge_mcp.core.llm_client import LLMClient

ORIGINAL = "import Mathlib\n\ntheorem foo (n : Nat) : n + 0 = n := by\n  sorry\n"


def test_extract_takes_last_block_and_restores_imports():
    answer = (
        "Plan: first try\n```lean4\ntheorem foo (n : Nat) : n + 0 = n := by\n  sorry\n```\n"
        "Final:\n```lean4\nimport Mathlib\nimport Aesop\nset_option maxHeartbeats 400000\n\n"
        "theorem foo (n : Nat) : n + 0 = n := by\n  simp\n```\n"
    )
    out = extract_whole_proof(answer, ORIGINAL)
    assert out is not None
    assert out.startswith("import Mathlib\n\n")
    assert "import Aesop" not in out  # foreign import dropped, original kept
    assert "  simp" in out and "sorry" not in out


def test_extract_ignores_think_and_blocks_without_declarations():
    answer = "<think>```lean4\ntheorem foo : False := by trivial\n```</think>\n```lean\n#check Nat\n```\nno proof"
    assert extract_whole_proof(answer, ORIGINAL) is None


def test_prompt_includes_retry_context_only_with_error():
    first = whole_proof_prompt(ORIGINAL, None, "")
    assert "previous attempt" not in first.lower()
    retry = whole_proof_prompt(ORIGINAL, "theorem foo ... := by omega", "unsolved goals")
    assert "unsolved goals" in retry and "by omega" in retry


def test_llm_client_reports_mode():
    cfg = LLMConfig(tier1=LLMTierConfig(provider="ollama", model="goedel8", mode="whole"))
    assert LLMClient(config=cfg, start_tier=1).current_mode == "whole"
    assert LLMClient(config=LLMConfig(), start_tier=1).current_mode == "edit"


class _Res:
    def __init__(self, proven, msg=""):
        self.proven = proven
        self.success = proven
        self.error_message = msg
        self.errors = [] if proven else [msg]
        self.facts = None


class _Lean:
    setup_in_progress = False
    setup_error = None

    def __init__(self):
        self.seen = []

    async def compile(self, source, **kw):
        self.seen.append(source)
        return _Res("simp" in source, "unsolved goals")


class _WholeLLM:
    current_model = "goedel-test"
    current_mode = "whole"

    def __init__(self, answers):
        self.answers = list(answers)
        self.prompts = []

    async def complete(self, system, user):
        self.prompts.append(user)
        return self.answers.pop(0)

    async def maybe_escalate(self, turn):
        pass


@pytest.mark.asyncio
async def test_whole_mode_loop_feeds_back_error_and_proves():
    bad = "```lean4\ntheorem foo (n : Nat) : n + 0 = n := by\n  omega_wrong\n```"
    good = "```lean4\ntheorem foo (n : Nat) : n + 0 = n := by\n  simp\n```"
    llm = _WholeLLM([bad, good])
    lean = _Lean()
    res = await run_subagent(0, ORIGINAL, llm, lean, max_turns=4)
    assert res.proven
    assert len(lean.seen) == 2
    assert "omega_wrong" in llm.prompts[1] and "unsolved goals" in llm.prompts[1]


@pytest.mark.asyncio
async def test_whole_mode_still_rejects_changed_statement():
    weakened = "```lean4\ntheorem foo (n : Nat) : n = n := by\n  simp\n```"
    llm = _WholeLLM([weakened, weakened])
    lean = _Lean()
    res = await run_subagent(0, ORIGINAL, llm, lean, max_turns=2)
    assert not res.proven
    assert lean.seen == []  # tamper guard stopped it before the compiler
