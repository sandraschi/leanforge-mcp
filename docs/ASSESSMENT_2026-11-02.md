# leanforge-mcp assessment, 2026-11-02

Scope: code read of src/leanforge_mcp (core + tools) at HEAD 0d98b80, config.example.toml, TODO.md and the earlier ASSESSMENT docs, plus one live probe of the acceptance check on Goliath (script: d:\dev\repos\temp\lf_probe.py, read-only apart from one temp marker file that the script deletes) and a literature check for May-Nov 2026. Not done: no proof job was run and no LLM was called.

## 1. Headline

The loop is a faithful, small implementation of AlphaProof Nexus Agent A. What is missing is evidence, and an acceptance check that cannot be gamed by the agent itself.

- The default job DB (data\jobs.db) holds 0 jobs and 0 attempts. docs/BENCHMARK_RESULTS.md says "Not yet run" in every table. TODO C1 (live smoke run) is still open.
- The 96/100 in docs/assess-reports/2026-10-18.md measures fleet conformance (CORS, MCPB, Prefab cards, CI, webapp pages). It is self-assessed and says nothing about proof capability.

## 2. The acceptance check is unsound against the agent (measured)

Probe: each case feeds an "agent edit" through the real check_tamper and the real LeanClient.compile, with `#print axioms` appended.

| case | tamper guard | result |
|---|---|---|
| true theorem, norm_num | pass | proven (correct) |
| false statement `1 = 2`, norm_num | pass | rejected (correct) |
| add `axiom cheat : 1 = 2`, `exact cheat` | no violation | proven=True, depends on axiom `cheat` |
| edit `def f` so the goal becomes trivial | no violation | proven=True |
| `local instance` redefining Nat addition so `1 + 1 = 0` | no violation | proven=True |
| `#eval IO.FS.writeFile ...` inside an edit | no violation | code ran on Goliath (marker file written, then deleted) |
| `exact sorryAx _` | no violation | my test term did not elaborate, inconclusive; retest with a well-formed term |

Cause: check_tamper only protects theorem/lemma/example signatures. Nothing checks axioms, other commands, definitions the statement depends on, or code execution at compile time.

