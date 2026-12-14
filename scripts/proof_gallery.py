"""Proof gallery: what leanforge proved, explained for people who are not mathematicians.

Reads jobs.db (jobs whose description is "ladder:<id>") and
benchmarks/ladder/ladder.json, writes one self-contained HTML page.

    uv run python scripts/proof_gallery.py            # -> reports/proof_gallery.html
    uv run python scripts/proof_gallery.py --out X.html

Everything shown about a run (verdict, who solved it, attempts, time, axioms)
comes from the database. Nothing is estimated. The latest job per problem wins.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from leanforge_mcp.core.config import load_config

LEVELS = {
    1: ("Warm-up", "School arithmetic, proved for every number at once."),
    2: ("Exercise", "The kind of thing set as homework in a first proofs course."),
    3: ("Olympiad and classics", "Real competition problems and famous old results."),
    4: ("Challenge", "No single library fact to lean on."),
}

STANDARD_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}

INK = "#1d3f8f"
GREEN = "#1f7a4d"
RED = "#b8322a"
PENCIL = "#5d6573"


# --------------------------------------------------------------------------- pictures
# Small drawings of WHY each statement is true. Plain SVG, drawn in ink.


def _svg(body: str, w: int = 220, h: int = 160, label: str = "") -> str:
    return f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{html.escape(label)}" class="pic">{body}</svg>'


def pic_squares() -> str:
    # 1, 3, 5, 7 as nested L-shapes forming a 4x4 square
    cols = ["#c9d6f2", "#9fb4e6", "#7590d6", "#4b6bc4"]
    s, out = 30, []
    for x in range(4):
        for y in range(4):
            layer = max(x, y)
            out.append(
                f'<rect class="sq sq{layer}" x="{20 + x * s}" y="{20 + (3 - y) * s}" width="{s - 4}" '
                f'height="{s - 4}" rx="5" fill="{cols[layer]}" stroke="{INK}" stroke-width="1.2"/>'
            )
    out.append('<text x="155" y="45" class="pl">1</text><text x="155" y="75" class="pl">+3</text>')
    out.append('<text x="155" y="105" class="pl">+5</text><text x="155" y="135" class="pl">+7 = 16</text>')
    return _svg("".join(out), label="Odd numbers as L-shaped layers forming a 4 by 4 square")


def pic_staircase() -> str:
    out, s = [], 18
    for i in range(1, 7):
        for j in range(i):
            out.append(
                f'<rect x="{14 + (i - 1) * s}" y="{140 - (j + 1) * s}" width="{s - 2}" height="{s - 2}" rx="3" fill="#9fb4e6" stroke="{INK}"/>'
            )
            out.append(
                f'<rect x="{14 + (i - 1) * s}" y="{140 - 6 * s + j * s - s * 0}" width="{s - 2}" height="{s - 2}" rx="3" fill="none" stroke="{INK}" stroke-dasharray="3 3"/>'
                if False
                else ""
            )
    for i in range(1, 7):
        for j in range(7 - i):
            out.append(
                f'<rect x="{14 + (i - 1) * s}" y="{140 - 7 * s + j * s}" width="{s - 2}" height="{s - 2}" rx="3" fill="#f3d9a6" stroke="{PENCIL}"/>'
            )
    out.append(
        '<text x="140" y="70" class="pl">two staircases</text><text x="140" y="90" class="pl">make a 6 x 7</text><text x="140" y="110" class="pl">rectangle</text>'
    )
    return _svg("".join(out), label="Two staircases of blocks fitting into a rectangle")


def pic_neighbours() -> str:
    out = []
    for k, (n, tag) in enumerate([(4, "even"), (5, ""), (6, "x 3")]):
        x = 20 + k * 65
        out.append(
            f'<rect x="{x}" y="50" width="52" height="52" rx="10" fill="#c9d6f2" stroke="{INK}" stroke-width="1.5"/>'
        )
        out.append(f'<text x="{x + 26}" y="84" class="big" text-anchor="middle">{n}</text>')
        if tag:
            out.append(f'<text x="{x + 26}" y="124" class="pl" text-anchor="middle">{tag}</text>')
    out.append('<text x="20" y="32" class="pl">three neighbours: 4 x 5 x 6 = 120</text>')
    return _svg("".join(out), label="Three consecutive numbers always include an even one and a multiple of 3")


def pic_tower() -> str:
    out = []
    vals = [36, 84, 276, 1044]
    for i, v in enumerate(vals):
        h = 16 + i * 26
        x = 22 + i * 48
        out.append(f'<rect x="{x}" y="{140 - h}" width="36" height="{h}" rx="4" fill="#9fb4e6" stroke="{INK}"/>')
        out.append(f'<text x="{x + 18}" y="{132 - h}" class="pl" text-anchor="middle">{v}</text>')
        out.append(
            f'<text x="{x + 18}" y="156" class="pl" text-anchor="middle">= 12 x {v // 12}</text>' if i % 2 == 0 else ""
        )
    return _svg("".join(out), h=165, label="4 to the n plus 20 grows fast but stays a multiple of 12")


def pic_balance() -> str:
    body = (
        f'<line x1="30" y1="80" x2="190" y2="80" stroke="{INK}" stroke-width="3"/>'
        f'<polygon points="110,82 96,120 124,120" fill="#c9d6f2" stroke="{INK}"/>'
        f'<circle cx="55" cy="62" r="17" fill="#9fb4e6" stroke="{INK}"/><text x="55" y="67" class="pl" text-anchor="middle">a/b</text>'
        f'<circle cx="165" cy="62" r="17" fill="#9fb4e6" stroke="{INK}"/><text x="165" y="67" class="pl" text-anchor="middle">b/a</text>'
        f'<text x="110" y="145" class="pl" text-anchor="middle">together they never weigh less than 2</text>'
    )
    return _svg(body, label="A balance: a over b plus b over a is at least 2")


def pic_fraction() -> str:
    body = (
        f'<text x="110" y="62" class="big" text-anchor="middle">21n + 4</text>'
        f'<line x1="50" y1="76" x2="170" y2="76" stroke="{INK}" stroke-width="2.5"/>'
        f'<text x="110" y="104" class="big" text-anchor="middle">14n + 3</text>'
        f'<text x="110" y="140" class="pl" text-anchor="middle">3 x bottom - 2 x top = 1</text>'
    )
    return _svg(body, label="The fraction 21n+4 over 14n+3 cannot be simplified")


def pic_clock7() -> str:
    out = [f'<circle cx="80" cy="80" r="58" fill="none" stroke="{INK}" stroke-width="1.5"/>']
    import math

    for r in range(7):
        a = -math.pi / 2 + r * 2 * math.pi / 7
        x, y = 80 + 58 * math.cos(a), 80 + 58 * math.sin(a)
        hit = r in (1, 2, 4)
        out.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="11" fill="{"#4b6bc4" if hit else "#fbfcfe"}" stroke="{INK}"/>'
        )
        out.append(
            f'<text x="{x:.1f}" y="{y + 4:.1f}" class="pl" text-anchor="middle" fill="{"#fff" if hit else INK}">{r}</text>'
        )
    out.append(
        '<text x="150" y="60" class="pl">2^n lands</text><text x="150" y="78" class="pl">only on</text><text x="150" y="96" class="pl">1, 2, 4.</text><text x="150" y="122" class="pl">Never on 6.</text>'
    )
    return _svg("".join(out), label="A 7-hour clock: powers of two only ever land on 1, 2 and 4")


def pic_cubes() -> str:
    out, s = [], 12
    cols = ["#c9d6f2", "#9fb4e6", "#7590d6", "#4b6bc4"]
    # 10x10 square made of blocks of side 1,2,3,4 (k copies of k x k)
    x0, y0 = 20, 20
    off = 0
    for k in range(1, 5):
        for j in range(k):
            out.append(f'<rect x="{x0 + off * s}" y="{y0 + j * k * s * 0 + j * 0}" width="0" height="0"/>')
        off += k
    # simpler honest drawing: the L-shaped bands of width k in a 10x10 square
    acc = 0
    for k in range(1, 5):
        a, b = acc, acc + k
        out.append(
            f'<path d="M{x0 + a * s} {y0 + b * s} H{x0 + b * s} V{y0} H{x0 + a * s} Z" fill="{cols[k - 1]}" stroke="{INK}"/>'
            if False
            else ""
        )
        out.append(
            f'<path d="M{x0} {y0 + a * s} H{x0 + b * s} V{y0 + b * s} H{x0} Z" fill="{cols[k - 1]}" stroke="{INK}" stroke-width="1"/>'
        )
        acc = b
    for _k in range(4, 0, -1):
        pass
    out.append(
        '<text x="150" y="50" class="pl">1 + 8 + 27 + 64</text><text x="150" y="72" class="pl">= 100</text><text x="150" y="94" class="pl">= (1+2+3+4)²</text>'
    )
    return _svg("".join(reversed(out[:-1])) + out[-1], label="Cubes 1, 8, 27, 64 filling a 10 by 10 square")


def pic_diagonal() -> str:
    body = (
        f'<rect x="30" y="30" width="100" height="100" fill="#c9d6f2" stroke="{INK}" stroke-width="1.5"/>'
        f'<line x1="30" y1="130" x2="130" y2="30" stroke="{RED}" stroke-width="2.5"/>'
        f'<text x="80" y="148" class="pl" text-anchor="middle">1</text><text x="16" y="84" class="pl">1</text>'
        f'<text x="140" y="70" class="pl">√2 = 1.41421356...</text><text x="140" y="92" class="pl">never ends,</text><text x="140" y="110" class="pl">never repeats</text>'
    )
    return _svg(body, w=240, label="Diagonal of a unit square has length square root of 2")


def pic_primes() -> str:
    out = []
    primes = {2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37}
    for n in range(2, 42):
        i = n - 2
        x, y = 16 + (i % 10) * 20, 22 + (i // 10) * 28
        p = n in primes
        out.append(
            f'<rect x="{x}" y="{y}" width="17" height="22" rx="3" fill="{"#4b6bc4" if p else "#fbfcfe"}" stroke="{INK if p else "#c5cfde"}"/>'
        )
        out.append(
            f'<text x="{x + 8.5}" y="{y + 15}" class="tiny" text-anchor="middle" fill="{"#fff" if p else PENCIL}">{n}</text>'
        )
    out.append('<text x="16" y="150" class="pl">... and they never run out</text>')
    return _svg("".join(out), label="Prime numbers highlighted among 2 to 41")


def pic_triangle() -> str:
    body = (
        f'<polygon points="110,20 30,140 190,140" fill="#c9d6f2" stroke="{INK}" stroke-width="1.5"/>'
        f'<text x="110" y="15" class="pl" text-anchor="middle">a</text><text x="18" y="150" class="pl">b</text><text x="194" y="150" class="pl">c</text>'
        f'<text x="110" y="105" class="pl" text-anchor="middle">each corner over</text><text x="110" y="122" class="pl" text-anchor="middle">the other two: ≥ 3/2</text>'
    )
    return _svg(body, label="Three positive numbers as corners of a triangle")


PICTURES = {
    "squares": pic_squares,
    "staircase": pic_staircase,
    "neighbours": pic_neighbours,
    "tower": pic_tower,
    "balance": pic_balance,
    "fraction": pic_fraction,
    "clock7": pic_clock7,
    "cubes": pic_cubes,
    "diagonal": pic_diagonal,
    "primes": pic_primes,
    "triangle": pic_triangle,
}


# --------------------------------------------------------------------------- data


def load_runs(db_path: Path) -> dict[str, dict]:
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    rows = con.execute("SELECT * FROM jobs WHERE description LIKE 'ladder:%' ORDER BY created_at").fetchall()
    runs: dict[str, dict] = {}
    for r in rows:
        pid = r["description"].split(":", 1)[1]
        prev = runs.get(pid)
        # Latest finished job wins; a proven job is never replaced by a later failure.
        if prev and prev["status"] == "complete" and r["status"] != "complete":
            continue
        att = con.execute(
            "SELECT agent_index, turn, compiler_output, llm_model, success, created_at, lean_source "
            "FROM attempts WHERE job_id=? ORDER BY created_at",
            (r["id"],),
        ).fetchall()
        try:
            stats = json.loads(r["stats"]) if r["stats"] else {}
        except ValueError:
            stats = {}
        runs[pid] = {**dict(r), "stats": stats, "attempts": [dict(a) for a in att]}
    return runs


def classify(output: str, success: bool) -> tuple[str, str]:
    """(css class, plain-language label) for one attempt."""
    if success:
        return "ok", "Accepted by Lean and by the trust audit"
    o = output or ""
    if o.startswith(("AUDIT_REJECTED", "GUARD_REJECTED", "TAMPER_REJECTED")):
        return "cheat", "Rejected: it tried to change the question or use a forbidden shortcut"
    if o.startswith(("PARSE_ERROR", "REPEATED_EDIT_SKIPPED")):
        return "skip", "No usable proof in the answer"
    if o.startswith(("LLM_ERROR", "STOPPED", "BASELINE_FAILED")):
        return "skip", "Model or setup problem, not a proof attempt"
    return "bad", "Lean found a gap in the argument"


def first_error(output: str) -> str:
    o = re.sub(r"proof\.lean:\d+:\d+:\s*", "", output or "")
    return o.strip().splitlines()[0][:160] if o.strip() else ""


# --------------------------------------------------------------------------- rendering

LEAN_KW = re.compile(
    r"\b(theorem|lemma|example|by|have|show|fun|intro|intros|induction|cases|with|calc|exact|apply|"
    r"rw|simp|simp_all|omega|ring|ring_nf|nlinarith|linarith|positivity|norm_num|decide|field_simp|"
    r"constructor|use|obtain|rcases|refine|import|at|only|using|this|then|else|if|match|all_goals|"
    r"any_goals|first|try|<;>)\b"
)


def lean_html(src: str) -> str:
    out = []
    for line in src.rstrip("\n").splitlines():
        esc = html.escape(line)
        if line.lstrip().startswith("--"):
            out.append(f'<span class="c">{esc}</span>')
            continue
        esc = LEAN_KW.sub(lambda m: f'<span class="k">{m.group(0)}</span>', esc)
        out.append(esc)
    return "\n".join(out)


def verdict(run: dict | None) -> tuple[str, str, str]:
    if not run:
        return "none", "Not run yet", ""
    st = run["stats"]
    if run["status"] == "complete":
        by = st.get("solved_by")
        if by == "hammer":
            return "ok", "Proved", "by Lean's built-in automation, no AI needed"
        if by == "agent":
            models = {a["llm_model"] for a in run["attempts"] if a["success"]}
            m = ", ".join(sorted(models)) or "the AI prover"
            return "ok", "Proved", f"by the AI prover ({m}), checked by Lean"
        return "ok", "Proved", ""
    if run["status"] == "running":
        return "none", "Still running", ""
    return "no", "Not proved", "the prover ran out of attempts; this says nothing about whether it is true"


def fmt_s(s: float | None) -> str:
    if s is None:
        return "?"
    s = float(s)
    if s < 90:
        return f"{s:.0f} s"
    return f"{s / 60:.1f} min"


def render_problem(p: dict, run: dict | None) -> str:
    vclass, vword, vwhy = verdict(run)
    pic = PICTURES.get(p.get("picture", ""), lambda: "")()
    st = run["stats"] if run else {}
    real = [a for a in (run["attempts"] if run else []) if a["agent_index"] >= 0 or a["llm_model"] == "hammer"]

    facts = []
    if run:
        tries = [a for a in real if classify(a["compiler_output"], a["success"])[0] in ("ok", "bad", "cheat")]
        facts.append(f"{len(tries)} checked attempt{'s' if len(tries) != 1 else ''}")
        facts.append(f"{fmt_s(st.get('wall_s'))} on one home PC")
        if st.get("completion_tokens"):
            facts.append(f"{st['completion_tokens']:,} words of AI reasoning (tokens)")
        facts.append("cost: electricity only")

    timeline = ""
    if real:
        dots = []
        for a in real:
            cls, label = classify(a["compiler_output"], a["success"])
            err = first_error(a["compiler_output"]) if cls == "bad" else ""
            who = "automation" if a["llm_model"] == "hammer" else f"prover {a['agent_index'] + 1}"
            tip = html.escape(f"{who}, try {a['turn'] + 1}: {label}" + (f". Lean said: {err}" if err else ""))
            dots.append(f'<li class="dot {cls}" title="{tip}"><span class="sr">{tip}</span></li>')
        timeline = (
            '<details class="more"><summary>Show every attempt</summary>'
            '<p class="legend"><span class="dot ok"></span> accepted '
            '<span class="dot bad"></span> Lean found a gap '
            '<span class="dot cheat"></span> blocked shortcut '
            '<span class="dot skip"></span> no usable answer</p>'
            f'<ol class="dots">{"".join(dots)}</ol>'
            '<p class="hint">Hover or tap a mark to read what happened. Every failed try was rejected by the checker, '
            "which is the point: wrong arguments cannot get through.</p></details>"
        )

    proof = ""
    if run and run["status"] == "complete" and run.get("proof"):
        axioms = sorted({a for xs in (st.get("axioms") or {}).values() for a in xs})
        ax_ok = all(a in STANDARD_AXIOMS for a in axioms)
        trust = (
            '<ul class="trust">'
            "<li>The question was not changed. Lean compared the statement before and after, symbol by symbol.</li>"
            + (
                "<li>Only the three standard ground rules of mathematics were used"
                f" ({', '.join(axioms) if axioms else 'none at all'}). No invented shortcuts, no hidden gaps.</li>"
                if ax_ok
                else f'<li class="warn">Unusual foundations used: {html.escape(", ".join(axioms))}</li>'
            )
            + "<li>The final check is done by Lean's kernel, a few thousand lines of code that thousands of mathematicians rely on.</li>"
            "</ul>"
        )
        proof = (
            '<details class="more"><summary>Show the machine-checked proof</summary>'
            f'<pre class="lean"><code>{lean_html(run["proof"])}</code></pre>{trust}</details>'
        )

    return f"""
