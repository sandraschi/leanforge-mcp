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
| 2026-12-22 | Same ladder, commit `f424b36` | Same model and budget | 9 / 11 | 0 | 57 | $0 (local) | Raw data: `benchmarks/ladder/results-20261222-1416-goedel8.json` |
| 2026-12-23 | Same ladder, commit `1b19e1d` | Same model and budget | 8 / 11, plus 1 on a rerun | 0 | 55 (+5 in the rerun) | $0 (local) | One problem was invalid in the full run, see below. Raw data: `results-20261223-0038-goedel8.json`, rerun `results-20261223-0101-goedel8.json` |
| 2026-12-24 | Same ladder, commit `77cc2e8` | Same model and budget | 11 / 11 | 0 | 23 | $0 (local) | Raw data: `benchmarks/ladder/results-20261224-0606-goedel8.json` |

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

### Ladder run 2026-12-22 compared with 2026-11-21

Run after two fixes: old big-operator syntax is rewritten, and self-citing hammer
suggestions are dropped. Every proved job passed the acceptance audit. One run per
version, so a difference of one problem can be chance. Wall times (91 min in
total) are not comparable: Goliath was also compiling and testing proofcraft.

| Problem | Level | 2026-11-21 | 2026-12-22 | Calls before | Calls now | Output tokens now |
|---|---|---|---|---|---|---|
| `sum_odd` | warm-up | not proved | proved | 16 | 2 | 2,097 |
| `gauss_sum` | warm-up | proved | proved | 2 | 2 | 3,500 |
| `six_dvd_cube_sub` | exercise | proved | proved | 2 | 2 | 2,179 |
| `twelve_dvd` | exercise | proved | proved | 2 | 2 | 3,332 |
| `add_recip_ge_two` | exercise | not proved | proved | 16 | 9 | 10,178 |
| `imo_1959_p1` | olympiad | proved | proved | 2 | 2 | 3,001 |
| `imo_1964_p1_b` | olympiad | proved | proved | 2 | 2 | 4,362 |
| `nicomachus` | classic | not proved | not proved | 16 | 16 | 94,315 |
| `sqrt_two_irrational` | classic | proved | proved | 2 | 2 | 10,610 |
| `primes_infinite` | classic | proved | proved | 2 | 2 | 3,092 |
| `nesbitt` | challenge | not proved | not proved | 16 | 16 | 64,478 |

Observations:

- `sum_odd` is a direct result of the rewrite: 16 of 16 stored attempts used the
  removed syntax in November, none now, and the first compiled attempt was accepted.
- `add_recip_ge_two` is partly luck. The model hit the same error as in November
  (unknown identifier `le_div_iff`) and found a proof without that lemma on call 9.
- `nicomachus` no longer fails on syntax. It now fails with unsolved goals and
  `omega` errors, so the 8B model does not find the argument within the budget.
- `nesbitt` fails exactly as before: 9 of 16 attempts use `div_le_div_iff`, which
  this Mathlib no longer has. `le_div_iff` is gone too (only versions inside other
  namespaces remain). Current names: `le_div_iff₀`, `div_le_div_iff₀`. Telling the model the current name, or
  rewriting it, is the next deterministic fix to try.
- The hammer proposed no circular suggestions any more, and still closed nothing.

### Ladder run 2026-12-23 compared with 2026-12-22

Run after removed lemma names are rewritten to their current ones. The set of
proved problems is the same as on 2026-12-22, so the change did not raise the score.

| Problem | 2026-12-22 | 2026-12-23 | Calls before | Calls now |
|---|---|---|---|---|
| `sum_odd` | proved | proved | 2 | 7 |
| `gauss_sum` | proved | proved | 2 | 2 |
| `six_dvd_cube_sub` | proved | proved | 2 | 2 |
| `twelve_dvd` | proved | proved | 2 | 2 |
| `add_recip_ge_two` | proved | invalid (file read error), rerun: proved | 9 | 5 |
| `imo_1959_p1` | proved | proved | 2 | 4 |
| `imo_1964_p1_b` | proved | proved | 2 | 2 |
| `nicomachus` | not proved | not proved | 16 | 16 |
| `sqrt_two_irrational` | proved | proved | 2 | 2 |
| `primes_infinite` | proved | proved | 2 | 2 |
| `nesbitt` | not proved | not proved | 16 | 16 |

Observations:

- Between 00:16 and 00:32 local time Lean could not read some Mathlib files
  ("failed to read file ... .olean.private"), a different file each time. Cause
  unknown; the files read fine later. It cost `add_recip_ge_two` its whole run
  (stopped before the first LLM call) and seven attempts on `sum_odd`,
  `six_dvd_cube_sub` and `imo_1959_p1`. leanforge reported it as "The submitted
  file does not compile", which is wrong: such errors should be retried.
- No attempt failed on an unknown lemma name any more (29 in the two runs before).
- `nesbitt` and `add_recip_ge_two` now fail one step later: `rw [div_le_div_iff₀ ...]`
  finds no fraction, because `field_simp` in this Mathlib has already cleared it.
  12 of 16 `nesbitt` attempts end there.
- Checked by hand, not a ladder result: one of the model's `nesbitt` proofs compiles
  without errors when that single `rw` line is deleted.
- `nicomachus` fails on the mathematics as before.

### Ladder run 2026-12-24: all 11, and all four runs side by side

Run after superfluous `rw` steps are dropped and unreadable library files retried.
All 11 proofs passed the acceptance audit with standard axioms only. Proved? (LLM calls):

| Problem | 2026-11-21 | 2026-12-22 | 2026-12-23 | 2026-12-24 |
|---|---|---|---|---|
| `sum_odd` | no (16) | yes (2) | yes (7) | yes (2) |
| `gauss_sum` | yes (2) | yes (2) | yes (2) | yes (2) |
| `six_dvd_cube_sub` | yes (2) | yes (2) | yes (2) | yes (2) |
| `twelve_dvd` | yes (2) | yes (2) | yes (2) | yes (2) |
| `add_recip_ge_two` | no (16) | yes (9) | yes (5), rerun | yes (2) |
| `imo_1959_p1` | yes (2) | yes (2) | yes (4) | yes (2) |
| `imo_1964_p1_b` | yes (2) | yes (2) | yes (2) | yes (2) |
| `nicomachus` | no (16) | no (16) | no (16) | yes (3) |
| `sqrt_two_irrational` | yes (2) | yes (2) | yes (2) | yes (2) |
| `primes_infinite` | yes (2) | yes (2) | yes (2) | yes (2) |
| `nesbitt` | no (16) | no (16) | no (16) | yes (2) |

How much of this is the software, and how much is chance:

- `nesbitt` was proved on its first candidate. Every earlier candidate had an obsolete
  `rw` after `field_simp`; the accepted proof has none in that place. That fits the
  repair, but this run did not record whether the repair or the model left it out.
  Separately, the repair was tested on one stored failed `nesbitt` attempt from
  2026-12-23: it became a complete proof that passes the audit.
- `add_recip_ge_two`: same pattern, same caveat.
- `nicomachus` is probably a lucky draw. Nothing in the changes targets it, and it
  used the whole budget without success in the three runs before.
- One run per version. 11 of 11 is not a promise for the next run, and these are known
  theorems that may be in the model's training data. It says nothing about open problems.

The ladder is now too easy to measure progress with this budget. It needs harder
problems, and stats should record when a repair was used.

Next comparison: the same ladder on tier 2 (`deepseek-flash`, V4.1-Flash-1214)
with the same budget, to put the free local prover and the cheapest cloud
model side by side.

## Novel results

None.
