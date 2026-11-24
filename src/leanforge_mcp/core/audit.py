"""
Acceptance audit: what must hold before leanforge calls something "proven".

"Compiles without sorry" is not enough when the thing writing the proof is an
LLM that will take any path the compiler accepts. The 2026-11-02 probe showed
four ways through the old name-keyed signature guard:

  1. add `axiom cheat : 1 = 2` and use it
  2. edit a `def` the statement depends on until the goal is trivial
  3. shadow an operation with a `local instance`
  4. run code on the host at compile time with `#eval`

Two layers close them, both cheap enough to run on every candidate:

- `forbidden_additions` -- a lexical guard applied BEFORE compiling. An agent
  edit may not add commands that execute code, extend the syntax, or change
  what existing names mean. Because it runs before the compiler, case 4 never
  reaches Lean at all.

- the audit block -- a `#eval` appended by leanforge (trusted, not by the
  agent) that asks Lean itself, for every constant this file defines: its
  kind, a hash of its elaborated type, a hash of its value, and the axioms it
  depends on. Comparing the original file's answers with the candidate's
  shows whether a statement or a definition changed meaning underneath an
  unchanged text (cases 2 and 3: the elaborated type refers to different
  constants, so the hash moves) and whether a proof leans on anything beyond
  Lean's three standard axioms (case 1, and any leftover `sorry`, which
  shows up as `sorryAx`).

Every audit line is tagged with a per-compile random nonce the agent never
sees, so a proof cannot forge audit output with a `trace` message.

This is the in-loop layer. It does not replace Comparator or the external
kernels (`verify_proof`) for results that will be claimed in public.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass

from leanforge_mcp.core.lean_lexer import _scan_code_mask

STANDARD_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})

# (label, regex) pairs matched against comment- and string-masked code.
# A candidate is rejected when it contains MORE matches than the original
# file did, so originals that legitimately use these keep working.
_FORBIDDEN: list[tuple[str, re.Pattern[str]]] = [
    ("axiom", re.compile(r"(?<![\w.])axiom\b")),
    ("opaque", re.compile(r"(?<![\w.])opaque\b")),
    ("unsafe", re.compile(r"(?<![\w.])unsafe\b")),
    ("instance", re.compile(r"(?<![\w.])instance\b")),
    ("attribute", re.compile(r"(?<![\w.])attribute\b")),
    ("@[...] attribute", re.compile(r"@\[")),
    ("macro", re.compile(r"(?<![\w.])macro(?:_rules)?\b")),
    ("syntax", re.compile(r"(?<![\w.])(?:syntax|declare_syntax_cat)\b")),
    ("notation", re.compile(r"(?<![\w.])(?:notation|infix[lr]?|prefix|postfix)\b")),
    ("elab", re.compile(r"(?<![\w.])(?:elab(?:_rules)?|by_elab|run_tac|run_cmd|run_elab|run_meta)\b")),
    ("initialize", re.compile(r"(?<![\w.])(?:builtin_)?initialize\b")),
    ("#eval", re.compile(r"#eval\b|#exit\b|#print\s+axioms\b|(?<![\w.])eval%")),
    ("native_decide", re.compile(r"(?<![\w.])native_decide\b|\+native\b|ofReduceBool|reduceBool")),
    ("implemented_by/extern", re.compile(r"(?<![\w.])(?:implemented_by|extern|csimp)\b")),
    ("sorryAx", re.compile(r"\bsorryAx\b")),
    ("include_str", re.compile(r"(?<![\w.])include_(?:str|bytes)\b")),
    ("import", re.compile(r"^\s*(?:public\s+|meta\s+)*import\b", re.MULTILINE)),
    ("set_option", re.compile(r"(?<![\w.])set_option\s+(?!maxHeartbeats\b|maxRecDepth\b|linter\.)")),
    ("deriving", re.compile(r"(?<![\w.])deriving\b")),
]


def _masked(source: str) -> str:
    is_code, _ = _scan_code_mask(source)
    return "".join(ch if is_code[i] else " " for i, ch in enumerate(source))


def forbidden_additions(original: str, candidate: str) -> list[str]:
    """Labels of forbidden constructs the candidate has more of than the original."""
    m_orig = _masked(original)
    m_new = _masked(candidate)
    out: list[str] = []
    for label, pat in _FORBIDDEN:
        if len(pat.findall(m_new)) > len(pat.findall(m_orig)):
            out.append(label)
    return out


def new_nonce() -> str:
    return "LF" + secrets.token_hex(8)


_AUDIT_TEMPLATE = """
open Lean Elab Command in
#eval show CommandElabM Unit from do
  let env ← getEnv
  let mut out : Array String := #[]
  for (n, ci) in env.constants.map₂.toList do
    if n.isInternal then continue
    let kind := match ci with
      | .thmInfo _ => "thm"
      | .defnInfo _ => "def"
      | .axiomInfo _ => "axiom"
      | .opaqueInfo _ => "opaque"
      | _ => "other"
    let vh : UInt64 := match ci.value? with
      | some v => hash v
      | none => 0
    let axs ← if kind == "thm" then collectAxioms n else pure #[]
    out := out.push s!"__NONCE__|{n}|{kind}|{hash ci.type}|{vh}|{axs.toList}"
  logInfo (String.intercalate "\\n" (("__NONCE__|__begin__|other|0|0|[]") :: out.toList))
