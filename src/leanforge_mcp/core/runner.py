"""
Job runner: fire-and-forget orchestration tying together
JobManager, LeanClient, LLMClient, and the agent loop.

The Runner is created in the server lifespan and stored in FastMCP's lifespan
context under the key "runner". Tool handlers retrieve it via get_runner(ctx).
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Protocol

from leanforge_mcp.core import hammer
from leanforge_mcp.core.agent import Oracle, run_parallel_agents
from leanforge_mcp.core.audit import ConstFact, axioms_summary, compare, forbidden_additions
from leanforge_mcp.core.config import Config
from leanforge_mcp.core.job_manager import JobManager
from leanforge_mcp.core.lean_client import LeanClient
from leanforge_mcp.core.lean_lexer import extract_signatures
from leanforge_mcp.core.llm_client import Budget, LLMClient

logger = logging.getLogger(__name__)


class JobEventSink(Protocol):
    """Structural interface for live job-event publishers (webapp JobEventBus)."""

    def publish_job_status(self, job_id: str, status: str, **extra) -> None: ...
    def publish_attempt(
        self,
        job_id: str,
        agent_index: int,
        turn: int,
        compiler_output: str,
        model: str,
        success: bool,
        **extra,
    ) -> None: ...


# Process-level fallback set by the server lifespan. The lifespan-context
# route through mounted child routers is fragile across fastmcp versions
# (a child's empty lifespan dict short-circuits the parent fallback), so the
# server lifespan also anchors the Runner here. Single process, single Runner.
_runner_fallback: Runner | None = None


def set_runner_fallback(runner: Runner | None) -> None:
    """Called by the server lifespan on startup (and with None on shutdown)."""
    global _runner_fallback
    _runner_fallback = runner


class Runner:
    """
    Holds shared LeanClient, JobManager, config, and the live task registry.
    One instance per server process, stored in FastMCP lifespan context.
    """

    def __init__(
        self,
        config: Config,
        job_manager: JobManager,
        lean: LeanClient,
        event_bus: JobEventSink | None = None,
    ):
        self.config = config
        self.jobs = job_manager
        self.lean = lean
        self._tasks: dict[str, asyncio.Task] = {}
        self._event_bus = event_bus

    def _make_llm(self, start_tier: int, budget: Budget | None = None) -> LLMClient:
        """Factory producing a fresh LLMClient starting at the requested tier.

        All subagents of one job share `budget`. Automatic escalation stops
        at agent.max_tier; a job that explicitly starts higher may stay there.
        """
        return LLMClient(
            config=self.config.llm,
            start_tier=start_tier,
            escalate_to_tier2_after=self.config.agent.escalate_to_tier2_after,
            escalate_to_tier3_after=self.config.agent.escalate_to_tier3_after,
            max_tier=max(self.config.agent.max_tier, start_tier),
            budget=budget,
        )

    async def _hammer(
        self, lean_source: str, oracle: Oracle
    ) -> tuple[str | None, str, dict, dict[str, ConstFact] | None]:
        """Zero-token pass: let Lean's own `try?` propose a tactic for every
        `sorry` (core/hammer.py), apply the proposals, and audit the result.

        Returns (proof, start_source, info, facts). proof is the finished file
        when the proposals close everything and the audit passes, else None.
        start_source is the best audited partial file to hand to the agents
        (the original when nothing helped).
        """
        info: dict = {"ran": True, "suggestions": 0, "compiles": 1, "solved": False}
        decl_names = {s.name for s in extract_signatures(oracle.original) if s.name}
        probe = await self.lean.compile(lean_source, options=hammer.OPTIONS)
        blocks = hammer.parse_suggestions(probe.warnings, forbidden_names=decl_names)
        info["suggestions"] = sum(len(r.groups) for r in blocks)
        start = lean_source
        if not info["suggestions"]:
            return None, start, info, None
        open_before = len(hammer.sorry_positions(lean_source))
        for pick in range(hammer.MAX_PICKS):
            applied = hammer.apply_suggestions(lean_source, blocks, pick)
            if applied is None:
                break
            candidate, used = applied
            if forbidden_additions(oracle.original, candidate):
                continue
            info["compiles"] += 1
            res = await self.lean.compile(candidate, audit=True)
            if compare(oracle.baseline, res.facts, final=res.proven):
                continue
            if res.proven:
                info.update(solved=True, tactics=used)
                return candidate, candidate, info, res.facts
            if (
                not res.errors
                and len(hammer.sorry_positions(candidate)) < open_before
                and not any(hammer.references_names(t, decl_names) for t in used)
                and start is lean_source
            ):
                start = candidate
                info["partial"] = used
        return None, start, info, None

    async def start_job(
        self,
        lean_source: str,
        description: str,
        tier: int,
        parallel_agents: int,
        max_turns: int,
    ) -> str:
        """Persist a job record and launch the background search task."""
        job_id = await self.jobs.create_job(
            lean_source=lean_source,
            description=description,
            tier_config={"start_tier": tier},
            parallel_agents=parallel_agents,
            max_turns=max_turns,
        )
        task = asyncio.create_task(
            self._run(job_id, lean_source, tier, parallel_agents, max_turns),
            name=f"job-{job_id[:8]}",
        )
        self._tasks[job_id] = task
        task.add_done_callback(lambda _: self._tasks.pop(job_id, None))
        return job_id

    async def _run(
        self,
        job_id: str,
        lean_source: str,
        tier: int,
        parallel_agents: int,
        max_turns: int,
    ) -> None:
        await self.jobs.set_running(job_id)
        self._pub(job_id, "running")
        started = time.monotonic()
        cfg = self.config.agent
        budget = Budget(max_cost_usd=cfg.max_cost_usd)
        # Measured facts about this run, stored on the job (jobs.stats) and
        # returned by get_proof_status. Nothing here is an estimate.
        stats: dict = {"audit": "enabled" if cfg.audit else "disabled"}
        failures: list[str] = []

        async def on_attempt(agent_index, turn, src, output, model, success):
            await self.jobs.record_attempt(job_id, agent_index, turn, src, output, model, success)
            self._pub_attempt(job_id, agent_index, turn, output, model, success)

        async def is_cancelled() -> bool:
            return await self.jobs.is_cancel_requested(job_id)

        async def save_stats() -> None:
            stats["wall_s"] = round(time.monotonic() - started, 1)
            stats.update(budget.as_dict())
            if failures:
                stats["failures"] = failures[:8]
            try:
                await self.jobs.merge_stats(job_id, stats)
            except Exception:
                logger.exception("Job %s: could not store stats", job_id)

        try:
            oracle: Oracle | None = None
            source = lean_source
            if cfg.audit:
                # Baseline: what Lean says about the file as submitted. Also
                # catches an ill-formed statement before a single token is spent.
                base = await self.lean.compile(lean_source, audit=True)
                if base.errors or base.facts is None:
                    reason = (
                        "Lean could not read one of its library files. Your theorem was not checked; try again later."
                        if getattr(base, "unreadable", False)
                        else "The submitted file does not compile (fix the statement first)."
                        if base.errors
                        else "The acceptance audit could not run on the submitted file."
                    )
                    failures.append(reason)
                    stats["baseline_error"] = base.error_message[:2000]
                    await on_attempt(
                        -1, 0, lean_source, f"BASELINE_FAILED: {reason}\n{base.error_message[:3000]}", "lean", False
                    )
                    await save_stats()
                    await self.jobs.set_failed(job_id)
                    self._pub(job_id, "failed")
                    return
                oracle = Oracle(original=lean_source, baseline=base.facts)
                if base.proven:
                    # Nothing left to prove; still subject to the axiom check.
                    violations = compare(base.facts, base.facts, final=True)
                    stats["axioms"] = axioms_summary(base.facts)
                    if violations:
                        failures.extend(violations)
                        await save_stats()
                        await self.jobs.set_failed(job_id)
                        self._pub(job_id, "failed")
                        return
                    stats.update(solved_by="already proven", audit="passed")
                    await save_stats()
                    await self.jobs.set_complete(job_id, lean_source)
                    self._pub(job_id, "complete")
                    return

            if cfg.hammer and oracle is not None:
                proof, source, hinfo, hfacts = await self._hammer(lean_source, oracle)
                stats["hammer"] = hinfo
                if proof is not None:
                    await on_attempt(-1, 0, proof, "(no errors)", "hammer", True)
                    stats.update(solved_by="hammer", audit="passed", axioms=axioms_summary(hfacts))
                    await save_stats()
                    await self.jobs.set_complete(job_id, proof)
                    self._pub(job_id, "complete")
                    return

            result = await run_parallel_agents(
                source=source,
                llm_factory=lambda: self._make_llm(tier, budget),
                lean=self.lean,
                n_agents=parallel_agents,
                max_turns=max_turns,
                on_attempt=on_attempt,
                is_cancelled=is_cancelled,
                oracle=oracle,
                failures=failures,
            )
        except asyncio.CancelledError:
            await save_stats()
            await self.jobs.set_cancelled(job_id)
            self._pub(job_id, "cancelled")
            logger.info("Job %s cancelled", job_id)
            raise
        except Exception as exc:
            logger.exception("Job %s crashed", job_id)
            failures.append(f"internal error: {exc}")
            await save_stats()
            await self.jobs.set_failed(job_id)
            self._pub(job_id, "failed")
            return

        if result and result.proven:
            stats["solved_by"] = "agent"
            stats["repairs"] = result.repairs
            if oracle is not None:
                stats.update(audit="passed", axioms=axioms_summary(result.facts))
        await save_stats()

        if result and result.proven:
            await self.jobs.set_complete(job_id, result.final_source)
            self._pub(job_id, "complete")
        elif await self.jobs.is_cancel_requested(job_id):
            # Cross-process cancel (P1-6): every subagent independently
            # observed the polled flag and returned non-proven, so
            # run_parallel_agents fell through to its normal "no winner"
            # path rather than raising CancelledError. Attribute the
            # terminal status correctly regardless of which process set
            # the flag or which process is finishing this job.
            await self.jobs.set_cancelled(job_id)
            self._pub(job_id, "cancelled")
            logger.info("Job %s cancelled (cross-process request)", job_id)
        else:
            await self.jobs.set_failed(job_id)
            self._pub(job_id, "failed")

    def _pub(self, job_id: str, status: str, **kw):
        if self._event_bus:
            self._event_bus.publish_job_status(job_id, status, **kw)

    def _pub_attempt(
        self,
        job_id: str,
        agent_index: int,
        turn: int,
        output: str,
        model: str,
        success: bool,
    ):
        if self._event_bus:
            self._event_bus.publish_attempt(
                job_id,
                agent_index,
                turn,
                output,
                model,
                success,
            )

    async def cancel(self, job_id: str) -> bool:
        """Cancel a running job (docs/ASSESSMENT_2026-06-24.md P1-6).

        Same-process fast path: if this process's own Runner has the live
        asyncio.Task (the job was started here), cancel it directly --
        immediate, via the existing CancelledError path in _run.

        Cross-process path: ALWAYS also set the DB cancel_requested flag
        when the job exists and is in a cancellable state, regardless of
        whether a local task was found. Whichever process actually owns
        the job polls this flag once per turn (see is_cancelled in _run)
        and will stop within one turn. Returns True whenever the request
        was meaningfully recorded (local cancel fired, OR the job exists
        and was queued/running) -- callers should treat True as "the
        cancellation will take effect", not "it already has".
        """
        task = self._tasks.get(job_id)
        if task and not task.done():
            task.cancel()
            await self.jobs.request_cancel(job_id)
            return True

        job = await self.jobs.get_job(job_id)
        if job is None or job.status not in ("queued", "running"):
            return False

        await self.jobs.request_cancel(job_id)
        return True


def get_runner(ctx) -> Runner:
    """
    Retrieve the Runner. Tools live on mounted child routers, so this tries,
    in order:
      1. This server's own lifespan dict (ctx.lifespan_context) -- works when
         a tool is registered directly on the parent server.
      2. The session's request-context lifespan dict -- the parent's lifespan
         for mounted children. NOTE: ctx.lifespan_context does NOT fall back
         here when the child's lifespan yielded an empty dict (verified
         against installed fastmcp; see tests/test_server_integration.py).
      3. The process-level fallback set by the server lifespan.
    """
    try:
        runner = ctx.lifespan_context.get("runner")
        if runner is not None:
            return runner
    except AttributeError:
        pass
    try:
        rc = ctx.request_context
        if rc is not None:
            lc = getattr(rc, "lifespan_context", None)
            if isinstance(lc, dict):
                runner = lc.get("runner")
                if runner is not None:
                    return runner
    except (AttributeError, ValueError):
        pass
    if _runner_fallback is not None:
        return _runner_fallback
    raise RuntimeError("Runner not found in lifespan context. Server may not have completed startup.")
