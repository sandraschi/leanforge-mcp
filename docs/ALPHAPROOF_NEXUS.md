# AlphaProof Nexus: the paper behind this server

Rewritten 2026-11-16 from the full text of the paper. The previous version of this
file was written without the paper open and contained an invented results table,
a wrong agent taxonomy and a wrong model. See `docs/DEEP_ANALYSIS_2026-11-11.md`,
chapter 3, for the list of what was wrong.

Source: Tsoukalas, Kovsharov, Shirobokov et al. (Google DeepMind),
"Advancing Mathematics Research with AI-Driven Formal Proof Search",
[arXiv:2605.22763](https://arxiv.org/abs/2605.22763), May 2026 (v2 June 2026).
"AlphaProof Nexus" is the name of the framework, not the title of the paper.

## Input

A Lean file (the paper calls it a proof sketch): the target theorem with `sorry`
for its proof, plus the definitions and imports it needs. The user marks which
regions the agent may change. Inside `EVOLVE-BLOCK` markers the agent may add
helper lemmas, definitions and proof steps. `EVOLVE-VALUE` markers enclose
expressions whose value the agent may choose.

## The four agents

| Agent | What it is |
|---|---|
| A (basic) | N independent prover subagents with no shared state. The first proof ends the run |
| B | A, plus AlphaProof as a tool that returns a proof, a disproof or a failure for a subgoal |
| C | A, plus an evolutionary layer: a shared population of sketches, rated by cheap LLM raters into Elo scores |
| D (full) | B and C together. Used for the large runs |

Parallel subagents are already part of Agent A. There is no self-critique agent
and no tactic-tree-search agent in the paper.

## Agent A, the one this server follows

Each subagent runs a sequence of episodes. One episode is a multi-turn session
with a frontier model (Gemini 3.1 Pro) that reasons step by step and edits the
sketch with a search-and-replace tool. The file is compiled after each edit and
the compiler output goes back into the same session. At the end of an episode:

- the sketch is validated (SafeVerify): it must still state the original
  theorem, and exploits such as injected axioms are rejected;
- valid and free of `sorry`: the proof is returned;
- `sorry` remains: the subagent writes a comment into the sketch with what it
  learned, and the next episode starts from that sketch with a fresh context;
- validation fails: the subagent goes back to the previous sketch.

Compilation and validation ran in isolated Docker sandboxes with Lean 4.27.

## Results that matter here

- Agent D attempted 353 formalised Erdős problems and solved 9, at a few hundred
  USD per solved problem. It proved 44 of 492 autoformalised OEIS conjectures.
- Run afterwards on those 9 problems, Agent A solved all 9 as well, at higher
  cost on the harder ones. D was 2x to 5x cheaper on two problems and about half
  as cost-efficient on the others.
- Agent A on smaller models solved none of the 9. The model matters more than
  the scaffolding.
- Observed failure modes: pushing the whole difficulty into one `sorry` in a
  helper lemma that restates the target, and citing invented "known results".
- The agents exposed misformalised statements. For generated statements the
  authors required small test lemmas first, and experts checked every solved
  statement by hand.

The paper reports no MiniF2F or PutnamBench numbers.

## Where this server stands against Agent A (2026-11-16)

| Part of Agent A | leanforge |
|---|---|
| N independent subagents, first proof wins | Yes |
| Search-and-replace edits, compile after each | Yes, one edit per model call |
| Validation of every candidate | Yes since 2026-11-16: lexical guard plus Lean-side audit of statements, definitions and axioms (`core/audit.py`), failed edits are discarded |
| Sandbox | No. Compiles run on the host. The lexical guard blocks compile-time code, but this is not isolation |
| Multi-turn episodes with step-by-step reasoning | No. Each turn is a separate, stateless call |
| Lessons-learned comment between episodes | No. A rolling list of failed strategies in the prompt, lost when the subagent ends |
| EVOLVE markers | No. Everything except original statements and definitions is editable |
| Frontier model throughout | No. Tiered: local model first, escalation capped at tier 2 by default |

Not in the paper and specific to leanforge: a zero-token pass that asks Lean's own
`try?` for a proof of every `sorry` before any model is called (`core/hammer.py`),
a per-job cost cap, and re-checking with independent verified kernels (`verify_proof`).

## Further reading

- The proofs: https://github.com/google-deepmind/alphaproof-nexus-results
- `docs/DEEP_ANALYSIS_2026-11-11.md`: grounding, later literature, gap register
- `docs/VERIFIED_KERNELS.md`: why a second and third proof checker