Fix, about 1 day:
1. Append `#print axioms <original names>` to every candidate and accept only propext, Classical.choice, Quot.sound. Reject sorryAx and anything else.
2. Whitelist top-level commands in agent edits. Reject axiom, opaque, instance/attribute [instance], changes to pre-existing def/abbrev/structure, macro/syntax/elab/notation, initialize, unsafe, #eval, run_cmd, native_decide, implemented_by, extern.
3. Compare the elaborated type of each original constant against a reference compile of the untouched file. EasyProver uses Lean Comparator for final acceptance; check its interface before relying on it.
4. Compile in a scratch directory with no network and restricted rights, at minimum banning #eval/run_cmd/elab.
5. Statement fidelity needs a human audit before any result is claimed (Hales, on Tao's blog, 2026-10-09; Nexus also caught misformalized statements).
6. The workspace is on Lean 4.31.0, so verify_proof is dormant until the toolchain reaches 4.35 or later. Hales reports kernel soundness bugs found in summer 2026, so the upgrade matters for any result you intend to claim.

Turn the probe cases into regression tests.

## 3. Performance

- Every turn is a cold `lake env lean`. Measured: about 155 s for the first batch of 4 concurrent trivial files (cold), and roughly 50 s afterwards for 3 concurrent (derived by subtraction, so approximate).
- config.toml has compile_timeout = 120. A cold-start compile can time out, and the model then sees the timeout as if it were a proof error.
- Fix: REPL worker pool with Mathlib preloaded (TODO C2), 2-3 days. EasyProver reports about 0.2 s elaboration on a warm worker versus tens of seconds for the import. Keep `lake env lean` for final acceptance.
- Smaller items: blocking write_text in the async path, an LLM client built per call, no timeout or retry (TODO C3).

## 4. Cost

- No token accounting (C4 open). Tier 3 is claude-fable-5 with max_tokens 8192, the full file is resent every turn, and there is no prompt caching (no cache_control anywhere in src).
- My arithmetic: about 3k input and 4k output tokens per turn at $10/$50 per M tokens is roughly $0.23 per turn. 4 agents x 40 tier-3 turns is about $37 per job, or about $65 if every turn uses 8k output.
- Fix: capture usage per attempt, enforce max_cost_per_job through the existing cancel flag, add cache_control on the system prompt and static prefix, and add a global cap before any batch or overnight run.

## 5. Likely first-run failures (read, not executed)

- Tier 2 model id `deepseek/deepseek-v4-flash` against api.deepseek.com is the OpenRouter convention (your own P3-7). It is still in config.example.toml and in Goliath's config.toml. Expect model-not-found. LLM errors consume turns and push escalation.
- Tier 1 deepseek-prover-v2:7b is a whole-proof model. Asking it for REPLACE blocks with max_tokens 2048 and a long chain of thought will likely give parse errors. Untested.
- Escalation is by turn count, and maybe_escalate also fires on LLM and parse errors.

## 6. Loop design gaps, by expected value

1. Goal state. The model sees error text only. LAMP's ablation: removing its MCP tools (goal state at sorry, Mathlib search, ontology) cost 12.3 points. Lean-Prover uses getInteractiveGoals. Put the goal at each sorry into the prompt.
2. Hammer pre-pass. Try grind/simp/omega/linarith/ring/aesop/exact? on each sorry before any LLM call. Zero tokens. (Lean-Prover does this and self-reports 31/32 on a physics set from the hammer alone.)
3. Skeleton then fill. Decompose into `have ... := by sorry` pieces, compile-filter, fill bottom-up (ETH: +88% AUC for an 8B prover). Guard against the Nexus failure mode where all the difficulty is pushed into one sorry in a helper lemma.
4. In-loop retrieval. get_mathlib_search calls a remote service (leansearch.net) that the loop never uses. Wire retrieval into the prompt, ideally local.
5. Parallel tactic probing with compact returns (EasyProver: about 30 tokens returned from about 30,000 tokens of probe traces).
6. Routing on failure signals instead of turn count (ETH: error diversity was the most useful feature, about 29% cost cut at equal accuracy; measured with 8B open models on 43 PutnamBench problems, so a hint for frontier APIs, not a guarantee).
7. Context. Fresh-context workers plus a whiteboard (OpenProver), and Nexus Agent A's end-of-episode lessons-learned summary written into the sketch. You have a rolling 8-item failure list; promote it to episode summaries.
8. Statement formalization and audit step before search (TODO already lists the erdosproblems formalizer).

## 7. MCP toolset

Present: submit_theorem, submit_lean_file, get_proof_status, list_attempts, list_jobs, validate_lean, cancel_job, get_mathlib_search, verify_proof, leanforge_shutdown.

This is a job-queue API with no interactive proving surface. Missing for a driver such as Claude:
- get_goal_state(source, line, col)
- try_tactics(source, position, [tactics]) returning only the successes
- search_exact (exact?/apply?/rw? at a position)
- get_declaration(name) and name-exists check
- check_axioms(source)
- local lean_search (LeanExplore or Loogle) behind get_mathlib_search
- get_job_cost / estimate_cost
- resume_job from a partial source
- formalize_statement and audit_statement
- decompose / sketch

Community Lean LSP MCP servers exist (I believe lean-lsp-mcp is one); check before building. With those tools, Claude Code or Desktop becomes the prover on plan limits, and the in-server API loop becomes the batch path.

## 8. Literature, May-Nov 2026 (figures from fetched page summaries, not careful full reads)

- AlphaProof Nexus, arXiv 2605.22763 (2026-05-22). The basic loop was competitive and cheaper on most problems; the evolutionary and AlphaProof variants paid off on the hardest. Basic agents on smaller Gemini models solved none of six test problems. About a few hundred dollars per solved Erdos problem, about $60 of AlphaProof compute per problem.
- Optimizing the Cost-Quality Tradeoff of Agentic Theorem Provers in Lean, arXiv 2606.04883 (ETH, June 2026). Adaptive attempt/terminate router, 28.9% average cost reduction.
- LAMP, arXiv 2606.28841 (2026-06-27). Goal-state and search tools over MCP, re-grounding on missing-definition errors without spending a re-plan.
- OpenProver, arXiv 2607.09217 (July 2026). Planner, workers, verifiers, whiteboard, repository. ProofNet 57.3% vs 36.8% linear baseline at 100k tokens (Kimi-K2.5).
- EasyProver, arXiv 2610.38174 (2026-10-28). Recursive delegation, context isolation, compact returns, warm REPL workers, admission control. Reports 669/672 PutnamBench; self-reported, treat with care.
- Lean Refactor, arXiv 2605.20244. Shorter proofs are not always faster to compile; relevant if you later optimise compile cost.
- Hales guest post on Tao's blog, 2026-10-09. Kernel soundness bugs, statement fidelity, unauthorised axioms.
- Not a paper: github.com/Lean-Prover/lean-prover (hammer pre-pass, LSP goal state; 68/100 self-reported, methodology thin).

## 9. Suggested order (AI-assisted days)

- Day 1: oracle hardening and probe regression tests, config fixes (tier 2 model id, timeout).
- Day 2: live smoke run (C1) on a trivial theorem, then 10 MiniF2F problems with tier 1 and tier 2 to get a real baseline row in BENCHMARK_RESULTS.md.
- Days 3-5: REPL pool, goal state in the prompt, hammer pre-pass.
- Day 5-6: cost accounting and prompt caching, new MCP tools.
- Then: A/B Opus 5.5 vs Fable on one fixed theorem set at equal budget, proofs per dollar.

## 10. Terms note

Consumer Terms 3.7 bars automated access "except when you are accessing our Services via an Anthropic API Key or where we otherwise explicitly permit it". leanforge's tier 3 uses an API key, which is the exempt path. Anthropic's support page on the Agent SDK (updated 2026-10-07 per the fetched summary) says the Agent SDK and `claude -p` signed in with a plan draw from subscription limits. A February 2026 report (The Register) described a stricter rule on using subscription OAuth tokens in other tools. Do not extract OAuth tokens into your own scripts; use an API key in-server, or Claude Code and `claude -p` for plan-based use.
