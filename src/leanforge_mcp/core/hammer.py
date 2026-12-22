"""
Zero-token automation pass.

Since Lean 4.33 `try?` can run by itself wherever a proof is missing. With the
option `autoTry.onSorry` set, the "declaration uses `sorry`" warning of each
declaration carries, per `sorry` in it and in source order, the tactics that
would close that goal. Format observed on Lean 4.35.0 (2026-11-16):

    proof.lean:3:8: warning: declaration uses `sorry`
    Try these:
      [apply] simp +arith
      [apply] simp +arith only
    Try these:
      [apply] simp
      [apply] simp_all

(the position is the declaration's name; "Try this:" when there is exactly one
suggestion). One compile therefore answers "can plain automation do this?" for
every open goal, before any LLM is called.

This module only parses those reports and applies them to the source. The
caller (Runner._hammer) compiles the result and runs the acceptance audit on
it, so nothing here is trusted: a wrong parse simply fails to compile.

Needs Lean >= 4.33. On older toolchains the option is unknown, no suggestions
are found, and the pass is a no-op.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass

from leanforge_mcp.core.lean_lexer import _scan_code_mask

# Passed to Lean as -D flags by LeanClient.compile (trusted, never agent-set).
OPTIONS = {"autoTry.onSorry": "true"}

# How many alternative suggestions per goal are tried (one compile each).
MAX_PICKS = 3

_SORRY = re.compile(r"(?<![\w.])sorry(?![\w.'])")
_HEADER = re.compile(r"^[^\n]*?:(\d+):(\d+):\s*warning:[^\n]*declaration uses", re.IGNORECASE)
_GROUP = re.compile(r"^Try th(?:is|ese):[ \t]*(.*)$")
_APPLY = re.compile(r"^[ \t]*\[apply\][ \t]+(\S.*?)[ \t]*$")


@dataclass(frozen=True)
class Report:
    """One declaration that uses `sorry`, with one tactic group per `sorry`
    that `try?` could close (possibly none)."""

    line: int  # 1-based, position of the declaration name as Lean reports it
    col: int  # 0-based codepoints
    groups: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class SorryPos:
    offset: int
    term_position: bool  # `:= sorry` (needs `by`), as opposed to a tactic


def _masked(source: str) -> str:
    is_code, _ = _scan_code_mask(source)
    return "".join(ch if is_code[i] else " " for i, ch in enumerate(source))


def sorry_positions(source: str) -> list[SorryPos]:
    """Every `sorry` in real code (comments and strings masked out)."""
    masked = _masked(source)
    return [SorryPos(m.start(), masked[: m.start()].rstrip().endswith(":=")) for m in _SORRY.finditer(masked)]


def references_names(tactic: str, names: Collection[str]) -> bool:
    """True when `tactic` mentions any declaration name in `names` as an identifier
    (including qualified forms like `_root_.<name>`)."""
    for name in names:
        if name and re.search(rf"(?<![\w']){re.escape(name)}(?![\w'])", tactic):
            return True
    return False


def parse_suggestions(diagnostics: list[str], forbidden_names: Collection[str] = ()) -> list[Report]:
    """A Report per "declaration uses sorry" warning, in the order given.
    Declarations without any suggestion are kept: their positions delimit
    which `sorry` belongs to which declaration."""
    out: list[Report] = []
    for block in diagnostics:
        head = _HEADER.match(block)
        if not head:
            continue
        groups: list[list[str]] = []
        for line in block.splitlines()[1:]:
            g = _GROUP.match(line)
            if g:
                groups.append([])
                inline = g.group(1).strip()
                if inline:
                    if m := _APPLY.match(inline):
                        inline = m.group(1)
                    groups[-1].append(inline)
                continue
            a = _APPLY.match(line)
            if a and groups:
                groups[-1].append(a.group(1))
        # A suggestion that gives up or cites the target declaration itself is not a proof.
        cleaned = tuple(
            tuple(dict.fromkeys(t for t in g if not _SORRY.search(t) and not references_names(t, forbidden_names)))
            for g in groups
        )
        out.append(Report(int(head.group(1)), int(head.group(2)), tuple(g for g in cleaned if g)))
    return out


def _offset(source: str, line: int, col: int) -> int:
    start = 0
    for _ in range(line - 1):
        nxt = source.find("\n", start)
        if nxt == -1:
            return len(source)
        start = nxt + 1
    return start + col


def apply_suggestions(source: str, reports: list[Report], pick: int = 0) -> tuple[str, list[str]] | None:
    """Replace each `sorry` that has a suggestion with its `pick`-th tactic.

    The `sorry`s of a declaration are those between its reported position and
    the next reported declaration. Groups are matched to them in order, and
    only when there is exactly one group per `sorry`: with fewer groups Lean
    does not say which `sorry` was left out, so that declaration is skipped.
    Returns (new_source, tactics_used), or None when nothing could be applied
    or `pick` is past every group.
    """
    positions = sorry_positions(source)
    with_groups = [r for r in reports if r.groups]
    if not positions or not with_groups:
        return None
    if pick > 0 and all(len(g) <= pick for r in with_groups for g in r.groups):
        return None

    starts = sorted(_offset(source, r.line, r.col) for r in reports)
    chosen: dict[int, str] = {}  # sorry offset -> tactic
    for r in with_groups:
        begin = _offset(source, r.line, r.col)
        later = [s for s in starts if s > begin]
        end = later[0] if later else len(source)
        mine = [p for p in positions if begin <= p.offset < end]
        if len(mine) != len(r.groups):
            continue
        for pos, group in zip(mine, r.groups, strict=True):
            chosen[pos.offset] = group[min(pick, len(group) - 1)]
    if not chosen:
        return None

    by_offset = {p.offset: p for p in positions}
    result = source
    used: list[str] = []
    for off in sorted(chosen, reverse=True):  # back to front keeps offsets valid
        tactic = chosen[off]
        text = f"by {tactic}" if by_offset[off].term_position else tactic
        result = result[:off] + text + result[off + len("sorry") :]
        used.append(tactic)
    used.reverse()
    return result, used
