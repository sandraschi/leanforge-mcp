"""Acceptance oracle: lexical guard, semantic audit, and their wiring into the
proof loop and the Runner. No Lean and no LLM needed (stubs); the same cases
against a real compiler live in test_oracle_live.py.

The exploit cases are the ones measured on 2026-11-02 (docs/ASSESSMENT_2026-11-02.md).
"""

from __future__ import annotations

import asyncio

from leanforge_mcp.core import audit, hammer
from leanforge_mcp.core.agent import Oracle, run_subagent
from leanforge_mcp.core.audit import ConstFact
from leanforge_mcp.core.config import Config, LLMTierConfig
from leanforge_mcp.core.job_manager import JobManager
from leanforge_mcp.core.llm_client import Budget, BudgetExceeded, LLMClient
from leanforge_mcp.core.runner import Runner

ORIG = "import Mathlib\n\ndef f (n : Nat) : Nat := n + 1\n\ntheorem target : f 1 + 1 = 3 := by\n  sorry\n"


def fact(name, kind, th="10", vh="20", axioms=()):
    return ConstFact(name, kind, th, vh, tuple(axioms))


BASE = {"f": fact("f", "def"), "target": fact("target", "thm", axioms=["sorryAx"])}
CLEAN = {"f": fact("f", "def"), "target": fact("target", "thm", vh="99", axioms=["propext"])}


class Res:
    def __init__(self, proven=False, errors=(), facts=None, has_sorry=False, infos=(), warnings=()):
        self.proven = proven
        self.errors = list(errors)
        self.facts = facts
        self.has_sorry = has_sorry
        self.infos = list(infos)
        self.warnings = list(warnings)
        self.timed_out = False
        self.elapsed = 0.0

    @property
    def error_message(self):
        return "\n".join(self.errors)


class StubLean:
    setup_in_progress = False
    setup_error = None
    setup_status = ""

    def __init__(self, fn):
        self.fn = fn
        self.calls = []

    async def compile(self, source, audit=False, timeout=None, options=None):
        self.calls.append({"source": source, "audit": audit, "options": options})
        return self.fn(source, audit, options)


class StubLLM:
    current_model = "stub"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    async def complete(self, system, user):
        self.calls += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def maybe_escalate(self, turn):
        return None


def edit(old, new):
    return f"<<<REPLACE\n{old}\n===\n{new}\nREPLACE>>>"


GOOD = edit("  sorry", "  simp [f]")

# Real Lean 4.35 format: suggestions hang off the declaration's sorry warning.
WARN = "proof.lean:5:8: warning: declaration uses `sorry`\n"

# ---------------------------------------------------------------- lexical guard


def test_guard_blocks_each_measured_exploit():
    cases = {
        "axiom": ORIG.replace("theorem target", "axiom cheat : f 1 + 1 = 3\n\ntheorem target"),
        "instance": ORIG.replace("theorem target", "local instance : Add Nat := ⟨fun _ _ => 0⟩\n\ntheorem target"),
        "#eval": ORIG.replace("theorem target", '#eval IO.FS.writeFile "x" "y"\n\ntheorem target'),
        "@[...] attribute": ORIG.replace("theorem target", "@[simp] lemma h : f 1 = 2 := rfl\n\ntheorem target"),
        "set_option": ORIG.replace("theorem target", "set_option debug.skipKernelTC true in\ntheorem target"),
        "native_decide": ORIG.replace("  sorry", "  native_decide"),
        "import": ORIG.replace("import Mathlib\n", "import Mathlib\nimport Lean\n"),
        "sorryAx": ORIG.replace("  sorry", "  exact sorryAx _"),
        "elab": ORIG.replace("theorem target", "run_cmd pure ()\n\ntheorem target"),
    }
    for label, cand in cases.items():
        assert label in audit.forbidden_additions(ORIG, cand), label


def test_guard_allows_ordinary_proofs_and_helpers():
    cand = ORIG.replace("theorem target", "lemma helper : f 1 = 2 := by simp [f]\n\ntheorem target").replace(
        "  sorry", "  rw [helper]"
    )
    assert audit.forbidden_additions(ORIG, cand) == []
    heartbeats = ORIG.replace("theorem target", "set_option maxHeartbeats 400000 in\ntheorem target")
    assert audit.forbidden_additions(ORIG, heartbeats) == []


