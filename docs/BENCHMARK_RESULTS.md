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
| 2026-11-21 | Ladder, 11 problems (`benchmarks/ladder/ladder.json`) | Goedel-Prover-V2-8B Q8 (`goedel8`), Ollama, `whole` mode, 2 agents x 8 turns, Lean 4.35 | 7 / 11 | 0 | 78 | $0 (local) | Raw data: `benchmarks/ladder/results-20261121-1422-goedel8.json` |

### Ladder run 2026-11-21 per problem

Every proved job passed the acceptance audit (statement unchanged, standard
axioms only; checked in `jobs.stats`, 2026-12-16). Four of the seven proofs need
only `propext` and `Quot.sound`, the other three also `Classical.choice`. Wall time includes the baseline and hammer compiles (25 to 45 s
each) and runs on one machine (RTX 4090, 64 GB RAM).

| Problem | Level | Result | LLM calls | Output tokens | Wall time |
|---|---|---|---|---|---|
| `gauss_sum` | warm-up | proved | 2 | 3,044 | 181 s |
| `sum_odd` | warm-up | not proved (budget) | 16 | 41,636 | 632 s |
| `six_dvd_cube_sub` | exercise | proved | 2 | 2,614 | 170 s |
| `twelve_dvd` | exercise | proved | 2 | 3,006 | 191 s |
| `add_recip_ge_two` | exercise | not proved (budget) | 16 | 31,319 | 477 s |
| `imo_1959_p1` | olympiad | proved | 2 | 2,829 | 170 s |
| `imo_1964_p1_b` | olympiad | proved | 2 | 3,264 | 332 s |
| `nicomachus` | classic | not proved (budget) | 16 | 36,389 | 677 s |
| `sqrt_two_irrational` | classic | proved | 2 | 1,558 | 216 s |
| `primes_infinite` | classic | proved | 2 | 1,659 | 206 s |
| `nesbitt` | challenge | not proved (budget) | 16 | 58,001 | 903 s |

Observations (attempts inspected 2026-12-16):

- Every success came on the first or second call; every failure used the full
  budget. With 8 turns the run separates "knows it" from "does not", not
  "almost had it".
- `sum_odd`, the easiest problem, failed on syntax, not mathematics. The model
  writes big operators as `∑ i in s, f i`, the form current Mathlib has
  removed in favour of `∑ i ∈ s, f i`; Lean answers `unexpected token 'in'`,
  and the model repeated the old form in every attempt. Its training data
  predates the change. A deterministic rewrite of `∑ x in s,` / `∏ x in s,` to
  the `∈` form before compiling would remove this class of failure.
- The hammer pass closed nothing, and exposed a bug: for every problem
  `try?` proposed `exact _root_.<the theorem itself> ...`, a circular citation.
  It was never accepted as a proof (the compiler and audit reject it), but it
  was recorded as "partial" progress and the file containing it was handed to
  the agents as their starting point instead of the original statement. The
  hammer must drop suggestions that cite the declaration being proved.

Next comparison: the same ladder on tier 2 (`deepseek-flash`, V4.1-Flash-1214)
with the same budget, to put the free local prover and the cheapest cloud
model side by side.

## Novel results

None.
