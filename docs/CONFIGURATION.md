# Configuration

leanforge-mcp reads `config.toml` from the repo root. Copy `config.example.toml`
to get started. API keys are never stored in `config.toml`: pass them as
environment variables (via Claude Desktop's `env` block or your shell), or point
a tier at a key file with `api_key_file` (see [API keys](#api-keys)).

Unknown keys in a section are ignored, so an older `config.toml` keeps loading
after an upgrade; new keys then take the defaults below.

---

## [lean]

| Key | Default | Description |
|-----|---------|-------------|
| `lake_path` | `~/.elan/bin/lake.exe` | Path to `lake.exe`. The Lake environment (`LEAN_PATH` etc.) is resolved once with `lake env`, then `lean` is invoked directly; `lake env lean` per compile is the fallback. |
| `workspace_dir` | `<repo>/workspace/leanforge_workspace` | Lake project with Mathlib dependency and cached oleans. One-time setup required. On Goliath the active workspace is `workspace/lf435` (Lean and Mathlib 4.35). |
| `compile_timeout` | `120` | Seconds before a Lean compile is killed, together with its child processes. A cold first `import Mathlib` can take 2 to 3 minutes; 300 is a safer value. A timeout never triggers the automatic workspace repair. |
| `max_concurrent_compiles` | `4` | Cap on parallel Lean processes. Each loads Mathlib (about 3 GB RAM). |
| `retain_workspace` | `false` | Keep temp `.lean` files after a job. Temp files live in `<workspace>/.lf_tmp/`; stale ones (older than an hour) are swept at startup. |
| `verify_timeout` | `600` | Per-stage seconds for `verify_proof` (build, export, each checker get this budget). |
| `external_checkers` | `["con-leche", "con-ron"]` | Checker binaries run by `verify_proof`, resolved from the toolchain's `bin/` dir. Needs Lean 4.35+. |
| `verify_lib` | `"LeanforgeWorkspace"` | Lake lib the temp verify module is built under. |

---

## [database]

| Key | Default | Description |
|-----|---------|-------------|
| `path` | `<repo>/data/jobs.db` | SQLite database path. Parent directory is created automatically. |

---

## [agent]

| Key | Default | Description |
|-----|---------|-------------|
| `parallel_agents` | `4` | Default number of independent subagents per job. Can be overridden per job via `submit_theorem`. |
| `max_turns` | `100` | Default turn budget per subagent. |
| `escalate_to_tier2_after` | `20` | Turn at which a subagent moves from tier 1 to tier 2. |
| `escalate_to_tier3_after` | `60` | Turn at which a subagent moves from tier 2 to tier 3. |
| `max_tier` | `2` | Highest tier automatic escalation may reach. Tier 3 is about 100 times the price of tier 2, so it is used only when a job explicitly starts there or this is raised to 3. Tiers without a usable key are skipped. |
| `max_cost_usd` | `1.0` | Hard cost cap per job in USD, shared by all subagents and checked before every LLM call. `0` means no cap. A job that hits it stops cleanly and records the spend. |
| `hammer` | `true` | Zero-token pass before any LLM call: Lean's own `try?` (via `autoTry.onSorry`, Lean 4.33+) proposes tactics for every `sorry`; if they close the file and pass the audit, the job is done without an LLM. |
| `audit` | `true` | Acceptance audit (`core/audit.py`): a lexical guard before compiling (no new axioms, instances, `#eval`, `native_decide`, imports and similar) and a Lean-side check of statements, definitions and axioms on every candidate. Turning it off brings back the 2026-11-02 exploits; such jobs record `"audit": "disabled"` and must not be reported as verified. |

---

## [llm.tier1], [llm.tier2], [llm.tier3]

All three tiers accept the same keys:

| Key | Default (tier 1) | Description |
|-----|---------|-------------|
| `provider` | `ollama` | `ollama` or `openai_compat` (OpenAI chat-completions protocol: DeepSeek, vLLM, llama.cpp, LM Studio, OpenRouter) or `anthropic`. |
| `model` | `qwen3.8:27b` | Model id as the provider expects it. |
| `base_url` | `http://localhost:11434/v1` | For Ollama the `/v1` suffix is required. |
| `api_key_env` | `""` | Name of the env var holding the key. |
| `api_key_file` | `""` | File holding the key (first line, `~` expanded). Used when the env var is unset. |
| `max_tokens` | `4096` | Output limit per call. Prover models in `whole` mode need 8000 to 12000. |
| `temperature` | `0.7` | -- |
| `price_in`, `price_out` | `0.0` | USD per 1M input/output tokens, for the job cost meter and `max_cost_usd`. `0` for local models. |
| `timeout` | `300` | Seconds before one LLM call is abandoned. A 32B model on a 24 GB card can need far more; give local prover tiers 1200 to 1800. |
| `retries` | `2` | Retries after a timeout or transient error. Auth, bad-request and unknown-model errors are not retried. |
| `mode` | `edit` | Prompt protocol. `edit`: one search-replace block per call (general chat and coding models). `whole`: the model writes a proof plan and then the complete file (dedicated prover models such as Goedel-Prover-V2). Both go through the same guards and audit. |

### Shipped defaults

| Tier | Provider / model | Key | Price (USD per 1M in/out) |
|---|---|---|---|
| 1 | Ollama, `qwen3.8:27b`, `edit` | none | 0 |
| 2 | DeepSeek, `deepseek-flash`, `https://api.deepseek.com` | `DEEPSEEK_API_KEY` | 0.15 / 0.60 |
| 3 | Anthropic, `claude-fable-5-2`, temperature 1.0 | `ANTHROPIC_API_KEY` | 10 / 50 |

Notes:

- `deepseek-flash` always points at DeepSeek's newest Flash checkpoint
  (V4.1-Flash-1214 since 2026-12-14). DeepSeek's prices above are off-peak
  cache-miss rates; peak hours are double. Setting the peak rates (0.30 / 1.20)
  makes the cost cap err on the safe side.
- Use the plain DeepSeek id (`deepseek-flash`). The `deepseek/...` prefix is
  OpenRouter's convention and is rejected by api.deepseek.com.
- Thinking-capable models may return their answer in a separate `reasoning`
  field; leanforge reads both.

### Local prover model (tier 1, whole mode)

Goedel-Prover-V2 writes whole proofs and should run in `whole` mode. Serve it
through the plain ChatML Modelfile in `benchmarks/ollama/goedel8.Modelfile`
(the GGUF's stock "thinking" template returned empty or degenerate answers
through Ollama's OpenAI endpoint, observed 2026-11-21):

```powershell
ollama create goedel8 -f benchmarks\ollama\goedel8.Modelfile
```

```toml
[llm.tier1]
provider = "ollama"
model = "goedel8"
base_url = "http://localhost:11434/v1"
mode = "whole"
max_tokens = 12000
timeout = 1800
```

On an RTX 4090 the 8B model at Q8 runs fully on the GPU at about 55 tokens/s.
The 32B model at Q4 with a 20k context spilled to the CPU and ran at about
3.6 tokens/s (measured 2026-11-21).

---

## [server]

| Key | Default | Description |
|-----|---------|-------------|
| `transport` | `stdio` | Use `stdio` for Claude Desktop. `http` for the webapp backend. |
| `host` | `127.0.0.1` | Bind address for HTTP transport. |
| `port` | `8765` | Port for HTTP transport. The webapp backend uses its own port (10867). |

---

## [logging]

| Key | Default | Description |
|-----|---------|-------------|
| `level` | `INFO` | Python logging level: `DEBUG`, `INFO`, `WARNING`, `ERROR`. |
| `log_file` | `<repo>/logs/leanforge.log` | Log file path. Parent directory is created automatically. |

---

## API keys

A tier's key is looked up in this order:

1. the environment variable named by `api_key_env`;
2. the first line of the file named by `api_key_file`.

If neither yields a key the tier counts as unavailable: escalation skips it and
a job that starts there moves to the nearest usable tier. Keys are never
logged; error messages name only the sources that were tried.

### Key file (shared with other tools)

```toml
[llm.tier2]
api_key_env = "DEEPSEEK_API_KEY"
api_key_file = "~/.secrets/deepseek"
```

This is the same file OpenCode reads (`{file:~/.secrets/deepseek}`), so one key
serves both without copying the secret into the environment.

### Environment variables

In `claude_desktop_config.json`:
```json
{
  "mcpServers": {
    "leanforge": {
      "env": {
        "DEEPSEEK_API_KEY": "sk-...",
        "ANTHROPIC_API_KEY": "sk-ant-..."
      }
    }
  }
}
```

In PowerShell (session only):
```powershell
$env:DEEPSEEK_API_KEY = "sk-..."
```

Permanently (user scope):
```powershell
[System.Environment]::SetEnvironmentVariable("DEEPSEEK_API_KEY", "sk-...", "User")
```

The monthly API credits that come with Claude Max, Ultra and Team plans (claimed
by linking a Claude Console organization) can fund an `ANTHROPIC_API_KEY` for
tier 3.
