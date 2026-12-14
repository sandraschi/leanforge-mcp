# leanforge-mcp: deep analysis and grounding, 2026-11-11

Author: Claude (Fable 5.2), for Sandra. Repo state: `main` at `0d98b80`, tree clean except the untracked `docs/ASSESSMENT_2026-11-02.md`.

This document extends `docs/ASSESSMENT_2026-11-02.md` and does not replace it. That assessment measured the acceptance check and listed five follow-up papers. This one adds four things: a line-by-line grounding of the repo against the actual text of the paper it claims to implement, an audit of the repo's own docs against that paper, a wider literature sweep through 2026-11-11, and the Lean toolchain changes since the workspace was pinned.

---

## Chapter 0. Method and evidence levels

Every claim below carries one of these labels, explicitly or by chapter.

- **Read (paper)**: taken from the full text of arXiv 2605.22763v2, fetched today through arxiv-mcp. I read the main body, Materials and Methods, and the first part of the supplement (about 97 KB of 158 KB). The remainder is deformalized proofs, which do not bear on architecture.
- **Read (abstract)**: taken from arXiv abstracts only. All numbers from such papers are self-reported by their authors and I did not read the methodology.
- **Read (code)**: taken from reading `src/leanforge_mcp` (all of `core/` and `tools/`, `server.py`), `config.toml`, the workspace `lakefile.toml` and `lean-toolchain`, the docs, and `TODO.md`.
- **Observed**: a fact about files on Goliath that I looked at today (directory listings, timestamps, git state, grep).
- **Measured (Nov 2)**: numbers from the 2026-11-02 probe. I did not repeat them. HEAD has not moved since, so they still describe the current code.
- **Inferred**: my reasoning from the above. Marked where it matters.

Not done today: no proof job was run, no LLM was called, no Lean compile was executed, `jobs.db` was not opened, the webapp was not started. The advanced-memory vault was locked by another writer (`.writer.lock`), so recent session notes were not read.

---

## Chapter 1. Verdict

1. **The core loop is a recognisable but simplified Agent A.** Parallel independent subagents, search-replace edits, compiler feedback, first-to-prove wins: all present. Three parts of the paper's Agent A are missing, and they are the parts that make it work on hard problems: multi-turn episodes with chain-of-thought, the end-of-episode lessons-learned comment written into the sketch, and a real validator (SafeVerify) at the acceptance boundary.

2. **The repo's description of the paper is largely invented.** `docs/ALPHAPROOF_NEXUS.md` gives a wrong title, a wrong agent taxonomy, a results table (MiniF2F, PutnamBench, "Erdos 14/50") that does not exist in the paper, and a wrong model. The README roadmap inherits two of these errors. Chapter 3 lists each one. This matters beyond tidiness: the roadmap is steering work toward things the paper never said (a "self-critique step worth 15 points") and away from things it did say.

3. **There is still no evidence the system proves anything.** Zero recorded jobs as of Nov 2, benchmark tables empty, the live smoke run (TODO C1) open since July. The 96/100 score measures fleet conformance only.

4. **The acceptance oracle is unsound against its own agent, unchanged since it was measured on Nov 2.** Axiom injection, definition edits, instance shadowing, and compile-time code execution all pass. Grep today confirms no `#print axioms` anywhere in `src`.

5. **The pinned toolchain (Lean 4.31.0) is now the largest single liability.** It predates the kernel soundness fixes in 4.34, the bundled comparator and verified kernels in 4.35, the header-snapshot flags in 4.32 that attack the cold-import cost, and the `autoTry` options in 4.33 that give a zero-token hammer pass. One upgrade unlocks all five.

6. **The field moved in leanforge's favour on architecture and against it on targets.** Newer work (h1, mini-Lean-agent) supports the simple-loop thesis and says the Lean interface efficiency decides cost and solve rate. But the competition benchmarks the repo set as goals are saturated, and the one systematic open-problem benchmark (FrontierMath Erdos) shows a best score of 3% at $300 per problem. Open Erdos problems are not a realistic target on a EUR 100 per month budget. Chapter 12 proposes what is.

Estimated work to reach "sound, measured, and paper-faithful": 7 to 8 AI-assisted days, ordered in Chapter 11.

---

## Chapter 2. What the paper actually says

Source: Tsoukalas, Kovsharov, Shirobokov et al. (Google DeepMind), "Advancing Mathematics Research with AI-Driven Formal Proof Search", arXiv 2605.22763, submitted 2026-05-21, v2 2026-06-08. "AlphaProof Nexus" is the name of the framework, not the title. Evidence level: Read (paper).

### 2.1 Input contract

The input is a Lean file the paper calls a proof sketch: the target theorem with `sorry` for its proof, plus the definitions and imports it needs. The user marks which regions the agent may modify. Inside `EVOLVE-BLOCK` markers the agent may add helper lemmas, definitions and proof steps. `EVOLVE-VALUE` markers enclose expressions whose value the agent may change, which is how the system searched for a learning-rate schedule and its proof at the same time in the optimisation result. Optional natural-language context and extra domain knowledge in Lean can be supplied.

### 2.2 The four agents

| Agent | Composition |
|---|---|
| A (basic) | N independent prover subagents, no shared state, same starting sketch, first proof terminates the rest |
| B | A plus AlphaProof as a callable tool that returns a proof, a disproof, or a failure message for a subgoal |
| C | A plus an evolutionary layer: a shared population database of sketches, rated by cheap LLM raters into Elo scores, sampled with a P-UCB rule |
| D (full) | B and C combined. This is the agent used for the large runs |

Parallelism is not what separates the agents. Agent A is already N parallel subagents.

### 2.3 Agent A in detail

Each subagent runs a sequence of episodes (the paper calls the outer structure a Ralph loop). One episode is a multi-turn session with a frontier model (Gemini 3.1 Pro) that reasons with chain-of-thought and edits the sketch through a `search_replace` tool. After each edit the file is compiled and the compiler output goes back into the same conversation. When the subagent ends the episode:

- the sketch is validated with SafeVerify, which checks the result against the theorem specification and guards against environment exploits, axiom injection being the named example;
- if validation passes and no `sorry` remains, the proof is returned;
- if `sorry` remains, the subagent writes a comment into the sketch summarising what it learned, and the next episode starts from that sketch with a fresh context;
- if validation fails, the subagent reverts to the previous sketch.

