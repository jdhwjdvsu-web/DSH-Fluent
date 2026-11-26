"""FastMCP facade for the persistent single-worker Fluent Job service."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Any

from fastmcp import FastMCP

from dsh_fluent.resources import ResourcePolicy, SingleWorkerResourceGuard

from .fluent_worker import FluentJobExecutor
from .job_service import SingleWorkerJobService
from .job_store import JobStore
from .material_admission import admit_material_job


def create_server(jobs_root: str | Path) -> FastMCP:
    root = Path(jobs_root)
    guard = SingleWorkerResourceGuard(
        root,
        ResourcePolicy(
            max_workers=1,
            minimum_free_disk_gb=float(os.getenv("DSH_FLUENT_MIN_FREE_DISK_GB", "2")),
            minimum_available_memory_gb=float(
                os.getenv("DSH_FLUENT_MIN_AVAILABLE_MEMORY_GB", "2")
            ),
            trial_timeout_seconds=float(
                os.getenv("DSH_FLUENT_TRIAL_TIMEOUT_SECONDS", "3600")
            ),
            campaign_timeout_seconds=float(
                os.getenv("DSH_FLUENT_CAMPAIGN_TIMEOUT_SECONDS", "86400")
            ),
            trial_budget=int(os.getenv("DSH_FLUENT_TRIAL_BUDGET", "50")),
        ),
    )
    service = SingleWorkerJobService(
        JobStore(root), FluentJobExecutor(), resource_guard=guard,
        admission=lambda spec: admit_material_job(spec, root),
    )
    mcp = FastMCP("DSH Fluent Job Service")

    @mcp.tool
    async def submit_job(job_spec: dict[str, Any]) -> dict[str, Any]:
        """Persist a validated Job and return its stable id immediately."""

        return await service.submit_job(job_spec)

    @mcp.tool
    def job_status(job_id: str) -> dict[str, Any]:
        """Return the persisted Job state after reconnect or restart."""

        return service.job_status(job_id)

    @mcp.tool
    def job_result(job_id: str) -> dict[str, Any]:
        """Return the terminal result when it is available."""

        return service.job_result(job_id)

    @mcp.tool
    async def cancel_job(job_id: str) -> dict[str, Any]:
        """Return cancelled=true only after the worker confirms it stopped."""

        return await service.cancel_job(job_id)

    @mcp.tool
    async def recover_job(job_id: str) -> dict[str, Any]:
        """Observe local termination and record proof; never retry a Job."""
        return await service.recover_job(job_id)

    @mcp.tool
    def worker_health() -> dict[str, Any]:
        """Report the single worker, queue, persistence, and startup recovery state."""

        return service.worker_health()

    return mcp


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the independent Fluent Job MCP")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18001)
    parser.add_argument(
        "--jobs-root",
        required=True,
        help="Explicit writable Job directory; no legacy/AppData workspace is selected",
    )
    args = parser.parse_args(argv)
    create_server(args.jobs_root).run(
        transport="http", host=args.host, port=args.port, path="/mcp"
    )


if __name__ == "__main__":
    main()