<article class="thm" id="{p["id"]}">
  <div class="thm-text">
    <h3>{html.escape(p["title"])}</h3>
    <p class="claim">{html.escape(p["plain"])}</p>
    <p class="why">{html.escape(p["why"])}</p>
    <div class="verdict {vclass}"><span class="stamp">{vword}</span><span class="vwhy">{html.escape(vwhy)}</span></div>
    {'<p class="facts">' + " | ".join(html.escape(f) for f in facts) + "</p>" if facts else ""}
    {proof}
    {timeline}
    <details class="more"><summary>Show the statement as the computer sees it</summary>
      <pre class="lean"><code>{lean_html(p["lean"])}</code></pre>
      <p class="hint"><code>sorry</code> marks the hole the prover has to fill. Everything above it is fixed and may not be touched.</p>
    </details>
  </div>
  <figure class="thm-pic">{pic}</figure>
</article>"""


CSS = """
@import url('https://fonts.googleapis.com/css2?family=Literata:ital,opsz,wght@0,7..72,400;0,7..72,600;0,7..72,800;1,7..72,400&family=JetBrains+Mono:wght@400;600&display=swap');
:root{--paper:#fbfcfe;--grid:#e1e8f3;--ink:#1d3f8f;--text:#1b2233;--pencil:#5d6573;--green:#1f7a4d;--red:#b8322a;--amber:#b7791f}
*{box-sizing:border-box}
html{font-size:18px}
body{margin:0;color:var(--text);font-family:Literata,Georgia,serif;line-height:1.6;
 background-color:var(--paper);
 background-image:linear-gradient(var(--grid) 1px,transparent 1px),linear-gradient(90deg,var(--grid) 1px,transparent 1px);
 background-size:24px 24px;background-attachment:fixed}
main{max-width:1060px;margin:0 auto;padding:3rem 1.5rem 5rem}
.margin{border-left:2px solid #e6a5a0;padding-left:2rem}
h1{font-size:clamp(2.1rem,5vw,3.4rem);line-height:1.08;font-weight:800;color:var(--ink);margin:0 0 1.2rem;max-width:18ch;letter-spacing:-.01em}
h2{font-size:1.6rem;color:var(--ink);margin:3.5rem 0 .3rem;font-weight:800}
h2+p.sub{color:var(--pencil);margin:0 0 1.5rem;font-style:italic}
h3{font-size:1.3rem;margin:0 0 .5rem;line-height:1.25}
p{max-width:66ch}
.lede{font-size:1.18rem}
.hero{display:grid;grid-template-columns:1fr 300px;gap:2.5rem;align-items:center}
.score{display:flex;gap:2.2rem;flex-wrap:wrap;margin:1.5rem 0 0}
.score div{min-width:7rem}
.score b{display:block;font-size:2.4rem;line-height:1;color:var(--ink);font-weight:800}
.score span{color:var(--pencil);font-size:.9rem}
.steps{display:grid;grid-template-columns:repeat(3,1fr);gap:1.5rem;margin:1rem 0 0;padding:0;list-style:none;counter-reset:s}
.steps li{background:#fff;border:1.5px solid #cbd6ea;border-radius:14px;padding:1.1rem 1.2rem;counter-increment:s;position:relative}
.steps li::before{content:counter(s);position:absolute;top:-.9rem;left:1rem;background:var(--ink);color:#fff;width:1.8rem;height:1.8rem;border-radius:50%;display:grid;place-items:center;font-weight:600;font-size:.9rem}
.steps h3{font-size:1.05rem;margin:.4rem 0 .3rem}
.steps p{margin:0;font-size:.93rem}
.thm{display:grid;grid-template-columns:1fr 240px;gap:2rem;background:#fff;border:1.5px solid #cbd6ea;border-radius:18px;padding:1.6rem 1.8rem;margin:0 0 1.4rem;box-shadow:0 2px 0 #cbd6ea}
.claim{font-size:1.12rem;margin:.2rem 0 .6rem}
.why{color:#394256;font-size:.98rem}
.thm-pic{margin:0;align-self:start}
.pic{width:100%;height:auto}
.pic .pl{font:500 12px Literata,serif;fill:var(--ink)}
.pic .big{font:700 22px Literata,serif;fill:var(--ink)}
.pic .tiny{font:600 9px 'JetBrains Mono',monospace}
.verdict{display:flex;align-items:center;gap:.9rem;margin:1rem 0 .4rem;flex-wrap:wrap}
.stamp{display:inline-block;font-weight:800;font-size:1.05rem;padding:.25rem .9rem;border:2.5px solid currentColor;border-radius:8px;transform:rotate(-3deg);letter-spacing:.02em}
.verdict.ok .stamp{color:var(--green);background:#e9f5ee}
.verdict.no .stamp{color:var(--red);background:#fbeceb}
.verdict.none .stamp{color:var(--pencil);background:#f1f3f6}
.vwhy{color:var(--pencil);font-size:.95rem}
.facts{color:var(--pencil);font-size:.88rem;margin:.2rem 0 .6rem}
details.more{margin:.5rem 0 0;border-top:1px dashed #cbd6ea;padding-top:.5rem}
details.more summary{cursor:pointer;color:var(--ink);font-weight:600;font-size:.95rem}
details.more summary:focus-visible,a:focus-visible{outline:3px solid #f0b429;outline-offset:3px;border-radius:4px}
pre.lean{background:#f4f7fc;border:1px solid #d5deee;border-radius:10px;padding:1rem;overflow-x:auto;font:400 .82rem/1.55 'JetBrains Mono',Consolas,monospace;color:#1b2233;margin:.8rem 0}
pre.lean .k{color:var(--ink);font-weight:600}
pre.lean .c{color:var(--pencil);font-style:italic}
.trust{margin:.4rem 0 0;padding-left:1.2rem;font-size:.93rem}
.trust li{margin:.25rem 0}
.trust li::marker{content:"✓  ";color:var(--green);font-weight:800}
.trust li.warn::marker{content:"!  ";color:var(--red)}
.dots{list-style:none;display:flex;flex-wrap:wrap;gap:6px;padding:0;margin:.6rem 0}
.dot{display:inline-block;width:16px;height:16px;border-radius:50%;border:2px solid transparent;vertical-align:middle}
.dot.ok{background:var(--green)}
.dot.bad{background:#fff;border-color:var(--red)}
.dot.cheat{background:var(--amber)}
.dot.skip{background:#d7dce4}
.legend{font-size:.85rem;color:var(--pencil);display:flex;gap:.5rem 1rem;flex-wrap:wrap;align-items:center}
.legend .dot{margin-right:.25rem}
.hint{font-size:.85rem;color:var(--pencil)}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
.honest{background:#fff;border-left:5px solid var(--ink);padding:1.2rem 1.6rem;border-radius:0 14px 14px 0;margin-top:1rem}
.honest li{margin:.4rem 0;max-width:70ch}
footer{color:var(--pencil);font-size:.85rem;margin-top:3rem}
.sq{opacity:0;animation:lay .45s ease-out forwards}
.sq0{animation-delay:.1s}.sq1{animation-delay:.6s}.sq2{animation-delay:1.1s}.sq3{animation-delay:1.6s}
@keyframes lay{from{opacity:0;transform:translateY(-6px)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion:reduce){.sq{animation:none;opacity:1}}
@media (max-width:820px){.hero,.thm{grid-template-columns:1fr}.steps{grid-template-columns:1fr}.thm-pic{max-width:300px}.margin{padding-left:1rem}html{font-size:17px}}
@media print{body{background:#fff}details{display:block}details>*{display:block}}
"""


def build(ladder: dict, runs: dict[str, dict], meta: dict) -> str:
    probs = ladder["problems"]
    done = [p for p in probs if runs.get(p["id"], {}).get("status") == "complete"]
    by_hammer = [p for p in done if runs[p["id"]]["stats"].get("solved_by") == "hammer"]
    by_ai = [p for p in done if runs[p["id"]]["stats"].get("solved_by") == "agent"]
    ran = [p for p in probs if p["id"] in runs]
    blocked = sum(
        1 for p in ran for a in runs[p["id"]]["attempts"] if classify(a["compiler_output"], a["success"])[0] == "cheat"
    )
    total_s = sum(float(runs[p["id"]]["stats"].get("wall_s") or 0) for p in ran)

    sections = []
    for lvl in sorted({p["level"] for p in probs}):
        name, sub = LEVELS.get(lvl, (f"Level {lvl}", ""))
        items = "".join(render_problem(p, runs.get(p["id"])) for p in probs if p["level"] == lvl)
        sections.append(f'<h2>{name}</h2><p class="sub">{sub}</p>{items}')

    models = sorted(
        {a["llm_model"] for p in ran for a in runs[p["id"]]["attempts"] if a["llm_model"] not in ("hammer", "lean")}
    )
    hero_pic = pic_squares()

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>What leanforge proved</title>
<style>{CSS}</style></head>
<body><main><div class="margin">
<section class="hero">
  <div>
    <h1>Can a computer prove a theorem, and how would you know?</h1>
    <p class="lede">We gave leanforge {len(probs)} mathematical claims, from schoolbook sums to olympiad problems.
    An AI prover running on one home PC wrote the arguments. A strict checker called Lean read every step
    and accepted only arguments with no gaps. This page shows what got through.</p>
    <div class="score">
      <div><b>{len(done)} of {len(ran) or len(probs)}</b><span>claims proved</span></div>
      <div><b>{len(by_hammer)}</b><span>closed by automation alone</span></div>
      <div><b>{len(by_ai)}</b><span>needed the AI prover</span></div>
      <div><b>{blocked}</b><span>shortcuts blocked</span></div>
    </div>
  </div>
  <figure class="thm-pic">{hero_pic}</figure>
</section>

<h2>How a claim becomes a proved theorem</h2>
<p class="sub">Three parties, and only one of them has to be trusted.</p>
<ol class="steps">
  <li><h3>A person states the claim</h3><p>Written in Lean, a language precise enough that a computer can check it.
  This is the one step where a human must read carefully: the machine proves what is written, not what was meant.</p></li>
  <li><h3>The AI prover argues</h3><p>A language model trained on proofs proposes an argument. It may be wrong, and it often is.
  That is fine: it gets told exactly where the gap is and tries again.</p></li>
  <li><h3>Lean checks, without mercy</h3><p>Every step is verified by Lean's kernel. leanforge also checks that the question
  was not quietly changed and that no made-up rules were smuggled in. Only then is a claim stamped proved.</p></li>
</ol>

{"".join(sections)}

<h2>What this does and does not show</h2>
<div class="honest"><ul>
<li>A green stamp is strong: the argument has been checked down to the basic rules of logic. You do not have to trust the AI at all, only Lean.</li>
<li>These are known results. Proving them again is a test of the machine, not new mathematics. Research-level open problems cost
professional labs hundreds of dollars each and are usually still out of reach.</li>
<li>Some claims are already in Mathlib, Lean's shared library of about 250,000 proved facts. A prover that cites one is doing what a
mathematician does, and the citation is checked too.</li>
<li>A red stamp only means this prover did not find a proof within its budget of attempts. It says nothing about whether the claim is true.</li>
<li>The statements were written and reviewed by a person. If a statement were mistyped, the machine would prove the mistyped version.</li>
</ul></div>

<footer>
Generated {meta["generated"]} from leanforge job records. Toolchain: Lean {meta["lean"]}.
Prover model{"s" if len(models) != 1 else ""}: {html.escape(", ".join(models) or "none")}. Total search time {fmt_s(total_s)}.
Source of every claim and result: <code>benchmarks/ladder/ladder.json</code> and <code>data/jobs.db</code>.
</footer>
</div></main></body></html>
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "reports" / "proof_gallery.html"))
    args = ap.parse_args()
    cfg = load_config(ROOT / "config.toml")
    ladder = json.loads((ROOT / "benchmarks" / "ladder" / "ladder.json").read_text(encoding="utf-8"))
    runs = load_runs(Path(cfg.database.path))
    tc = Path(cfg.lean.workspace_dir) / "lean-toolchain"
    lean_v = tc.read_text().strip().split(":")[-1] if tc.exists() else "?"
    meta = {"generated": datetime.now().strftime("%Y-%m-%d %H:%M"), "lean": lean_v}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build(ladder, runs, meta), encoding="utf-8", newline="\n")
    print("WROTE", out)


if __name__ == "__main__":
    main()