So state crosses episode boundaries only through the file itself. The lessons-learned comment is the memory mechanism.

### 2.4 Infrastructure

Python with asyncio. Compilation and validation run inside isolated Docker sandboxes with Lean v4.27 and Pantograph, so that generated code is type-checked statefully without risk from malicious code. Agent D caps each episode at 5 AlphaProof queries and 90 search-replace edits, and caches subgoal results globally by a hash of the exact Lean goal state.

### 2.5 Results that bear on leanforge

- Agent D attempted all 353 Erdos statements then available in the Formal Conjectures repository, with a cap of 3000 episodes per problem, and solved 9. Cost was a few hundred USD per solved problem. It also proved 44 of 492 autoformalised OEIS conjectures, with "test lemmas" on initial sequence terms required first as a guard against misformalisation.
- Post-hoc, on the 9 problems D had solved, Agent A also solved all 9, at higher cost on the harder ones. D was 2x to 5x cheaper on two problems (#138, #125) and roughly half as cost-efficient on the rest. A and B were statistically similar on four of six plotted problems.
- For A and B the unit was 100 independent single-subagent attempts, grouped into K in {1, 3, 6, 10}. Returns diminish as K grows. K = 10 is reported as a strong default.
- Agent A on smaller models (Gemini 3.0 Flash, Gemini 3.1 Flash-Lite), 100 attempts and 24 hours each: zero problems solved. AlphaProof alone in tree-search mode: zero.
- Commercial coding agents in goal mode with a Lean toolchain: Codex with GPT-5.5 solved 7 of 9. Claude Code with Opus 4.7 solved none, and a representative failure was the agent declaring the problem unsolvable.
- Two failure modes on unsolved problems: pushing the whole difficulty into one `sorry` in a helper lemma that restates the target, and citing hallucinated "known results" as `sorry` lemmas. Prompting against the first did not stop it.
- The agent exposed misformalised statements (two Erdos problems had "density" corrected to lower or upper density after the agent proved the unintended reading).
- Per-problem cost has high variance, and the reported costs exclude the cost of discovering which of the 353 problems were tractable.

### 2.6 What the paper does not contain

No MiniF2F results, no PutnamBench results, no self-critique ablation, no fine-tuned model, no recommended compile timeout, no GPU-hour figure. This list matters for Chapter 3.

---

## Chapter 3. Audit of the repo's own docs against the paper

Evidence level: Read (code) against Read (paper). I cannot tell how these errors arose. They read like text written from memory of press coverage without the paper open.

| File | Claim in repo | What the paper says |
|---|---|---|
| `docs/ALPHAPROOF_NEXUS.md` | Paper title is "AlphaProof Nexus: An Agentic System for Formal Proof" | Title is "Advancing Mathematics Research with AI-Driven Formal Proof Search" |
| same | Three agents A, B, C distinguished by single-threading, parallel scheduling, self-critique, and tactic-tree search | Four agents A to D distinguished by AlphaProof-as-tool and evolutionary search. No self-critique step, no tactic-tree agent. A is already parallel |
| same | "Agent A solves about 60% of problems that Agent C solves" | A solved 9 of 9 of the problems D solved |
| same | Results table: MiniF2F 52.8% / 68.4%, PutnamBench 7/15 and 10/15, Erdos 14/50 and 23/50 | None of these numbers exist. Real figures: 9/353 Erdos, 44/492 OEIS |
| same | Model is "Gemini 2.5 Pro fine-tuned on tactic data" | Off-the-shelf Gemini 3.1 Pro for provers, Gemini 3.0 Flash for raters |
| same | Paper uses "a custom tactic generation format" unlike leanforge | Paper uses a search-replace tool, which is what leanforge uses |
| same | "paper suggests 30s per compile" | Not in the text I read |
| same | leanforge preserves "error message chaining: each attempt sees all previous errors" | False of leanforge too: the prompt carries the last error and a rolling list of 8 failed strategies |
| `README.md` roadmap | Phase D: "multi-agent parallel scheduling (Agent B from paper)", status Planned | Parallel subagents are Agent A, and `run_parallel_agents` already implements them. B is the AlphaProof tool |
| same | Phase E: self-critique, "the paper shows it improves solve rate by about 15 percentage points" | No such experiment |
| same | "A + B ... it's single-threaded" | Code runs `parallel_agents = 4` by default |
| same | Badge and text: 56/56 tests | Oct 18 report records 79 passing |
| `docs/ARCHITECTURE.md` | Agent A "is sufficient to solve research-level problems given enough compute budget" | True only with a frontier model. Smaller models solved nothing at 100 attempts |
| same | "Performance on Goliath" table with turns, wall time and cost per problem tier | No job has ever been run. These are estimates presented as measurements |
| same | Section "The compile invocation" | Empty heading |
| `docs/COVERAGE_GAP.md` | DeepMind "had 200+ GPU hours"; benchmarks were "MiniF2F, PutnamBench, Erdos" | Paper reports USD per problem and about 27.5 TPU-hours of AlphaProof per problem. No MiniF2F or PutnamBench |
| `docs/BENCHMARK_RESULTS.md` | "Results logged automatically when `python -m leanforge_mcp.tests.benchmark` is run" | No such module exists (Observed) |
| `TODO.md` | "Population-based agent (Agent D)"; EVOLVE-BLOCK is "section 3.2" | Population search is C. D is C plus AlphaProof. The markers are in section 2 |
| `skills/lean_expert/SKILL.md` | "Current versions (2026-07)": Lean 4.18.0 stable June 2026, nightly 4.19.0-rc1, Lake 5.0.0 | Lean 4.27.0 shipped 2026-01-24, the workspace is on 4.31.0, and 4.35.0 shipped 2026-10-12 |
| same | `theorem example ...`; `set_option trace.simplify.rewrite true` | `example` is a keyword and cannot name a theorem. The Lean 4 trace option is `trace.Meta.Tactic.simp.rewrite` (from my own knowledge, not checked against 4.31 today) |

The SKILL.md row is the most damaging in practice. That file is served as an MCP resource so that a client model treats it as ground truth, and it opens by saying it exists to prevent guessing. Its version table is wrong by about a year of releases.

Consequences for planning: README phases D and E should be deleted as written. D is done. E has no basis. The phases the paper does support (episodes with lessons-learned, EVOLVE markers, validator, test lemmas for statement fidelity) are either absent from the roadmap or parked in "D+".

---

## Chapter 4. What the repo can do today

Evidence level: Read (code), plus test counts from the Oct 18 report. Nothing here was exercised today.

### 4.1 Implemented and unit-tested with stubs

- **Job orchestration.** `submit_theorem` and `submit_lean_file` create a SQLite job and start an asyncio task. Jobs and every attempt persist (WAL mode, busy timeout). Two OS processes (stdio MCP server, webapp backend) can share the DB: owner PID plus process start time decide whether a `running` job is orphaned, and a polled `cancel_requested` flag gives cross-process cancel within one turn.
- **Parallel search.** N subagents (default 4, max 16) from the same source, independent `LLMClient` each, first proven result cancels the rest.
- **Edit protocol.** One `<<<REPLACE ... === ... REPLACE>>>` block per LLM call, applied only if the old text occurs exactly once. A `<<<STUCK>>>` escape.
- **Tamper guard.** A bracket-, comment- and string-aware lexer extracts `theorem`/`lemma`/`example` signatures. Original named declarations must persist unchanged under their names. Anonymous examples must be unchanged. New named helpers are free. This closed the default-argument truncation and decoy-duplicate attacks.
- **Sorry oracle.** Compiler warning regex tolerant of quoting changes, plus a code-masked source scan as a second guard.
- **Loop hygiene.** Exact repeated edits are skipped without compiling. A deduplicated list of (tactic snippet, error class) pairs, capped at the last 8, is appended to the prompt. Parse errors, missing edits and LLM errors are recorded as attempts.
- **Tier escalation.** Per subagent, by turn count: tier 1 (Ollama `deepseek-prover-v2:7b`) until turn 20, tier 2 (DeepSeek V4 Flash) until turn 60, then tier 3 (Anthropic).
- **Raw compile.** `validate_lean` runs `lake env lean` on arbitrary source.
- **External kernel replay.** `verify_proof` builds a temp module, exports with `leanexport`, runs con-leche and con-ron, and fails closed on empty exports. Tested (15 tests) but dormant: it returns `supported: false` on any toolchain below 4.35.0.
- **Search.** `get_mathlib_search` calls the remote LeanSearch API. The proof loop never calls it.
- **Shell.** FastAPI backend with SSE event bus, React webapp with 12 pages, MCPB bundle, Tauri shell, CI (ruff, pyright, pytest, tsc, biome).

### 4.2 Not demonstrated

No end-to-end proof has been recorded. The Nov 2 assessment found 0 jobs and 0 attempts in `data/jobs.db`. The 79 tests use stub LLM and Lean objects, which validates control flow and nothing about real models or real compiles. Chapter 8 gives evidence that even the startup smoke compile has not been completing cleanly.

### 4.3 Absent

Token and cost accounting, LLM timeouts and retries, client reuse, prompt caching, reasoning/thinking configuration, goal-state extraction, any automation pre-pass, in-loop retrieval, episodes, EVOLVE markers, axiom checks, sandboxing, resume of interrupted jobs (the status exists, the resume path does not), a benchmark runner, statement formalisation or audit.

---

## Chapter 5. Fidelity: leanforge's loop versus the paper's Agent A

| Aspect | Paper Agent A | leanforge today | Effect of the difference |
|---|---|---|---|
| Subagent independence | N independent, no shared state | Same | None |
| Unit of work | Episode: multi-turn conversation, many edits, compile after each | One stateless call, one edit, one compile | The model never sees its own reasoning from the previous turn. Each turn re-derives the plan from the file and one error |
| Reasoning | Chain-of-thought inside the session | None requested. Tier 3 is called without thinking and told to output only the edit block | The strongest tier is used as a pattern-completer |
| Cross-episode memory | Lessons-learned comment written into the sketch | In-memory list of 8 (snippet, error class) pairs, lost when the subagent ends | No durable memory. A restart or resume begins blind |
| Context reset | Fresh context each episode, state carried by the file | No episodes, so no reset and no carried summary | Long runs degrade into last-error chasing |
| Validation | SafeVerify at episode end: statement match plus exploit guard | Name-keyed signature check per edit | Axiom injection and friends pass (Chapter 6) |
| On validation failure | Revert to previous sketch | Reject the edit, keep current sketch | Equivalent |
| On compile failure | Keep the edit, feed error back | Same | None |
| Edit budget | Up to 90 edits per episode in agent D | 1 per call | Many more LLM round trips per unit of progress |
| Sandbox | Docker, Lean 4.27, Pantograph | Host process, `lake env lean` in the shared workspace directory | Agent-written code executes on Goliath with the server's rights |
| Editable regions | EVOLVE-BLOCK and EVOLVE-VALUE markers | Whole file except protected signatures | Definitions the statement depends on are editable |
| Model | One frontier model throughout | Three tiers starting from a 7B local prover | The paper's own ablation says small models contribute nothing on hard problems |
| Parallelism K | 10 as a strong default | 4 default | Fine for cost. Note the paper's K is attempts, each a full Ralph loop |

The single most consequential row is the unit of work. The paper's loop is a conversation that accumulates reasoning and then distils it into the file. leanforge's loop is memoryless by construction, and the P2-4 mitigations (repeat detection, failed-strategy list) are patches on that. Converting `run_subagent` into episodes is a contained change: keep a message list within an episode, allow several edit-compile rounds per episode, and at episode end ask for a summary and insert it as a Lean comment above the theorem. The tamper guard already ignores comments.

A second point on tiers. Starting every subagent on a 7B whole-proof model and asking it for search-replace blocks is two mismatches at once (model class and output format). On easy goals a hammer pass (Chapter 7.4) is cheaper and more reliable than tier 1. On hard goals the paper's evidence is that sub-frontier models do not get there. Tier 1 as configured has no regime where it is the right tool. Tier 2 is a different story: Goedel-Architect reports 99.2% on MiniF2F-test and 75.6% pass@1 on PutnamBench using DeepSeek-V4-Flash as backbone (Read (abstract)), so the cheap tier is demonstrably capable under a good harness.

---

## Chapter 6. Soundness of the acceptance oracle

### 6.1 Status

Measured (Nov 2), unchanged: with the real `check_tamper` and the real `LeanClient.compile`, the following agent edits are accepted as proofs.

- adding `axiom cheat : 1 = 2` and using it;
- editing a `def` the statement depends on so the goal becomes trivial;
- a `local instance` that redefines addition;
- `#eval IO.FS.writeFile ...` inside an edit, which executed on Goliath.

Cause: the guard protects declaration signatures only. Nothing constrains axioms, other top-level commands, the meaning of names the statement uses, or compile-time execution.

### 6.2 What the reference implementations do

- The paper validates with SafeVerify and compiles in Docker sandboxes.
- FrontierMath Erdos (arXiv 2609.25050, read from a search excerpt) accepts a submission only if it passes Comparator, and runs each attempt in two containers without network: one where the agent works, one with a pristine toolchain where Comparator checks the result. It lists compile-time `#eval` as an attack this defeats.
- Lean 4.35.0 brought this into the toolchain: `lake check` rebuilds, exports, replays through the kernel and fails on any non-standard axiom, and `lake comparator` is a front end to Comparator. The release also bundles lean4lean, nanoda, con-leche and con-ron, with `--paranoid` running all of them.

### 6.3 Recommended layering

Four layers, cheapest first. Each catches what the one before cannot.

1. **In-loop, every candidate (milliseconds to seconds).** Reject agent edits containing commands outside a whitelist: no `axiom`, `opaque`, `instance`, `attribute`, `macro`, `syntax`, `notation`, `elab`, `initialize`, `unsafe`, `#eval`, `run_cmd`, `native_decide`, `implemented_by`, `extern`, `set_option` on kernel or debug options, and no change to any pre-existing non-theorem declaration. Append `#print axioms` for each original theorem and accept only `propext`, `Classical.choice`, `Quot.sound`. This is a lexer extension plus output parsing, and it turns the Nov 2 probe cases into regression tests.
2. **Final acceptance, once per proven job.** Comparator against the untouched original statement file. On Goliath this is the place for Docker Desktop: a Linux container with the workspace mounted read-only and no network gives both the sandbox that `lake check` and Comparator want (the repo's own notes say the sandbox is bwrap, hence Linux-only; I did not verify that today) and isolation from compile-time code.
3. **Results that will be claimed.** `lake check --paranoid`, or the existing `verify_proof` path, for independent kernels.
4. **Statement fidelity, human.** The kernel proves the statement as written, not as intended. The paper's OEIS runs required test lemmas on initial terms first, and its Erdos runs had experts confirm each solved statement. "Faults in Our Formal Benchmarking" (arXiv 2606.29493) reports 4,833 findings across five Lean benchmarks including vacuous theorems and unsound axioms, and ProofPatch (arXiv 2611.01357) is a tool aimed at exactly this review step. For leanforge the minimum is a `statement_audit` field on a job that must be set by a person before the UI shows a result as "proven and reviewed".

Moving the search compile itself into the container (not only final acceptance) removes the host-execution risk entirely and matches the paper. It costs a one-time image build with the Mathlib cache inside.

---

## Chapter 7. The toolchain is a year of features behind in five months

The workspace pins `leanprover/lean4:v4.31.0` and Mathlib `v4.31.0` (Observed). The paper ran on 4.27. Since 4.31, per the Lean release notes found today:

### 7.1 Lean 4.34.0 (2026-09-14): kernel soundness

The release closes three routes to a proof of `False`, two in the kernel and one in the runtime's reference counting, found through AI adversarial testing, and adds defensive checks. The workspace kernel predates these fixes. A proof-search agent is an adversarial tester by accident: it will take any path the compiler accepts. Until the upgrade, "compiles without sorry" on Goliath means "accepted by a kernel with known unsoundness".

### 7.2 Lean 4.35.0 (2026-10-12): checking built into Lake

`lake check`, `lake comparator`, and the four bundled external kernels (Chapter 6.2). This also activates `verify_proof`, which has been dormant since it was written.

### 7.3 Lean 4.32.0 (2026-07-13): the cold-import cost

Two items. A fix to discrimination-tree insertion cut `import Mathlib` time by about 10%. More important, experimental CLI flags cache the post-import elaboration state across invocations: `--incr-header-save FILE` writes a header-only snapshot and `--incr-load FILE` reuses one at startup.

This is a possible replacement for most of TODO C2. The Nov 2 measurement was about 155 s for a cold batch of four trivial files and about 50 s warm, against a 120 s timeout. If a header snapshot for `import Mathlib` loads in a few seconds, each `lake env lean` call becomes cheap without a REPL worker pool, process management, or protocol code. Inferred, not tested: the flags are marked experimental, and behaviour on Windows needs a 30-minute spike before committing to either route. If the snapshot route fails, the REPL pool stands as planned (EasyProver, arXiv 2610.38174, describes an elastic elaboration service for the same reason).

### 7.4 Lean 4.33.0 (2026-08-10): a zero-token hammer

`try?` can now run on its own where a proof is missing, behind three options that default to off. One of them, `autoTry.onSorry`, fires on a `sorry` and reports suggestions (`simp`, `grind`, and similar) that would replace it. So the "hammer pre-pass" from the Nov 2 list needs no tactic-enumeration code: compile the original file once with `set_option autoTry.onSorry true`, parse the "Try these" block, and apply a suggestion before any LLM call. For trivial theorems this closes the job at zero token cost, and for hard ones it closes easy leaf goals after decomposition. The same release made `exact?`, `apply?`, `rw?` stop waiting on earlier kernel checks, which helps any later `search_exact` tool.

### 7.5 Upgrade risks

- Multi-GB cache download and a matching Mathlib revision. Plan an hour of wall time.
- Models know older Mathlib names. Expect more `unknown identifier` errors on a newer Mathlib, which raises the value of in-loop retrieval and of putting the goal state in the prompt.
- 4.33 changed a definitional-unfolding default that the notes flag as the change most likely to need attention when porting. Irrelevant for new proofs, relevant if older proof files are replayed.
- 4.36 is at release-candidate stage. Pin 4.35.x.

---

## Chapter 8. Performance, reliability and cost

### 8.1 Startup is fragile (Observed plus Inferred)

Observed: eight leaked `_lf_*.lean` temp files sit in the workspace root. Four are exactly 40 bytes, the size of the startup smoke test with Windows line endings, dated Oct 8, Oct 13, Oct 18 and Oct 19. Four date from the Nov 2 probe. `LeanClient.compile` deletes its temp file in a `finally` block, so each leak means the block did not run or the delete failed.

Inferred chain, from the code:

1. `lifespan()` awaits `ensure_workspace()` before the server starts serving. That runs a full `import Mathlib` compile.
2. A cold compile can exceed the 120 s timeout (155 s measured).
3. On timeout the code kills the `lake` process. On Windows that does not kill its `lean` child, which keeps running and may hold the file. Or the MCP client gives up on the handshake first and kills the server, so `finally` never runs.
4. If `ensure_workspace()` sees the smoke test fail, it calls `start_background_setup()`, which runs `lake exe cache get` and `lake build` and sets `setup_in_progress`. While that flag is set every submission is refused.

So a slow first compile can turn into an automatic multi-GB "repair" of a healthy workspace and a server that refuses jobs. I have not reproduced this. The leaked smoke files on four separate days say the smoke compile ended abnormally at least four times.

Fixes: do not block the lifespan on the smoke compile (run it as a background task and report readiness through the existing setup-status fields); treat a timeout as "slow", not "broken", and never auto-repair on timeout; kill the whole process tree on timeout (psutil is already a dependency); compile in a per-job scratch directory and sweep stale temp files at startup.

### 8.2 Per-turn latency

Every turn pays an `import Mathlib`. Combined with one edit per LLM call, a 100-turn subagent spends most of its wall time importing. Chapter 7.3 is the fix. h1 (arXiv 2610.35962, abstract) reports from ablations and matched-model comparisons that an efficient Lean interface largely determines both cost and solve rate, which is the same conclusion from the other direction.

### 8.3 LLM client

Read (code): a new SDK client per call, no timeout, no retry, no usage capture, `max_tokens` 8192 on tier 3, the whole file resent each turn, no prompt caching, no thinking. LLM errors advance the turn counter and so push escalation toward the expensive tier.

Two config items to verify before the first live run. Tier 2's model id `deepseek/deepseek-v4-flash` uses a router-style prefix against DeepSeek's own endpoint and is likely rejected. Tier 3's `claude-fable-5` should be checked against Anthropic's current list; the current model string is `claude-fable-5-2`.

### 8.4 Cost control

There is none, and tier 3 is reachable automatically after turn 60 on every subagent. The Nov 2 arithmetic (roughly $37 to $65 for one job with four agents each spending 40 turns on tier 3, at the prices written in `config.toml`) is the right order of magnitude and I have not rechecked the prices. For calibration from the paper: a few hundred USD per solved open problem with a full system, more with the basic agent on hard problems, and that excludes the cost of the 344 problems that were not solved. Per-job and global caps must exist before any unattended run.

### 8.5 Escalation policy

Escalation by turn count is the weakest available signal. The ETH work (arXiv 2606.04883, abstract) trains a controller on failed trajectories to decide between continuing and restarting, for a 28.9% average cost reduction on a PutnamBench subset. Maestro (arXiv 2610.25920, abstract) has provers report why they failed so a coordinator can distinguish missing guidance from a false lemma from a bad decomposition. leanforge already classifies errors into buckets. A first version of signal-based routing is cheap: escalate when the error-class set stops changing, restart from the last good sketch when the same class repeats N times, never count LLM transport errors as turns.

---

## Chapter 9. Literature since the paper

All Read (abstract) unless noted. Self-reported numbers. Listed for what each implies for leanforge, not as a survey.

### 9.1 Tests of the simple-loop thesis

- **h1: A Taste of the Bitter Lesson in Automated Theorem Proving** (arXiv 2610.35962, Oct 2026). A minimal harness: efficient Lean 4 interface, verifier feedback, self-reflection, no imposed decomposition. Claims state of the art on PutnamBench, FATE-X and a solved subset of Formal Conjectures, eight open Formal Conjectures problems settled, and parity or better against Goedel-Architect and AlphaProof Nexus at matched models. Finding to act on: simplicity alone is insufficient, the Lean interface decides cost and solve rate. This is the closest published relative of what leanforge wants to be and should be read in full before the loop is redesigned.
- **mini-Lean-agent** (arXiv 2610.17331, Oct 2026). An agent whose only tool is bash, with a separate trusted evaluator for the final artifact. 12 of 12 on Putnam 2025 at an average $1.28 per problem with a frontier model, 7 of 12 under a $2 cap with a small one. Proposed as the standard baseline. Implication: any leanforge result should be compared against "a coding agent with a shell in the workspace", and the trusted-evaluator separation is the same design as Chapter 6.
- **MerLean-Prover** (arXiv 2605.26959). Planning, check and Lean agents in a recursive loop whose unit of revision is the plan. 10 of 23 on a PhD-qualifying-exam benchmark and 12 of 12 on Putnam 2025. Notes that the harness transfers to smaller models.
- **Numina-Lean-Agent** (arXiv 2601.14027, predates the paper). Claude Code plus an MCP tool set for Lean. Relevant because it is the "client model drives, MCP provides Lean tools" architecture, which is the alternative role for leanforge (Chapter 12).
- **OpenProver** (arXiv 2607.09217). Open-source planner, workers, verifiers, a compact whiteboard and an unbounded repository of findings, with an interactive mode. The whiteboard is the same idea as the lessons-learned comment.

### 9.2 Structured harnesses

- **Goedel-Architect** (arXiv 2606.06468). Blueprint (dependency graph of formally stated lemmas) generated first, lemma nodes closed in parallel, failures drive global blueprint refinement. With DeepSeek-V4-Flash: 99.2% MiniF2F-test, 75.6% PutnamBench pass@1, 88.8% with a natural-language proof as seed. Implication: leanforge's tier 2 model is strong enough to be the default worker.
- **LEAP** (arXiv 2606.03303, Google). Decomposition against informal blueprints with continuous compiler interaction. 12 of 12 on Putnam 2025.
- **Maestro** (arXiv 2610.25920). Failure reasons and global coordination, including retracting a flawed subtree (see 8.5).
- **EasyProver** (arXiv 2610.38174). Recursive agents with isolated contexts, parallel tactic probing, elastic elaboration service. 669 of 672 on PutnamBench.
- **HOA** (arXiv 2610.13632). Multi-session workflow with reviewer, wiki and verifier. 672 of 672 on PutnamBench with a frontier model.
- **LeanMarathon** (arXiv 2606.05400). Blueprint file as system of record, adversarial review of statement fidelity before proving, parallel CI-gated rounds. Formalised seven theorems across four Erdos problems from existing papers.
- **CoCo-Prover** (arXiv 2610.09681). Cost-aware orchestration over proof graphs for program verification, up to 30.9% cost reduction against its strongest baseline.
- **LAMP** (arXiv 2606.28841). Planner, builder, verifier with MCP access to a domain ontology. Removing the tool grounding cost about 12 points with the model held fixed.

### 9.3 Open-problem evaluation

- **FrontierMath Erdos** (arXiv 2609.25050, Sep 2026). 68 open Erdos problems chosen by Thomas Bloom, five AI systems, $300 per problem, same conditions for all. Best score 3%, the other four 0%. This is the sober counterpart to the paper's 9 of 353: on problems selected for difficulty and at a fixed modest budget, current systems almost never succeed.
- **Formal Conjectures** (arXiv 2605.13171). The statement repository the paper drew its 353 Erdos problems from. The obvious source of pre-formalised targets.
- **The Station** (arXiv 2608.23691). Open-world multi-agent discovery with Lean-verified results on construction problems. Different problem shape (constructions with scores), not directly applicable.

### 9.4 Trust and statement fidelity

- **Faults in Our Formal Benchmarking** (arXiv 2606.29493). Static checkers over five benchmarks, 4,833 findings, 398 mechanically certified. Its checkers are public and could run over any problem set leanforge ingests.
- **ProofPatch** (arXiv 2611.01357, Nov 2026). Kernel-backed review questions about a statement and pinning of reviewed declarations by elaborated-term fingerprint, so that an agent's patch touching a pinned statement is blocked. The fingerprint-on-elaborated-terms idea is a stronger tamper guard than leanforge's text-level one, because it also catches a changed definition underneath an unchanged signature.

### 9.5 Retrieval and tooling

- **Lean Finder V2** (arXiv 2610.30843). Mathlib semantic search tuned for short, ambiguous queries of the kind agents write, with a reported downstream gain when integrated with a coding agent.
- **LeanDojo-v2** (arXiv 2611.09048, Nov 2026). Library unifying data extraction, fine-tuning, proof search.
- **ViaLean** (arXiv 2610.04275). Model-free symbolic search solving 122 of 244 MiniF2F-test problems. Half of MiniF2F needs no LLM at all, which supports running automation first.
- **IneqAgent** (arXiv 2610.20681). Symbolic backends (sum-of-squares and others) producing certificates for inequalities, with DeepSeek-V4-Flash.
- **lean-lsp-mcp** (not a paper; found via web search). An existing MCP server exposing goal state, multi-attempt tactic screening, diagnostics, and LeanSearch, Loogle, Lean Finder and state-search tools, with a local Loogle option and a REPL-based multi-attempt path. It already provides most of the "interactive surface" the Nov 2 assessment listed as missing from leanforge.

### 9.6 What the literature changes

1. **Benchmark targets in `BENCHMARK_RESULTS.md` are obsolete.** PutnamBench has 672 problems and two systems report essentially all of them solved. MiniF2F is saturated. These sets are now regression smoke tests for a harness, not goals.
2. **The architecture bet is supported.** A simple loop with a frontier model is competitive, provided the Lean interface is fast and informative.
3. **Open Erdos problems are out of budget.** The paper's cost and the FrontierMath Erdos result agree on that.
4. **The cheap tier is underrated and the free tier overrated** in the current config.
5. **Acceptance is converging on Comparator in a sandbox.** leanforge should adopt it, not invent a parallel mechanism.

---

## Chapter 10. Gap register

Severity: S1 blocks any claim of a result, S2 blocks unattended or batch use, S3 limits capability, S4 hygiene.

| # | Gap | Sev | Evidence | Fix | Days |
|---|---|---|---|---|---|
| G1 | Acceptance accepts axiom injection, definition edits, instance shadowing | S1 | Measured (Nov 2) | Command whitelist plus `#print axioms` in loop; Comparator at acceptance | 1 |
| G2 | Agent edits execute code on the host at compile time | S1 | Measured (Nov 2) | Ban `#eval`/`run_cmd`/`elab` in loop; move compiles into a no-network container | 0.5 to 1 |
| G3 | Kernel predates 4.34 soundness fixes; `verify_proof` dormant | S1 | Observed, release notes | Upgrade workspace to 4.35.x | 0.5 |
| G4 | No end-to-end run has ever succeeded | S1 | Nov 2, unchanged HEAD | Live smoke on a trivial theorem, then a 20-problem baseline | 0.5 |
| G5 | Docs misdescribe the paper; SKILL.md serves wrong versions to client models | S1 for credibility | Chapter 3 | Rewrite ALPHAPROOF_NEXUS.md from the paper; fix README roadmap, ARCHITECTURE table, SKILL.md, BENCHMARK_RESULTS | 0.5 |
| G6 | No cost accounting or caps; tier 3 reached automatically | S2 | Read (code) | Capture usage per attempt, per-job and global caps, prompt caching | 1 |
| G7 | Startup blocks on a cold compile and can self-trigger a workspace rebuild | S2 | Observed leaks, Inferred chain | Background readiness, no auto-repair on timeout, process-tree kill, scratch dirs | 0.5 |
| G8 | Cold import on every turn; 120 s timeout below cold compile time | S2 | Measured (Nov 2) | Header snapshot (4.32 flags) or REPL pool; raise timeout meanwhile | 1 to 2 |
| G9 | No LLM timeout, retry, client reuse; wrong tier 2 model id likely | S2 | Read (code) | TODO C3 plus config check | 0.5 |
| G10 | Loop is stateless single-edit, not episodic; no chain-of-thought; no durable lessons | S3 | Chapter 5 | Episodes with in-session history, multi-edit, lessons-learned comment | 1 |
| G11 | Model never sees the goal state | S3 | Read (code) | Extract goals at each `sorry` and include in the prompt | 0.5 |
| G12 | No automation before the LLM | S3 | Read (code) | `autoTry.onSorry` pass on 4.33+ | 0.5 |
| G13 | Retrieval is remote and outside the loop | S3 | Read (code) | In-loop search on `unknown identifier`; local Loogle or Lean Finder | 0.5 to 1 |
| G14 | No editable-region contract | S3 | Read (code) | EVOLVE-BLOCK support; default protect everything except `sorry` bodies and new helpers | 0.5 |
| G15 | Known failure mode unguarded: difficulty pushed into one restating helper | S3 | Paper | Detect a helper whose statement matches the target up to renaming; do not count it as progress | 0.5 |
| G16 | Tier 1 model and format mismatch; escalation by turn count | S3 | Chapter 5, 8.5 | Replace tier 1 with the hammer pass; signal-based escalation | 0.5 |
| G17 | No statement audit step | S3 | Paper, 9.4 | Test lemmas for generated statements; human-review flag on jobs | 0.5 |
| G18 | No resume for `interrupted` jobs | S3 | Read (code) | Resume from last attempt's source; trivial once lessons live in the file | 0.25 |
| G19 | No benchmark runner | S3 | Observed | Small runner writing rows into BENCHMARK_RESULTS.md | 0.5 |
| G20 | No interactive tool surface for a driving agent | S3 | Nov 2, 9.5 | Do not build; document pairing with lean-lsp-mcp (Chapter 12) | 0.25 |
| G21 | Leaked temp files; `.bak` files; stale test count badge | S4 | Observed | Sweep, update | 0.1 |

---

## Chapter 11. Plan

AI-assisted days. Each day ends with something verifiable. Order matters: nothing after day 2 is worth doing until G1 to G4 are closed, because every later measurement depends on a sound oracle and a working pipeline.

**Day 1. Truth and toolchain.**
Morning: rewrite `docs/ALPHAPROOF_NEXUS.md` from Chapter 2, correct the README roadmap and badges, delete the invented performance table, fix `SKILL.md` versions and examples, fix `BENCHMARK_RESULTS.md`. Afternoon: upgrade the workspace to Lean and Mathlib 4.35.x, confirm `validate_lean` on a trivial file, confirm `verify_proof` returns `supported: true` and both kernels accept. Done when: `verify_proof` works on a real proof.

**Day 2. Oracle.**
Command whitelist and `#print axioms` in the loop, with the Nov 2 probe cases as failing-then-passing tests. Comparator as the acceptance step for completed jobs, in a Linux container via Docker Desktop if the sandbox requirement holds on Windows. Done when: every Nov 2 exploit is rejected and a true proof still passes.

**Day 3. First real proofs.**
Fix the config model ids and the startup behaviour (G7, G9). Live smoke on `1 + 1 = 2`. Then 20 MiniF2F problems on tier 2 only, with token usage logged even if caps are not enforced yet. Done when: BENCHMARK_RESULTS.md has its first real row with solve count, turns, wall time and tokens.

**Day 4. Compile speed and free wins.**
Spike the 4.32 header-snapshot flags on Windows. If they work, wire them in; if not, start the REPL pool. Add the `autoTry.onSorry` pre-pass. Put goal state in the prompt. Done when: median turn latency is measured before and after on the same 20 problems, and the number of problems closed with zero LLM calls is recorded.

**Day 5. Faithful Agent A.**
Episodes: in-session message history, several edit-compile rounds per episode, end-of-episode lessons-learned comment, fresh context next episode. Thinking enabled on the frontier tier. Resume for interrupted jobs falls out of this. Done when: the same 20 problems are rerun and the delta against day 4 is recorded, in solves and in tokens per solve.

**Day 6. Money.**
Usage capture per attempt, per-job cap enforced through the existing cancel flag, global daily cap, prompt caching on the static prefix, signal-based escalation replacing turn counts. Done when: a job hits its cap in a test and stops cleanly, and cost per solved problem is a column in the results table.

**Day 7. Comparison and decision.**
Run three arms on a fixed set at equal budget: leanforge's loop, a coding agent with a shell in the workspace (the mini-Lean-agent baseline), and a client model driving lean-lsp-mcp. Done when: the numbers decide Chapter 12.

**Later, only if day 7 justifies it.** EVOLVE markers, the restating-helper guard, in-loop local retrieval, statement formalisation with test lemmas, a Formal Conjectures ingest. Not recommended at all: agents C and D. The evolutionary layer paid off on two of nine problems in the paper and needs a rater pool, and B and D need AlphaProof, which is not available.

---

## Chapter 12. What leanforge should be

Three facts constrain the answer. Open Erdos problems cost hundreds of USD each for a lab and score 0 to 3% for everyone else at $300. Competition benchmarks are solved. And a generic coding agent with an efficient Lean interface is now a strong baseline, with an existing MCP server (lean-lsp-mcp) already providing that interface.

So leanforge's in-server loop competes with "Claude Code plus lean-lsp-mcp" for interactive proving, and it should not try to win there. What that pairing does not give is exactly what leanforge already has the skeleton for:

- **Unattended batch search with hard budgets.** Persistent jobs, cross-process cancel, per-job and global caps, cheap-tier-first routing. This is where a DeepSeek-V4-Flash worker at fractions of a cent per turn can run overnight against a list of statements.
- **A trustworthy acceptance gate.** Comparator, axiom audit, verified kernels, and a human statement-review flag, exposed as a tool any agent can call on any proof. With kernel bugs being found by agents and benchmarks full of vacuous statements, "is this result real" is the scarce capability. `verify_proof` is already the most distinctive tool in the repo.
- **Trajectory inspection.** The attempt log and the webapp timeline for seeing why a search stalled.

Recommended positioning: leanforge is the batch runner and the judge. Interactive proving is delegated to a driving agent with lean-lsp-mcp, and leanforge documents that pairing and accepts its output through the same gate. Realistic targets for the batch runner within budget: the Formal Conjectures statements outside the Erdos set, OEIS-style conjectures (the paper's 44 of 492 came from there, at lower difficulty), and Sandra's own formalisation tasks. A single novel OEIS proof that passes Comparator and paranoid kernels would be a real, checkable result, which is more than the current benchmark page aspires to.

The counter-position, for balance: day 7 may show the in-server episodic loop beating a generic coding agent per dollar on the cheap tier, because it controls context tightly and never wanders. h1's result points that way. If so, the loop is worth more investment than this chapter assumes. That is why the comparison comes before the decision.

---

## Chapter 13. Open questions and limits of this analysis

- Whether `lake check` and Comparator can run natively on Windows in 4.35.x. The repo's notes say no. Not verified today.
- Whether the 4.32 `--incr-*` flags work with `lake env lean` on Windows and how much they save with Mathlib. Needs a spike.
- Exact current model ids and prices for DeepSeek and Anthropic tiers. Not checked.
- The inferred startup failure chain in 8.1 is not reproduced.
- I read abstracts only for every paper except 2605.22763. In particular h1 deserves a full read, since its comparison against AlphaProof Nexus at matched models is the most relevant external evidence there is.
- The paper's supplement beyond the first proofs was not read. If it contains further agent details (for example the full Agent A prompt in its Figure 8), those would refine Chapter 5. The figure contents are images and were not available in the HTML conversion.
- The trace option name in the SKILL.md row of Chapter 3 is from my own knowledge.
- A press summary found in search says the paper appeared in Science on 2026-10-08. I did not confirm that against the journal.

---

## Appendix A. References

Primary:
- Tsoukalas et al., Advancing Mathematics Research with AI-Driven Formal Proof Search, https://arxiv.org/abs/2605.22763 (v2, 2026-06-08). Proofs: https://github.com/google-deepmind/alphaproof-nexus-results

After the paper, by relevance:
- h1: A Taste of the Bitter Lesson in Automated Theorem Proving, https://arxiv.org/abs/2610.35962
- Do Theorem Provers Need Theorem-Proving Agents? mini-Lean-agent, https://arxiv.org/abs/2610.17331
- FrontierMath Erdos, https://arxiv.org/abs/2609.25050
- Goedel-Architect, https://arxiv.org/abs/2606.06468
- Optimizing the Cost-Quality Tradeoff of Agentic Theorem Provers in Lean, https://arxiv.org/abs/2606.04883
- Maestro: Agentic Formal Proof Development by Coordination, https://arxiv.org/abs/2610.25920
- Scaling Lean Theorem Proving for Real-World Code Verification (EasyProver), https://arxiv.org/abs/2610.38174
- Humanize Olympiad Agents (HOA), https://arxiv.org/abs/2610.13632
- OpenProver, https://arxiv.org/abs/2607.09217
- MerLean-Prover, https://arxiv.org/abs/2605.26959
- LEAP, https://arxiv.org/abs/2606.03303
- LeanMarathon, https://arxiv.org/abs/2606.05400
- CoCo-Prover (Cost-Efficient Theorem Proving via Agent Orchestration), https://arxiv.org/abs/2610.09681
- LAMP, https://arxiv.org/abs/2606.28841
- Faults in Our Formal Benchmarking, https://arxiv.org/abs/2606.29493
- ProofPatch, https://arxiv.org/abs/2611.01357
- Lean Finder V2, https://arxiv.org/abs/2610.30843
- LeanDojo-v2, https://arxiv.org/abs/2611.09048
- Symbolic Search Is Not Exhausted (ViaLean), https://arxiv.org/abs/2610.04275
- IneqAgent, https://arxiv.org/abs/2610.20681
- Lean Refactor, https://arxiv.org/abs/2605.20244
- Autonomous Mathematical Discovery in an Open-World Multi-Agent Environment, https://arxiv.org/abs/2608.23691
- Formal Conjectures, https://arxiv.org/abs/2605.13171
- Numina-Lean-Agent (before the paper), https://arxiv.org/abs/2601.14027

Lean platform:
- Lean 4.35.0 release notes (lake check, lake comparator, bundled kernels), https://lean-lang.org/doc/reference/4.35.0/releases/v4.35.0/
- Lean 4.34.0 release notes (kernel soundness), https://lean-lang.org/doc/reference/4.36.0-rc2/releases/v4.34.0/
- Lean 4.33.0 release notes (autoTry), https://lean-lang.org/doc/reference/4.34.0/releases/v4.33.0/
- Lean 4.32.0 release notes (import time, incr flags), https://lean-lang.org/doc/reference/4.33.0/releases/v4.32.0/
- Validating a Lean Proof, https://lean-lang.org/doc/reference/4.33.1/ValidatingProofs/
- Comparator, https://github.com/leanprover/comparator
- lean-lsp-mcp, https://github.com/oOo0oOo/lean-lsp-mcp

## Appendix B. Evidence log for today

- Read: `README.md`, `TODO.md`, `CHANGELOG_LATEST.md`, `config.toml`, `pyproject.toml`, `.github/workflows/ci.yml`; `docs/` ALPHAPROOF_NEXUS, ARCHITECTURE, ASSESSMENT_2026-11-02, BENCHMARK_RESULTS, COVERAGE_GAP, VERIFIED_KERNELS, assess-reports/2026-10-18; `src/leanforge_mcp/` server, core (agent, runner, lean_client, llm_client, config, lean_lexer, job_manager), tools (submit, status, mathlib, verify), skills/lean_expert/SKILL.md; `webapp/backend/routes/problems.py`; workspace `lakefile.toml`, `lean-toolchain`.
- Git: one visible commit `0d98b80`, branch `main`, only `docs/ASSESSMENT_2026-11-02.md` untracked.
- Grep over `src` for `print axioms`, `cache_control`, `thinking`, `usage`, `EVOLVE`, `incr-`, `autoTry`: no matches. `wait_for` appears only in `lean_client.py`.
- Workspace listing: eight `_lf_*.lean` leftovers with the dates given in 8.1.
- arXiv: full text of 2605.22763v2 (first 97 KB); metadata and abstracts for the papers in Appendix A; two date-bounded searches (63 and 144 hits) skimmed by title.
- Web: Lean release notes 4.32 to 4.35, lean-lsp-mcp listings, Lean proof-validation reference, coverage of the verified-kernels announcement.
