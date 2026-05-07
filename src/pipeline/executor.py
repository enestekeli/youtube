"""
Pipeline step executor with run/step status logging.
"""

from __future__ import annotations

import json
import time
from typing import Iterable

from loguru import logger

from database.run_registry import RunRegistry
from pipeline.context import PipelineContext


class PipelineStep:
    name: str = "unnamed"
    description: str = "Running step"

    async def run(self, ctx: PipelineContext) -> dict:
        raise NotImplementedError


class PipelineExecutor:
    def __init__(self, steps: Iterable[PipelineStep], run_registry: RunRegistry):
        self.steps = list(steps)
        self.run_registry = run_registry

    async def run(self, ctx: PipelineContext, pbar=None) -> PipelineContext:
        self.run_registry.start_run(ctx.run_id, ctx.session_id, ctx.clip_url, ctx.attempt)
        step_durations = dict(ctx.get("step_durations", {}) or {})
        completed_steps = list(ctx.get("steps_completed", []) or [])
        failed_steps = list(ctx.get("steps_failed", []) or [])

        try:
            for step in self.steps:
                if pbar:
                    pbar.set_description(step.description)

                self.run_registry.log_step(ctx.run_id, step.name, "started")
                started = time.perf_counter()

                try:
                    artifacts = await step.run(ctx)
                    elapsed = time.perf_counter() - started
                    step_durations[step.name] = float(elapsed)
                    completed_steps.append(step.name)
                    if ctx.clip_url:
                        self.run_registry.update_run_clip(ctx.run_id, ctx.clip_url)
                    self.run_registry.log_step(ctx.run_id, step.name, "done", artifacts=artifacts or {})
                except Exception as e:
                    elapsed = time.perf_counter() - started
                    step_durations[step.name] = float(elapsed)
                    failed_steps.append(step.name)
                    error_data = {
                        "message": str(e),
                        "code": getattr(e, "code", "GENERIC_ERROR"),
                        "reason": getattr(e, "reason", "Unknown"),
                        "retryable": getattr(e, "retryable", False)
                    }
                    self.run_registry.log_step(ctx.run_id, step.name, "failed", error=json.dumps(error_data, default=str))
                    ctx.update(
                        {
                            "step_durations": step_durations,
                            "steps_completed": completed_steps,
                            "steps_failed": failed_steps,
                        }
                    )
                    raise

                ctx.update(
                    {
                        "step_durations": step_durations,
                        "steps_completed": completed_steps,
                        "steps_failed": failed_steps,
                    }
                )
                if pbar:
                    pbar.update(1)

            self.run_registry.finish_run(ctx.run_id, "success")
            return ctx
        except Exception as e:
            logger.error(f"PipelineExecutor failed: {e}")
            self.run_registry.finish_run(ctx.run_id, "failed", error=str(e))
            raise
        finally:
            # Seal context after pipeline execution to prevent accidental post-run mutation.
            ctx.freeze()
