"""PoC MCP adapter: validate one packaged Fluent template without a solver."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastmcp import FastMCP
from dsh_fluent.paths import resource_root
from dsh_fluent.spec import load_experiment_spec


def inspect_template(template_id: Literal["native-agent-v3"], request_id: str) -> dict:
    """Read and validate an installed template; it is not a simulation result."""
    if template_id != "native-agent-v3":
        raise ValueError("Unknown template id")
    if str(UUID(request_id)) != request_id:
        raise ValueError("request_id must be a canonical UUID")
    path = resource_root() / "config" / "native_agent_v3.json"
    spec = load_experiment_spec(path)
    return {
        "request_id": request_id,
        "template_id": template_id,
        "template_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "task_name": spec.task_name,
        "parameter_names": [p.name for p in spec.parameters],
        "report_names": [r.name for r in spec.reports],
        "objective": {"report": spec.objective.report, "direction": spec.objective.direction},
        "status": "template_validated",
        "placeholder_template": True,
        "solver_connected": False,
        "execution_enabled": False,
    }


def create_server(audit_path: Path) -> FastMCP:
    """Expose only template inspection and record successful invocations."""
    mcp = FastMCP("DSH Fluent Read-only PoC", instructions=(
        "Inspect the packaged Fluent V3 placeholder template only. "
        "This server cannot connect to, start, stop, or modify Fluent. "
        "Template validation is not a physical or numerical validation."
    ))

    @mcp.tool(name="inspect_template", annotations={
        "readOnlyHint": True, "destructiveHint": False,
        "idempotentHint": True, "openWorldHint": False,
    })
    def inspect(template_id: Literal["native-agent-v3"], request_id: str) -> dict:
        """Validate the installed template selected by its fixed id; no arbitrary paths."""
        result = inspect_template(template_id, request_id)
        with audit_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"tool": "inspect_template", "pid": os.getpid(),
                                     "result": result}, ensure_ascii=False) + "\n")
        return result

    return mcp


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", required=True, type=Path)
    args = parser.parse_args()
    args.audit.parent.mkdir(parents=True, exist_ok=True)
    create_server(args.audit).run(transport="stdio", show_banner=False)
