"""UI-independent Fluent application use cases, reusing the validated V3 engine.

This service does not sign human approval, choose a provider, or invent a second
optimizer. It can be called by the existing Web UI and later by a DSH plugin.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from .execution_validation import validate_experiment
from .experiment_orchestrator import compile_resolved_experiment, run_resolved_optimization
from .history import atomic_json
from .optimizer import run_optimization
from .paths import ApplicationPaths
from .verification import run_independent_verification, verification_is_trusted


class SimulationApplicationService:
    def __init__(self, paths: ApplicationPaths, *, models=None, job_service=None):
        self.paths = paths
        self.models = models
        self.job_service = job_service

    def _output(self, directory: str | Path) -> Path:
        path = Path(directory).resolve()
        if path != self.paths.workspace_root and self.paths.workspace_root not in path.parents:
            raise ValueError("Run output must remain inside the configured workspace")
        return path

    async def inspect_model(self, *args, **kwargs):
        if self.models is None:
            raise RuntimeError("Model inspection service is not configured")
        return await self.models.analyze(*args, **kwargs)

    def compile_plan(self, *args, **kwargs):
        return compile_resolved_experiment(*args, **kwargs)

    def validate_execution(self, experiment, registry):
        return validate_experiment(experiment, registry)

    async def execute_resolved(self, experiment, directory, registry, *,
                               formal=None, conditions=None, native_runner_factory=None):
        # Reject approval errors before creating run artifacts or a solver.
        self.validate_execution(experiment, registry)
        output = self._output(directory)
        if formal is not None:
            if native_runner_factory is not None:
                raise ValueError("Formal workflow owns its runner configuration")
            compiled = getattr(formal, "compiled", None)
            bound_experiment = getattr(compiled, "experiment", None)
            if bound_experiment is None or self.validate_execution(bound_experiment, registry) != self.validate_execution(experiment, registry):
                raise PermissionError("Formal workflow differs from the submitted approved experiment")
            summary = await formal.run(conditions, output)
        else:
            summary = await run_resolved_optimization(experiment, output, registry,
                native_runner_factory=native_runner_factory)
        atomic_json(output / "demo_summary.json", summary)
        return summary

    async def execute_legacy(self, spec, directory, target, *, runner_factory=None,
                             verification_runner_factory=None):
        """Existing manual-spec path; caller must enforce its explicit review policy.

        Kept for migrated CLI/Python clients, not an approval-free DSH tool.
        """
        output = self._output(directory)
        options = {"runner_factory": runner_factory} if runner_factory is not None else {}
        summary = await run_optimization(spec, output, target_trials=target, **options)
        if summary.get("best_params") and isinstance(summary.get("best_value"), (int, float)):
            verify_options = ({"runner_factory": verification_runner_factory}
                              if verification_runner_factory is not None else {})
            summary["verification"] = await self.verify_candidate(spec, output,
                summary["best_params"], float(summary["best_value"]), **verify_options)
            summary["best_status"] = "BEST_VERIFIED" if verification_is_trusted(
                summary["verification"], summary["best_params"], summary["best_value"]) else "BEST_OBSERVED"
        atomic_json(output / "demo_summary.json", summary)
        return summary

    async def verify_candidate(self, spec, directory, parameters: Mapping[str, Any],
                               reference_value: float, **kwargs):
        return await run_independent_verification(spec, self._output(directory),
            parameters, reference_value, **kwargs)

    def read_results(self, directory):
        import json
        path = self._output(directory) / "demo_summary.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def get_job_status(self, job_id):
        if self.job_service is None:
            raise RuntimeError("Persistent Job service is not configured")
        return self.job_service.job_status(job_id)

    async def submit_job(self, job_spec):
        """Delegate to the existing validated, idempotent persistent worker API."""
        if self.job_service is None:
            raise RuntimeError("Persistent Job service is not configured")
        return await self.job_service.submit_job(job_spec)

    async def request_job_stop(self, job_id):
        if self.job_service is None:
            raise RuntimeError("Persistent Job service is not configured")
        # Preserve the worker's cancelled=false when a stop cannot be confirmed.
        return await self.job_service.cancel_job(job_id)