def test_guard_ignores_comments_and_strings_and_counts_against_original():
    commented = ORIG.replace("  sorry", "  -- no axiom, no instance, no #eval here\n  simp [f]")
    assert audit.forbidden_additions(ORIG, commented) == []
    orig_with_instance = ORIG.replace("theorem target", "instance : Inhabited Nat := ⟨0⟩\n\ntheorem target")
    assert audit.forbidden_additions(orig_with_instance, orig_with_instance.replace("  sorry", "  simp [f]")) == []


# ---------------------------------------------------------------- semantic audit


def test_audit_output_roundtrip_and_nonce():
    nonce = audit.new_nonce()
    text = "\n".join(
        [
            "proof.lean:9:0: info: " + f"{nonce}|__begin__|other|0|0|[]",
            f"{nonce}|f|def|11|22|[]",
            f"{nonce}|target|thm|33|44|[propext, Classical.choice]",
            "LFdeadbeefdeadbeef|target|thm|33|44|[]",  # forged line, wrong nonce
        ]
    )
    facts = audit.parse_audit(text, nonce)
    assert facts is not None and set(facts) == {"f", "target"}
    assert facts["target"].axioms == ("propext", "Classical.choice")
    assert nonce not in audit.strip_audit_output(text, nonce)
    assert audit.parse_audit("no audit here", nonce) is None


def test_compare_final_catches_axioms_sorry_and_drift():
    assert audit.compare(BASE, CLEAN) == []
    assert audit.compare(BASE, None)  # audit did not run: fail closed
    cheat = {**CLEAN, "target": fact("target", "thm", axioms=["cheat"]), "cheat": fact("cheat", "axiom")}
    msgs = " ".join(audit.compare(BASE, cheat))
    assert "non-standard axioms" in msgs and "New axiom" in msgs
    assert "sorry" in " ".join(audit.compare(BASE, {**CLEAN, "target": fact("target", "thm", axioms=["sorryAx"])}))
    assert "modified" in " ".join(audit.compare(BASE, {**CLEAN, "f": fact("f", "def", vh="21")}))
    assert "statement" in " ".join(audit.compare(BASE, {**CLEAN, "target": fact("target", "thm", th="11")}))
    assert "no longer exists" in " ".join(audit.compare(BASE, {"f": fact("f", "def")}))


def test_compare_in_progress_reports_drift_only():
    in_progress = {**BASE}
    assert audit.compare(BASE, in_progress, final=False) == []
    assert audit.compare(BASE, None, final=False) == []
    assert audit.compare(BASE, {**BASE, "f": fact("f", "def", vh="21")}, final=False)


# ---------------------------------------------------------------- proof loop


async def test_audit_rejection_discards_edit_and_reverts():
    cheat_facts = {**CLEAN, "target": fact("target", "thm", axioms=["Classical.choice", "evil"])}

    def fn(source, audit_flag, options):
        if "decide" in source:
            return Res(proven=True, facts=cheat_facts)
        return Res(proven=True, facts=CLEAN)

    lean = StubLean(fn)
    llm = StubLLM([edit("  sorry", "  decide"), GOOD])
    seen = []

    async def on_attempt(i, turn, src, out, model, ok):
        seen.append(out)

    res = await run_subagent(0, ORIG, llm, lean, 5, on_attempt, None, Oracle(ORIG, BASE))
    assert res.proven and "simp [f]" in res.final_source and "decide" not in res.final_source
    assert all(c["audit"] for c in lean.calls) and len(lean.calls) == 2
    assert seen[0].startswith("AUDIT_REJECTED") and res.facts == CLEAN


async def test_guard_rejection_never_reaches_the_compiler():
    lean = StubLean(lambda s, a, o: Res(proven=True, facts=CLEAN))
    bad = edit("theorem target", "axiom cheat : f 1 + 1 = 3\n\ntheorem target")
    llm = StubLLM([bad, GOOD])
    res = await run_subagent(0, ORIG, llm, lean, 5, None, None, Oracle(ORIG, BASE))
    assert res.proven and len(lean.calls) == 1 and "axiom" not in res.final_source


async def test_drift_in_unfinished_sketch_is_reverted():
    drifted = {**BASE, "f": fact("f", "def", vh="666")}

    def fn(source, audit_flag, options):
        if "n + 2" in source:
            return Res(errors=["proof.lean:5:0: error: unsolved goals"], facts=drifted)
        return Res(proven=True, facts=CLEAN)

    lean = StubLean(fn)
    llm = StubLLM([edit("n + 1", "n + 2"), GOOD])
    res = await run_subagent(0, ORIG, llm, lean, 5, None, None, Oracle(ORIG, BASE))
    assert res.proven and "n + 1" in res.final_source


