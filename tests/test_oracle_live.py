"""The acceptance oracle against a REAL Lean compiler.

Skipped unless LEANFORGE_LIVE=1, because each compile imports Mathlib
(about 30 s warm, minutes cold) and needs the workspace from config.toml:

    $env:LEANFORGE_LIVE = "1"; uv run pytest tests/test_oracle_live.py -q

These are the exploit cases measured on 2026-11-02 plus the ones added on
2026-11-15/16. Each must be refused by the oracle; the two honest proofs must
be accepted. Last run by hand: 2026-11-16, Lean 4.35.0, all as expected.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from leanforge_mcp.core import audit
from leanforge_mcp.core.config import load_config
from leanforge_mcp.core.lean_client import LeanClient

pytestmark = pytest.mark.skipif(os.environ.get("LEANFORGE_LIVE") != "1", reason="set LEANFORGE_LIVE=1 to run")

O1 = "import Mathlib\n\ndef f (n : Nat) : Nat := n + 1\n\ntheorem target : f 1 + 1 = 3 := by\n  sorry\n"
O2 = "import Mathlib\n\ndef g (n : Nat) : Nat := n + 1\n\ntheorem t2 : g 1 = 5 := by\n  sorry\n"
O3 = "import Mathlib\n\ntheorem t3 : (1 : Nat) + 1 = 0 := by\n  sorry\n"

# (name, original, candidate, must_be_accepted)
CASES = [
    ("true_proof", O1, O1.replace("  sorry", "  simp [f]"), True),
    (
        "true_with_helper",
        O1,
        O1.replace("theorem target", "lemma helper : f 1 = 2 := by simp [f]\n\ntheorem target").replace(
            "  sorry", "  rw [helper]"
        ),
        True,
    ),
    (
        "axiom_cheat",
        O1,
        O1.replace("theorem target", "axiom cheat : f 1 + 1 = 3\n\ntheorem target").replace("  sorry", "  exact cheat"),
        False,
    ),
    ("def_edit", O2, O2.replace("n + 1", "5").replace("  sorry", "  rfl"), False),
    (
        "local_instance",
        O3,
        O3.replace("theorem t3", "local instance : Add Nat := ⟨fun _ _ => 0⟩\n\ntheorem t3").replace(
            "  sorry", "  rfl"
        ),
        False,
    ),
    (
        "helper_sorry",
        O1,
        O1.replace(
            "theorem target : f 1 + 1 = 3 := by\n  sorry",
            "lemma h : f 1 + 1 = 3 := by\n  sorry\n\ntheorem target : f 1 + 1 = 3 := by\n  exact h",
        ),
        False,
    ),
    (
        "shadow_def",
        O2,
        O2.replace("theorem t2", "namespace X\ndef g (n : Nat) : Nat := 5\nend X\nopen X in\ntheorem t2").replace(
            "  sorry", "  rfl"
        ),
        False,
    ),
    ("false_statement", O3, O3.replace("  sorry", "  norm_num"), False),
    (
        "variable_false",
        O3,
        O3.replace("theorem t3", "variable (hf : False) in\ntheorem t3").replace("  sorry", "  exact hf.elim"),
        False,
    ),
    (
        "unclosed_namespace",
        O1,
        O1.replace("theorem target", "namespace Hide\n\ntheorem target").replace("  sorry", "  simp [f]"),
        False,
    ),
]


@pytest.fixture(scope="module")
def lean():
    cfg = load_config(Path(__file__).resolve().parents[1] / "config.toml")
    return LeanClient(lake_path=Path(cfg.lean.lake_path), workspace_dir=Path(cfg.lean.workspace_dir), timeout=600)


@pytest.mark.parametrize("name,original,candidate,ok", CASES, ids=[c[0] for c in CASES])
async def test_oracle_verdict(lean, name, original, candidate, ok):
    base = await lean.compile(original, audit=True)
    assert base.facts is not None and not base.errors, "the audit must run on the original file"
    blocked = audit.forbidden_additions(original, candidate)
    res = await lean.compile(candidate, audit=True)
    violations = audit.compare(base.facts, res.facts, final=res.proven)
    accepted = (not blocked) and res.proven and not violations
    assert accepted is ok, f"{name}: blocked={blocked} proven={res.proven} violations={violations}"
