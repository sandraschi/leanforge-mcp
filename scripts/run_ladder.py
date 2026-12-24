"""Run the difficulty ladder (benchmarks/ladder/ladder.json) through the real Runner.

Same code path as the `submit_theorem` MCP tool: baseline audit, hammer pass,
parallel subagents, acceptance audit. Every problem becomes a normal job in
jobs.db (description "ladder:<id>"), which scripts/proof_gallery.py reads.

    uv run python scripts/run_ladder.py --model goedel8 --agents 2 --turns 6
    uv run python scripts/run_ladder.py --only nesbitt,nicomachus

Tier 1 is overridden to the given local Ollama model in whole-proof mode and
escalation is switched off, so a run costs nothing but electricity.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from leanforge_mcp.core.config import LLMTierConfig, load_config
from leanforge_mcp.core.job_manager import JobManager
from leanforge_mcp.core.lean_client import LeanClient
from leanforge_mcp.core.runner import Runner


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="goedel8", help="Ollama model for tier 1 (whole-proof mode)")
    ap.add_argument("--agents", type=int, default=2)
    ap.add_argument("--turns", type=int, default=6)
    ap.add_argument("--ladder", default="ladder", help="problem file in benchmarks/ladder: ladder or ladder-hard")
    ap.add_argument("--only", default="", help="comma-separated problem ids")
    ap.add_argument("--no-hammer", action="store_true")
    args = ap.parse_args()

    cfg = load_config(ROOT / "config.toml")
    cfg.llm.tier1 = LLMTierConfig(
        provider="ollama",
        model=args.model,
        base_url="http://localhost:11434/v1",
        max_tokens=12000,
        temperature=0.6,
        timeout=1800,
        retries=1,
        mode="whole",
    )
    cfg.agent.max_tier = 1
    cfg.agent.escalate_to_tier2_after = 10**6
    cfg.agent.hammer = not args.no_hammer

    ladder = json.loads((ROOT / "benchmarks" / "ladder" / f"{args.ladder}.json").read_text(encoding="utf-8"))
    wanted = {s for s in args.only.split(",") if s}
    problems = [p for p in ladder["problems"] if not wanted or p["id"] in wanted]

    jobs = JobManager(Path(cfg.database.path))
    await jobs.init()
    lean = LeanClient(
        lake_path=Path(cfg.lean.lake_path),
        workspace_dir=Path(cfg.lean.workspace_dir),
        timeout=cfg.lean.compile_timeout,
        compile_semaphore=asyncio.Semaphore(max(2, args.agents)),
    )
    runner = Runner(config=cfg, job_manager=jobs, lean=lean)

    out_rows = []
    for p in problems:
        t = time.monotonic()
        job_id = await runner.start_job(
            lean_source=p["lean"],
            description=f"ladder:{p['id']}",
            tier=1,
            parallel_agents=args.agents,
            max_turns=args.turns,
        )
        while True:
            await asyncio.sleep(5)
            job = await jobs.get_job(job_id)
            if job and job.status in ("complete", "failed", "cancelled"):
                break
        stats = job.stats_dict
        row = {
            "id": p["id"],
            "job_id": job_id,
            "status": job.status,
            "solved_by": stats.get("solved_by"),
            "repairs": stats.get("repairs"),
            "wall_s": round(time.monotonic() - t, 1),
            "llm_calls": stats.get("llm_calls"),
            "completion_tokens": stats.get("completion_tokens"),
            "axioms": stats.get("axioms"),
            "failures": stats.get("failures"),
        }
        out_rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)

    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    out = (
        ROOT
        / "benchmarks"
        / "ladder"
        / f"results-{'hard-' if args.ladder == 'ladder-hard' else ''}{stamp}-{args.model.replace(':', '_')}.json"
    )
    out.write_text(
        json.dumps(
            {"ladder": args.ladder, "model": args.model, "agents": args.agents, "turns": args.turns, "rows": out_rows},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print("WROTE", out)
    print("DONE")


if __name__ == "__main__":
    asyncio.run(main())
