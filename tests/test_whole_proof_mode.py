"""Whole-proof mode (prover models write the complete file) - parsing and loop."""

import pytest

from leanforge_mcp.core.agent import (
    extract_whole_proof,
    normalize_big_operators,
    rename_removed_lemmas,
    run_subagent,
    whole_proof_prompt,
)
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


def test_normalize_big_operators_rewrites_old_syntax_safely():
    src = (
        "-- keep comment: ∑ x in s, x\n"
        "have h1 := ∑ i in Finset.range n, (2 * i + 1)\n"
        "have h2 := ∏ (k : ℕ) in s, ∑ y in t, k * y\n"
        "have h3 := ∑ x ∈ s, let y := x in y\n"
    )
    out = normalize_big_operators(src)
    assert "-- keep comment: ∑ x in s, x" in out
    assert "∑ i ∈ Finset.range n, (2 * i + 1)" in out
    assert "∏ (k : ℕ) ∈ s, ∑ y ∈ t, k * y" in out
    assert "∑ x ∈ s, let y := x in y" in out


@pytest.mark.asyncio
async def test_big_operators_rewritten_before_compile_in_both_modes():
    orig = "import Mathlib\n\ntheorem sum_odd (n : Nat) : True := by\n  sorry\n"
    # Whole-proof mode
    whole_ans = "```lean4\ntheorem sum_odd (n : Nat) : True := by\n  have _ := ∑ i in Finset.range n, i\n  simp\n```"
    lean_whole = _Lean()
    res_w = await run_subagent(0, orig, _WholeLLM([whole_ans]), lean_whole, max_turns=1)
    assert res_w.proven
    assert "∑ i ∈ Finset.range n, i" in lean_whole.seen[0]

    # Edit mode
    class _EditLLM(_WholeLLM):
        current_mode = "edit"

    edit_ans = "<<<REPLACE\n  sorry\n===\n  have _ := ∏ k in Finset.range n, k\n  simp\nREPLACE>>>"
    lean_edit = _Lean()
    res_e = await run_subagent(0, orig, _EditLLM([edit_ans]), lean_edit, max_turns=1)
    assert res_e.proven
    assert "∏ k ∈ Finset.range n, k" in lean_edit.seen[0]


def test_removed_lemma_names_are_rewritten():
    src = "import Mathlib\n\ntheorem t : p := by\n  rw [div_le_div_iff (by positivity) h, ← le_div_iff hc, div_lt_iff' hc]\n"
    out = rename_removed_lemmas(src)
    assert "div_le_div_iff₀ (by positivity) h" in out
    assert "← le_div_iff₀ hc" in out
    assert "div_lt_iff₀' hc" in out


@pytest.mark.parametrize(
    "line",
    [
        "exact le_div_iff_of_neg hc",  # a longer name that still exists
        "exact le_div_iff₀ hc",  # already current
        "exact EReal.lt_div_iff h",  # another namespace
        "exact h.le_div_iff",
        "exact my_le_div_iff hc",
        "-- use le_div_iff here",
        'trace "le_div_iff"',
    ],
)
def test_other_names_are_left_alone(line):
    src = f"theorem t : p := by\n  {line}\n"
    assert rename_removed_lemmas(src) == src


def test_own_helper_with_an_old_name_is_left_alone():
    src = "private lemma le_div_iff : q := sorry\ntheorem t : p := by\n  exact le_div_iff\n"
    assert rename_removed_lemmas(src) == src


def test_old_name_is_left_alone_when_its_namespace_is_open():
    src = "open EReal in\ntheorem t : p := by\n  exact le_div_iff h\n"
    assert rename_removed_lemmas(src) == src


@pytest.mark.asyncio
async def test_removed_lemma_names_never_reach_the_compiler():
    orig = "import Mathlib\n\ntheorem t (n : Nat) : True := by\n  sorry\n"
    answer = "```lean4\ntheorem t (n : Nat) : True := by\n  rw [le_div_iff h]\n```"
    lean = _Lean()
    await run_subagent(0, orig, _WholeLLM([answer]), lean, max_turns=1)
    assert "le_div_iff₀ h" in lean.seen[0]
