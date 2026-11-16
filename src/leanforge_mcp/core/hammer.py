"""
Zero-token automation pass.

Since Lean 4.33 `try?` can run by itself wherever a proof is missing. With the
option `autoTry.onSorry` set, compiling a file reports, for every `sorry`, the
tactics that would close that goal ("Try these: [apply] simp ..."). One compile
therefore answers "can plain automation do this?" for every open goal, before
any LLM is called.

This module only parses those reports and applies them to the source. The
caller (Runner._hammer) compiles the result and runs the acceptance audit on
it, so nothing here is trusted: a wrong parse simply fails to compile.

Needs Lean >= 4.33. On older toolchains the option is unknown, the probe
compile reports an error, no suggestions are found, and the pass is a no-op.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from leanforge_mcp.core.lean_lexer import _scan_code_mask

# Passed to Lean as -D flags by LeanClient.compile (trusted, never agent-set).
OPTIONS = {"autoTry.onSorry": "true"}

# How many alternative suggestions per goal are tried (one compile each).
MAX_PICKS = 3

_SORRY = re.compile(r"(?<![\w.])sorry(?![\w.'])")
_HEADER = re.compile(r"^[^\n]*?:(\d+):(\d+):\s*(?:info|warning):", re.IGNORECASE)
_APPLY = re.compile(r"^[ \t]*\[apply\][ \t]+(\S[^\n]*?)[ \t]*$", re.MULTILINE)
_TRY_THIS = re.compile(r"Try this:[ \t]*(?:\[apply\][ \t]*)?(\S[^\n]*?)[ \t]*$", re.MULTILINE)


@dataclass(frozen=True)
class Suggestion:
    line: int  # 1-based, as Lean reports it
    col: int  # 0-based codepoints, as Lean reports it
    tactics: tuple[str, ...]


@dataclass(frozen=True)
class SorryPos:
    offset: int
    line: int
    col: int
    term_position: bool  # `:= sorry` (needs `by`), as opposed to a tactic


def sorry_positions(source: str) -> list[SorryPos]:
    """Every `sorry` in real code (comments and strings masked out)."""
    is_code, _ = _scan_code_mask(source)
    masked = "".join(ch if is_code[i] else " " for i, ch in enumerate(source))
    out: list[SorryPos] = []
    for m in _SORRY.finditer(masked):
        off = m.start()
        line_start = masked.rfind("\n", 0, off) + 1
        before = masked[:off].rstrip()
        out.append(
            SorryPos(
                offset=off,
                line=masked.count("\n", 0, off) + 1,
                col=off - line_start,
                term_position=before.endswith(":="),
            )
        )
    return out


def parse_suggestions(diagnostics: list[str]) -> list[Suggestion]:
    """Suggestions per reported position, from Lean diagnostic blocks."""
    out: list[Suggestion] = []
    for block in diagnostics:
        if "Try th" not in block:
            continue
        head = _HEADER.match(block)
        if not head:
            continue
        tactics = _APPLY.findall(block) or _TRY_THIS.findall(block)
        # A suggestion that itself gives up is not a proof.
        tactics = [t for t in tactics if not _SORRY.search(t)]
        if tactics:
            out.append(Suggestion(int(head.group(1)), int(head.group(2)), tuple(dict.fromkeys(tactics))))
    return out


def apply_suggestions(source: str, suggestions: list[Suggestion], pick: int = 0) -> tuple[str, list[str]] | None:
    """Replace each `sorry` that has a suggestion with its `pick`-th tactic.

    A report is matched to the `sorry` on the same line (same column when
    several share a line); with a single `sorry` in the file any report is
    taken to be about it. Returns (new_source, tactics_used), or None when no
    `sorry` could be matched or `pick` is past every suggestion list.
    """
    positions = sorry_positions(source)
    if not positions or not suggestions:
        return None
    if pick > 0 and all(len(s.tactics) <= pick for s in suggestions):
        return None

    chosen: dict[int, str] = {}  # sorry offset -> tactic
    for s in suggestions:
        same_line = [p for p in positions if p.line == s.line]
        exact = [p for p in same_line if p.col == s.col]
        if exact:
            target = exact[0]
        elif len(same_line) == 1:
            target = same_line[0]
        elif len(positions) == 1:
            target = positions[0]
        else:
            continue
        chosen.setdefault(target.offset, s.tactics[min(pick, len(s.tactics) - 1)])
    if not chosen:
        return None

    used: list[str] = []
    result = source
    by_offset = {p.offset: p for p in positions}
    for off in sorted(chosen, reverse=True):  # back to front keeps offsets valid
        tactic = chosen[off]
        text = f"by {tactic}" if by_offset[off].term_position else tactic
        result = result[:off] + text + result[off + len("sorry") :]
        used.append(tactic)
    used.reverse()
    return result, used