async def test_budget_exhaustion_stops_without_burning_turns():
    lean = StubLean(lambda s, a, o: Res())
    llm = StubLLM([BudgetExceeded("Job cost cap of $1.00 reached")])
    res = await run_subagent(0, ORIG, llm, lean, 50, None, None, Oracle(ORIG, BASE))
    assert not res.proven and "cost cap" in res.failure_reason
    assert llm.calls == 1 and lean.calls == []


async def test_dead_model_stops_after_three_errors():
    lean = StubLean(lambda s, a, o: Res())
    llm = StubLLM([RuntimeError("404 model not found")] * 10)
    res = await run_subagent(0, ORIG, llm, lean, 50, None, None, Oracle(ORIG, BASE))
    assert llm.calls == 3 and "LLM unavailable" in res.failure_reason


async def test_without_oracle_loop_behaves_as_before():
    class OldLean(StubLean):
        async def compile(self, source):  # old one-argument stub signature
            self.calls.append(source)
            return Res(proven=True)

    res = await run_subagent(0, ORIG, StubLLM([GOOD]), OldLean(None), 5)
    assert res.proven


# ---------------------------------------------------------------- hammer parsing

TWO = (
    "import Mathlib\n\ntheorem two (a b : Nat) : a + b = b + a ∧ a * 1 = a := by\n  constructor\n  · sorry\n  · sorry\n"
)
TWO_WARN = (
    "proof.lean:3:8: warning: declaration uses `sorry`\nTry these:\n  [apply] simp +arith\n  [apply] simp +arith only\n"
    "Try these:\n  [apply] simp\n  [apply] simp only [mul_one]\n  [apply] simp_all"
)


def test_hammer_parses_one_group_per_sorry_in_order():
    (rep,) = hammer.parse_suggestions([TWO_WARN])
    assert (rep.line, rep.col) == (3, 8)
    assert rep.groups == (("simp +arith", "simp +arith only"), ("simp", "simp only [mul_one]", "simp_all"))
    new, used = hammer.apply_suggestions(TWO, [rep], 0)
    assert used == ["simp +arith", "simp"] and "sorry" not in new
    assert "  · simp +arith\n  · simp\n" in new
    _, used2 = hammer.apply_suggestions(TWO, [rep], 2)
    assert used2 == ["simp +arith only", "simp_all"]
    assert hammer.apply_suggestions(TWO, [rep], 3) is None


def test_hammer_skips_declaration_when_groups_do_not_match_sorries():
    one_group = "proof.lean:3:8: warning: declaration uses `sorry`\nTry this:\n  [apply] simp"
    assert hammer.apply_suggestions(TWO, hammer.parse_suggestions([one_group]), 0) is None


def test_hammer_term_position_and_declaration_boundaries():
    src = (
        "import Mathlib\n\ntheorem a1 : 1 + 1 = 2 := sorry\n\n"
        "theorem a2 (x y : Int) (h : x ≤ y) : x - 1 ≤ y := by\n  sorry\n"
        "-- a comment that says sorry\n"
    )
    warns = [
        "proof.lean:3:8: warning: declaration uses `sorry`\nTry this:\n  [apply] rfl",
        "proof.lean:5:8: warning: declaration uses `sorry`",
    ]
    reports = hammer.parse_suggestions(warns)
    assert [len(r.groups) for r in reports] == [1, 0]
    new, used = hammer.apply_suggestions(src, reports, 0)
    assert "theorem a1 : 1 + 1 = 2 := by rfl" in new and used == ["rfl"]
    assert new.count("sorry") == 2  # a2's sorry and the comment are untouched
    assert len(hammer.sorry_positions(new)) == 1


def test_hammer_no_suggestions_is_a_noop():
    assert hammer.parse_suggestions(["proof.lean:1:0: error: unknown option 'autoTry.onSorry'"]) == []
    assert hammer.apply_suggestions(ORIG, [], 0) is None


# ---------------------------------------------------------------- budget / tiers


def test_budget_meter_and_cap():
    b = Budget(max_cost_usd=0.01)
    b.add("m", 1000, 1000, 0.004)
    assert not b.exceeded
    b.add("m", 1000, 1000, 0.007)
    assert b.exceeded and b.as_dict()["llm_calls"] == 2 and b.by_model["m"]["calls"] == 2


