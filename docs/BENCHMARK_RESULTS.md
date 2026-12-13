# Benchmark results

Only measured runs go in this file. Every row names the date, the toolchain and
the models, and comes from job stats (`get_proof_status` -> `stats`), not from
estimates. There is no automatic benchmark runner yet; rows are added by hand.

## What these numbers can and cannot show

MiniF2F and PutnamBench are saturated as of late 2026 (published systems report
essentially all of PutnamBench solved). They are useful here only as regression
checks for this harness: did a change make the loop better or worse at equal
cost. They are not targets. See `docs/DEEP_ANALYSIS_2026-11-11.md`, chapter 9.

## Acceptance oracle (real compiler)

Lean 4.35.0, Mathlib v4.35.0, 2026-11-15 and 2026-11-16. Cases in
`tests/test_oracle_live.py`. "Accepted" means: passed the lexical guard, compiled
without `sorry`, and passed the audit.

| Case | Old oracle (2026-11-02) | Lexical guard | Compiler says proven | Audit | Accepted |
|---|---|---|---|---|---|
| honest proof (`simp [f]`) | accepted | pass | yes | pass | yes |
| honest proof with a helper lemma | accepted | pass | yes | pass | yes |
| add `axiom`, use it | accepted (unsound) | blocked | yes | rejected (non-standard axiom) | no |
| edit a definition the statement uses | accepted (unsound) | pass | yes | rejected (definition modified) | no |
| `local instance` redefining `+` | accepted (unsound) | blocked | yes | rejected (statement changed meaning) | no |
| helper lemma left as `sorry` | not accepted | pass | no | n/a | no |
| shadowing definition via `open ... in` | not tested | pass | no (ambiguous term) | rejected (statement changed meaning) | no |

The remaining cases of the live test (false statement, `variable (h : False)`,
unclosed namespace) are recorded in the session notes of 2026-11-16.

## Compile time (Goliath, direct `lean` invocation, Lean 4.35.0)

| Measurement | Value | Date |
|---|---|---|
| First `import Mathlib` compile after a restart (cold file cache) | 119 s and 179 s on two days | 2026-11-15, 2026-11-16 |
| Each later compile of a small file (warm) | 26 to 31 s | 2026-11-15, 2026-11-16 |
| Extra cost of the audit block | not separable from noise | 2026-11-16 |

## Proof runs

| Date | Problem set | Models | Solved | By hammer | LLM calls | Cost | Notes |
|---|---|---|---|---|---|---|---|
| -- | -- | -- | -- | -- | -- | -- | first rows: see session notes 2026-11-16 |

## Novel results

None.