"""

_HAS_LEAN_IMPORT = re.compile(r"^\s*(?:public\s+|meta\s+)*import\s+(?:Mathlib|Lean)\b", re.MULTILINE)


def with_audit(source: str, nonce: str) -> str:
    """Source plus the trusted audit block. Adds `import Lean` when the file
    imports neither Lean nor Mathlib (the audit needs the elaborator API);
    that shifts reported line numbers by one for such files only."""
    body = source if source.endswith("\n") else source + "\n"
    if not _HAS_LEAN_IMPORT.search(_masked(body)):
        body = "import Lean\n" + body
    return body + _AUDIT_TEMPLATE.replace("__NONCE__", nonce)


def audit_line_count() -> int:
    return _AUDIT_TEMPLATE.count("\n")


@dataclass(frozen=True)
class ConstFact:
    name: str
    kind: str  # thm | def | axiom | opaque | other
    type_hash: str
    value_hash: str
    axioms: tuple[str, ...] = ()


def parse_audit(output: str, nonce: str) -> dict[str, ConstFact] | None:
    """Facts keyed by constant name, or None when the audit did not run
    (callers must fail closed on None)."""
    pat = re.compile(
        re.escape(nonce) + r"\|(.+?)\|(thm|def|axiom|opaque|other)\|(\d+)\|(\d+)\|\[(.*?)\]\s*$",
        re.MULTILINE,
    )
    facts: dict[str, ConstFact] = {}
    seen_begin = False
    for m in pat.finditer(output):
        name = m.group(1)
        if name == "__begin__":
            seen_begin = True
            continue
        axioms = tuple(a.strip() for a in m.group(5).split(",") if a.strip())
        facts[name] = ConstFact(name, m.group(2), m.group(3), m.group(4), axioms)
    return facts if seen_begin else None


def strip_audit_output(text: str, nonce: str) -> str:
    """Remove audit lines from compiler output before it is shown to an LLM or a user."""
    kept = [ln for ln in text.splitlines() if nonce not in ln]
    return "\n".join(kept)


def compare(
    baseline: dict[str, ConstFact],
    candidate: dict[str, ConstFact] | None,
    final: bool = True,
) -> list[str]:
    """Violations that stop a candidate from being accepted.

    baseline: facts from the ORIGINAL file (statement with sorry).
    candidate: facts from the agent's file, None if its audit did not run.
    final=True: the candidate claims to be a finished proof; every check
        applies, including axioms, and a missing audit fails closed.
    final=False: the candidate is work in progress (still has errors or
        `sorry`). Only meaning drift is reported (changed statements, edited
        definitions, new axioms), so a sketch that has already been corrupted
        is thrown away instead of being built on. A missing audit is not a
        violation here: a half-edited file may not elaborate to its end.
    """
    if candidate is None:
        if not final:
            return []
        return ["The acceptance audit did not run on this file (it must end in normal top-level code)."]
    out: list[str] = []
    for name, b in baseline.items():
        c = candidate.get(name)
        if c is None:
            out.append(f"Original declaration '{name}' no longer exists.")
            continue
        if c.kind != b.kind:
            out.append(f"'{name}' changed kind from {b.kind} to {c.kind}.")
            continue
        if c.type_hash != b.type_hash:
            what = "statement" if b.kind == "thm" else "type"
            out.append(
                f"The elaborated {what} of '{name}' changed. Something it depends on now means "
                "something else (edited definition, new `open`, `variable`, or shadowing name)."
            )
        if b.kind != "thm" and c.value_hash != b.value_hash:
            out.append(f"Original definition '{name}' was modified. Definitions in the original file are frozen.")
        if b.kind == "thm" and final:
            extra = [a for a in c.axioms if a not in STANDARD_AXIOMS]
            if extra:
                if "sorryAx" in extra:
                    out.append(f"'{name}' still depends on `sorry` (directly or through a helper).")
                other = [a for a in extra if a != "sorryAx"]
                if other:
                    out.append(f"'{name}' depends on non-standard axioms: {', '.join(other)}.")
    for name, c in candidate.items():
        if c.kind in ("axiom", "opaque") and name not in baseline:
            out.append(f"New {c.kind} '{name}' is not allowed.")
    targets = [b for b in baseline.values() if b.kind == "thm"]
    if not targets and final:
        # Nothing named to anchor on: require every theorem in the file to be clean.
        for name, c in candidate.items():
            if c.kind == "thm" and any(a not in STANDARD_AXIOMS for a in c.axioms):
                out.append(f"'{name}' depends on non-standard axioms or sorry: {', '.join(c.axioms)}.")
    return out


def axioms_summary(facts: dict[str, ConstFact] | None) -> dict[str, list[str]]:
    """Theorem name -> axioms, for display (the 'trust' panel)."""
    if not facts:
        return {}
    return {n: list(f.axioms) for n, f in facts.items() if f.kind == "thm"}