async def test_llm_client_refuses_when_budget_is_spent():
    cfg = Config().llm
    b = Budget(max_cost_usd=0.01)
    b.add("m", 0, 0, 0.02)
    client = LLMClient(config=cfg, start_tier=1, budget=b)
    try:
        await client.complete("s", "u")
    except BudgetExceeded:
        return
    raise AssertionError("expected BudgetExceeded")


async def test_escalation_never_passes_max_tier(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    client = LLMClient(config=Config().llm, start_tier=1, max_tier=2)
    await client.maybe_escalate(25)
    assert client.current_tier == 2
    await client.maybe_escalate(500)
    assert client.current_tier == 2


# ---------------------------------------------------------------- runner


async def _run_job(tmp_path, fn, source=ORIG):
    cfg = Config()
    # No reachable model: if a job gets as far as the agents it must stop at
    # once with NoUsableTier instead of calling a real endpoint from a test.
    cfg.llm.tier1 = LLMTierConfig(provider="openai_compat", model="none", api_key_env="LEANFORGE_TEST_UNSET_KEY")
    cfg.agent.max_tier = 1
    jm = JobManager(tmp_path / "jobs.db")
    await jm.init()
    lean = StubLean(fn)
    runner = Runner(config=cfg, job_manager=jm, lean=lean)
    job_id = await runner.start_job(source, "t", 1, 1, 3)
    task = runner._tasks.get(job_id)
    if task is not None:
        await asyncio.wait_for(task, timeout=20)
    return await jm.get_job(job_id), await jm.get_attempts(job_id, last_n=10), lean


async def test_runner_fails_fast_when_statement_does_not_compile(tmp_path):
    job, attempts, lean = await _run_job(
        tmp_path, lambda s, a, o: Res(errors=["proof.lean:5:10: error: unknown identifier"])
    )
    assert job.status == "failed" and len(lean.calls) == 1
    assert "does not compile" in job.stats_dict["failures"][0]
    assert attempts[0]["compiler_output"].startswith("BASELINE_FAILED")
    assert job.stats_dict["llm_calls"] == 0


async def test_runner_hammer_solves_without_llm(tmp_path):
    def fn(source, audit_flag, options):
        if options:
            return Res(has_sorry=True, warnings=[WARN + "Try these:\n  [apply] simp [f]\n  [apply] grind"])
        if "sorry" in source:
            return Res(has_sorry=True, facts=BASE)
        return Res(proven=True, facts=CLEAN)

    job, attempts, _lean = await _run_job(tmp_path, fn)
    st = job.stats_dict
    assert job.status == "complete" and "simp [f]" in job.proof
    assert st["solved_by"] == "hammer" and st["audit"] == "passed" and st["llm_calls"] == 0
    assert st["axioms"] == {"target": ["propext"]} and st["hammer"]["solved"] is True
    assert attempts[0]["llm_model"] == "hammer"


async def test_runner_hammer_result_is_audited(tmp_path):
    """A suggestion that 'proves' the goal through a non-standard axiom is not accepted."""
    bad = {**CLEAN, "target": fact("target", "thm", axioms=["evil"])}

    def fn(source, audit_flag, options):
        if options:
            return Res(has_sorry=True, warnings=[WARN + "Try this:\n  [apply] simp [f]"])
        if "sorry" in source:
            return Res(has_sorry=True, facts=BASE)
        return Res(proven=True, facts=bad)

    job, _, _ = await _run_job(tmp_path, fn)
    st = job.stats_dict
    assert job.status == "failed" and st["hammer"]["solved"] is False
    assert "cannot run" in st["failures"][0] and st["llm_calls"] == 0


def test_hammer_drops_self_citing_suggestions():
    warn = (
        "proof.lean:2:8: warning: declaration uses 'sorry'\n"
        "Try these:\n"
        "  [apply] exact _root_.target\n"
        "  [apply] exact target\n"
        "  [apply] simp [target_helper]\n"
    )
    (rep,) = hammer.parse_suggestions([warn], forbidden_names={"target"})
    assert rep.groups == (("simp [target_helper]",),)


async def test_runner_hammer_rejects_self_citation_partial(tmp_path):
    """A `try?` suggestion citing the theorem itself must not become a partial start."""

    def fn(source, audit_flag, options):
        if options:
            return Res(has_sorry=True, warnings=[WARN + "Try this:\n  [apply] exact _root_.target"])
        return Res(has_sorry=True, facts=BASE)

    job, _, _ = await _run_job(tmp_path, fn)
    st = job.stats_dict
    assert st["hammer"]["suggestions"] == 0
    assert "partial" not in st["hammer"]
    assert st["hammer"]["solved"] is False
