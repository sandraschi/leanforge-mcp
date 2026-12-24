"""Repairs around a compile: temporary read errors, and rewrites that are already done."""

from pathlib import Path

import pytest

from leanforge_mcp.core.agent import drop_failed_rewrites, run_subagent
from leanforge_mcp.core.lean_client import CompileResult, LeanClient

READ_ERROR = "proof.lean:1:0: error: failed to read file 'C:\\\\ws\\\\Mathlib\\\\Data\\\\Nat.olean.private'"
OK = CompileResult(success=True, has_sorry=False)
ORIGINAL = "import Mathlib\n\ntheorem t (a : Nat) : a = a := by\n  sorry\n"


def _bad(msg: str) -> CompileResult:
    return CompileResult(success=False, has_sorry=False, errors=[msg])


def _client(monkeypatch, results: list[CompileResult]) -> tuple[LeanClient, list[str]]:
    client = LeanClient(lake_path=Path("lake"), workspace_dir=Path("ws"))
    client.read_retry_delays = (0, 0)
    seen: list[str] = []

    async def once(source, **kw):
        seen.append(source)
        return results.pop(0)

    monkeypatch.setattr(client, "_compile_once", once)
    return client, seen


@pytest.mark.asyncio
async def test_temporary_read_error_is_retried(monkeypatch):
    client, seen = _client(monkeypatch, [_bad(READ_ERROR), OK])
    assert (await client.compile("x")).success
    assert len(seen) == 2


@pytest.mark.asyncio
async def test_lasting_read_error_is_named_as_such(monkeypatch):
    client, seen = _client(monkeypatch, [_bad(READ_ERROR)] * 3)
    res = await client.compile("x")
    assert len(seen) == 3
    assert res.unreadable and not res.success
    assert "could not read" in res.error_message and "not a problem with your theorem" in res.error_message


@pytest.mark.asyncio
async def test_ordinary_error_is_not_retried(monkeypatch):
    client, seen = _client(monkeypatch, [_bad("proof.lean:3:2: error: unsolved goals")])
    res = await client.compile("x")
    assert len(seen) == 1 and not res.unreadable


def _rw_error(line: int, col: int) -> str:
    return (
        f"proof.lean:{line}:{col}: error: Tactic `rewrite` failed: Did not find an occurrence of the pattern\n  ?a / ?b"
    )


def test_failed_rewrite_line_is_dropped():
    src = (
        "theorem t : p := by\n  field_simp\n  rw [div_le_div_iff\u2080 (by positivity) (by positivity)]\n  nlinarith\n"
    )
    assert drop_failed_rewrites(src, _rw_error(3, 6)) == "theorem t : p := by\n  field_simp\n  nlinarith\n"


def test_only_the_failed_rule_of_a_longer_rewrite_is_dropped():
    src = "theorem t : p := by\n  rw [foo a, bar (f x, y), baz] at h\n"
    col = src.splitlines()[1].index("bar")
    assert drop_failed_rewrites(src, _rw_error(2, col)) == "theorem t : p := by\n  rw [foo a, baz] at h\n"


@pytest.mark.parametrize(
    "line, msg",
    [
        ("  simp [foo]", _rw_error(2, 2)),  # not a rewrite line
        ("  · rw [foo]", _rw_error(2, 8)),  # the only step of its case
        ("  rw [foo", _rw_error(2, 6)),  # goes on in the next line
        ("  rw [foo]", "proof.lean:2:6: error: unsolved goals"),
        ("  rw [foo]", _rw_error(99, 6)),
    ],
)
def test_nothing_is_dropped_otherwise(line, msg):
    assert drop_failed_rewrites(f"theorem t : p := by\n{line}\n", msg) is None


class _LLM:
    current_model = "m"
    current_mode = "whole"

    def __init__(self, answer):
        self.answer, self.prompts = answer, []

    async def complete(self, system, user):
        self.prompts.append(user)
        return self.answer

    async def maybe_escalate(self, turn):
        pass


class _Lean:
    setup_in_progress = False
    setup_error = None

    def __init__(self, fn):
        self.fn, self.seen = fn, []

    async def compile(self, source, **kw):
        self.seen.append(source)
        return self.fn(source)


ANSWER = "```lean4\ntheorem t (a : Nat) : a = a := by\n  field_simp\n  rw [foo]\n  rfl\n```"


@pytest.mark.asyncio
async def test_proof_that_only_has_a_finished_rewrite_too_many_is_accepted():
    lean = _Lean(lambda s: _bad(_rw_error(5, 6)) if "rw [foo]" in s else OK)
    res = await run_subagent(0, ORIGINAL, _LLM(ANSWER), lean, max_turns=1)
    assert res.proven
    assert "rw [foo]" not in res.final_source and "rfl" in res.final_source
    assert res.repairs == ["superfluous rw"]


@pytest.mark.asyncio
async def test_model_sees_its_own_error_when_dropping_does_not_help():
    lean = _Lean(lambda s: _bad(_rw_error(5, 6)) if "rw [foo]" in s else _bad("proof.lean:5:2: error: other"))
    llm = _LLM(ANSWER)
    res = await run_subagent(0, ORIGINAL, llm, lean, max_turns=2)
    assert not res.proven
    assert "Did not find an occurrence" in llm.prompts[1] and "rw [foo]" in llm.prompts[1]


@pytest.mark.asyncio
async def test_unreadable_library_does_not_count_against_the_proof():
    results = [CompileResult(success=False, has_sorry=False, errors=["Lean could not read"], unreadable=True), OK]
    lean = _Lean(lambda s: results.pop(0))
    llm = _LLM("```lean4\ntheorem t (a : Nat) : a = a := by\n  rfl\n```")
    res = await run_subagent(0, ORIGINAL, llm, lean, max_turns=2)
    assert res.proven  # the same proof is compiled again, not skipped as a repeat
    assert "could not read" not in llm.prompts[1]


@pytest.mark.asyncio
async def test_repairs_of_the_accepted_proof_are_named():
    answer = "```lean4\ntheorem t (a : Nat) : a = a := by\n  have := ∑ i in s, i\n  exact le_div_iff h\n```"
    res = await run_subagent(0, ORIGINAL, _LLM(answer), _Lean(lambda s: OK), max_turns=1)
    assert res.proven and res.repairs == ["big operator syntax", "lemma names"]


@pytest.mark.asyncio
async def test_untouched_proof_has_no_repairs():
    answer = "```lean4\ntheorem t (a : Nat) : a = a := by\n  rfl\n```"
    res = await run_subagent(0, ORIGINAL, _LLM(answer), _Lean(lambda s: OK), max_turns=1)
    assert res.proven and res.repairs == []
