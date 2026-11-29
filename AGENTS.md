# AGENTS.md -- leanforge-mcp

Agent protocols for Cursor, Windsurf, Claude Code, and any agentic IDE working in this repo.

## Stack

- **Language:** Python 3.12+, FastMCP >= 3.4.4
- **Package manager:** uv (`uv sync --extra dev --extra web` -- bare `uv sync` prunes dev+web deps from the venv)
- **Lean:** Lean 4 via elan, Mathlib4
- **Config:** TOML via `tomllib` (stdlib, Python 3.11+)
- **Persistence:** SQLite via `aiosqlite`
- **Linting:** Ruff (formatter + linter, covers `src/` + `webapp/backend/`)
- **Tests:** pytest + pytest-asyncio
- **Webapp:** React + Vite + Tailwind + Zustand + FastAPI backend (ports 10867/10868); frontend lint via Biome (`bun run biome:ci`), types via `tsc --noEmit`

## Repo layout

```
leanforge-mcp\
├── src\
│   └── leanforge_mcp\
│       ├── core\
│       │   ├── agent.py        # Subagent loop: LLM propose → Lean compile → repeat
│       │   ├── config.py       # TOML config loader + dataclasses
│       │   ├── job_manager.py  # SQLite job queue, status tracking
│       │   ├── lean_client.py  # Lean 4 subprocess wrapper
│       │   └── llm_client.py   # Multi-tier LLM client (Ollama / OpenAI-compat / Anthropic)
│       ├── tools\
│       │   ├── submit.py       # submit_theorem, submit_lean_file
│       │   ├── status.py       # get_proof_status, list_attempts, list_jobs, validate_lean
│       │   ├── control.py      # cancel_job, leanforge_shutdown
│       │   ├── verify.py       # verify_proof (independent kernels)
│       │   └── mathlib.py      # get_mathlib_search
│       ├── lean\
│       │   └── templates\      # .lean file templates for common theorem shapes
│       ├── skills\
│       │   └── lean_expert\    # Lean 4 Expert skill (skill:// + /api/skills)
│       └── server.py           # FastMCP server entry point + main()
├── webapp\
│   ├── backend\                # FastAPI: jobs/problems/stream/skills/docs/llm/logs/status
│   └── frontend\src\           # React: Dashboard/Inbox/Tools/Skills/Chat/Settings/Logs/Help
├── tests\                      # pytest suite (79 tests)
├── docs\                       # ARCHITECTURE, TOOLS, CONFIGURATION, ONBOARDING, ...
├── data\                       # SQLite DB lives here (gitignored)
├── logs\                       # Log files (gitignored)
├── workspace\                  # Temp Lean files per job (gitignored)
├── config.example.toml
├── config.toml                 # Local config (gitignored)
├── pyproject.toml
├── start.ps1
├── glama.json
├── llms.txt
├── AGENTS.md
├── CLAUDE.md
└── README.md
```

## MCP tools

All tools return `success` + `message` on every path (unknown ids keep a legacy
`error` key too). Queries are `readOnlyHint`, submissions `openWorldHint`,
`cancel_job` / `leanforge_shutdown` are `destructiveHint`. `list_jobs` and
`get_proof_status` expose Prefab `app=True` cards.

## Critical rules

### Lean subprocess
- `lean_client.py` shells out via `asyncio.create_subprocess_exec` -- never `shell=True`
- Lean path must come from config; never hardcode
- Capture both stdout and stderr; Lean emits errors to stderr
- Timeout every compile call (default 30s); Lean can hang on malformed input
- `lean --stdin` is faster than `lake build` for single-theorem proofs -- use it

### LLM client
- All LLM calls are async
- Support: Ollama (local), OpenAI-compatible (DeepSeek), Anthropic
- Tier escalation is per-subagent and irreversible within a job
- Retry failed LLM calls max 3 times before marking attempt as failed

### Job manager
- Jobs persist to SQLite immediately on creation
- Subagents write attempt records after each turn
- Jobs in RUNNING state at startup → mark INTERRUPTED
- Job IDs are UUIDs

### MCP tools
- All tools return structured JSON, not plain text
- `submit_theorem` returns immediately with job_id -- never block for proof
- `get_proof_status` is the polling interface; poll every 10-30s
- Error messages must be actionable: include Lean error, failed tactic, hint

### Lean file safety
- Agents may only fill `sorry` -- never modify theorem statements
- Hash theorem statements before/after each edit; reject if changed
- Log SECURITY warning on tamper attempt

## Windows path notes

Running on Goliath (Windows). Always use `pathlib.Path`, never string concatenation.

- elan: `C:\Users\sandr\.elan\bin\lean.exe`
- Workspace: `D:\Dev\repos\leanforge-mcp\workspace\`
- SQLite: `D:\Dev\repos\leanforge-mcp\data\jobs.db`
- Logs: `D:\Dev\repos\leanforge-mcp\logs\leanforge.log`

## Testing

```powershell
uv run ruff check src\
uv run ruff format --check src\
uv run pytest tests\ -v
```

## Do not

- Modify theorem statements in LLM edits -- reject and log
- Hardcode API keys -- config.toml only
- Block the FastMCP event loop -- all Lean/LLM calls must be async
- Assume Lean is on PATH -- always use the configured absolute path
- Write to `workspace\` from tool handlers -- go through job_manager

## Repo hygiene (fleet rules, added 2026-11-16)

- **Line endings: LF only.** `.gitattributes` enforces `eol=lf`; do not write CRLF into any tracked file except `.ps1` / `.bat`. If a tool writes CRLF, normalise before committing.
- **No em dash (U+2014) anywhere**, in any file type. Use a plain hyphen or restructure the sentence.
- **Single trunk.** Work on `main`. No long-lived agent branches, no leftover WIP branches. If a branch is unavoidable, merge or delete it in the same session.
- **Checkpoint before batch edits**, commit in small batches, and add an entry to `mcp-central-docs/operations/session-log/` when done.

## Acceptance oracle (added 2026-11-16) - read before touching the proof loop

"Compiles without `sorry`" is not the acceptance criterion. A candidate is a proof only if all of these hold:

1. `audit.forbidden_additions(original, candidate)` is empty (lexical guard, before compiling).
2. It compiles without errors and without `sorry`.
3. `audit.compare(baseline, facts, final=True)` is empty (Lean-side audit of statements, definitions, axioms).

Rules for anyone changing `core/agent.py`, `core/runner.py`, `core/audit.py`, `core/hammer.py`:

- Never add a path that marks a job `complete` without step 3. That includes hammer results and any future "fast path".
- A rejected edit is discarded; the loop continues from the previous file. Do not keep building on a file the audit rejected.
- The audit block and `-D` options are appended by leanforge. Nothing the model writes may be able to influence them (the per-compile nonce exists for that reason).
- When you add an exploit you found, add it to `tests/test_oracle.py` (stub) and `tests/test_oracle_live.py` (real compiler) first, then fix it.
- `agent.audit = false` exists for debugging only. Jobs run that way record `"audit": "disabled"` and must not be reported as verified.
- Compile timings: about 30 s per compile warm, 2 to 3 minutes cold (the "default 30s" above is stale; `compile_timeout` is 300).
- Live checks: `$env:LEANFORGE_LIVE = "1"; uv run pytest tests/test_oracle_live.py -q` (about 10 minutes).
