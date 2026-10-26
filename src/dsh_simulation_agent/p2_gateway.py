"""Existing MCP/Worker integration. Only preflight may open a read-only copy."""
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from fastmcp import Client
from dsh_fluent.controlled_load_attestation import AttestationValidator
from dsh_fluent.execution_validation import digest
from dsh_fluent.metric_catalog import resolve_metrics
from dsh_fluent.parameter_rules import resolve_parameters


def file_sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def value(result):
    data = getattr(result, "data", None)
    if not isinstance(data, dict):
        data = next((json.loads(item.text) for item in result.content if getattr(item, "text", None)), {})
    if getattr(result, "is_error", False) or data.get("status") == "error":
        raise RuntimeError("MCP_OPERATION_FAILED:" + str(data.get("error_code", "UNKNOWN")))
    return data


class Gateway:
    def __init__(self, spec):
        self.spec = spec

    async def rpc(self, name, arguments=None, *, worker=False):
        endpoint = self.spec.connection.job_endpoint if worker else self.spec.connection.endpoint
        async with Client(endpoint, timeout=15) as client:
            return value(await client.call_tool(name, arguments or {}))

    async def health(self):
        result = {}
        for key, worker, name in (("mcp", False, "session_status"), ("worker", True, "worker_health")):
            try:
                result[key] = {"reachable": True, "value": await self.rpc(name, worker=worker)}
            except Exception as exc:
                result[key] = {"reachable": False, "error_type": type(exc).__name__}
        return result

    async def preflight(self, output):
        """Fresh controlled Case load + existing fixed read-only snapshot tool; no iterate."""
        spec = self.spec
        case = spec.connection.connect_kwargs["case_file_name"]
        if file_sha(case) != spec.connection.baseline_sha256:
            raise PermissionError("CASE_HASH_CHANGED")
        guard = spec.solver.thermal_guard
        if guard and file_sha(guard["data_file"]) != guard["data_sha256"]:
            raise PermissionError("DATA_HASH_CHANGED")
        owned = False
        async with Client(spec.connection.endpoint, timeout=300) as client:
            before = value(await client.call_tool("session_status", {}))
            if before.get("connected") is not False:
                raise PermissionError("P2_MCP_ALREADY_HAS_SESSION")
            try:
                connected = value(await client.call_tool("connect", {"connect_kwargs": spec.connection.connect_kwargs}, timeout=300))
                if connected.get("status") != "ok":
                    raise RuntimeError("CONTROLLED_CONNECT_FAILED")
                owned = True
                snapshot = value(await client.call_tool("read_only_model_snapshot", {}, timeout=180))
                status = value(await client.call_tool("session_status", {}))
                proof = status.get("controlled_load_attestation")
                if not AttestationValidator.valid(proof, status, target_case_path=case,
                    target_case_sha256=spec.connection.baseline_sha256, mcp_endpoint=spec.connection.endpoint):
                    raise PermissionError("LIVE_CASE_IDENTITY_NOT_CONFIRMED")
                signature = snapshot["signature"]
                params = resolve_parameters(signature)
                metrics = resolve_metrics(signature)
                bindings, errors = [], []
                for parameter in spec.parameters:
                    matched = [p for p in params if (p.collection_path, p.object_name, p.property_path) ==
                               (parameter.collection_path, parameter.object_name, parameter.property_path)]
                    if len(matched) != 1 or matched[0].unit != parameter.unit:
                        errors.append("NATIVE_PARAMETER_BINDING_UNKNOWN:" + parameter.name)
                    else:
                        bindings.append({"name": parameter.name, "scanned": asdict(matched[0])})
                report_bindings = []
                for report in spec.reports:
                    matched = [m for m in metrics if m.kind == report.kind and m.report_type == report.report_type
                        and m.field_name == report.field_name and set(m.locations) == set(report.locations)]
                    if not matched or not report.unit or not any(m.unit == report.unit for m in matched):
                        errors.append("REPORT_BINDING_OR_UNIT_UNKNOWN:" + report.name)
                    else:
                        report_bindings.append({"name": report.name, "scanned_metric": matched[0].public_dict()})
                record = {"status": "PASS" if not errors else "BLOCKED", "errors": errors,
                    "observed_utc": datetime.now(timezone.utc).isoformat(), "source": "LIVE_CONTROLLED_READ_ONLY",
                    "case_sha256": file_sha(case), "data_sha256": guard["data_sha256"] if guard else None,
                    "mcp_endpoint": spec.connection.endpoint, "status_observation": status,
                    "parameter_bindings": bindings, "report_bindings": report_bindings,
                    "signature_sha256": digest(signature), "signature": signature,
                    "solver_initialized": False, "solver_iterations": 0, "case_written": False}
                profile = {"profile": {"case_file": case, "case_sha256": file_sha(case),
                    "fluent_version": signature.get("fluent_version"), "dimension": spec.connection.connect_kwargs.get("dimension"),
                    "signature": signature, "signature_sha256": digest(signature),
                    "parameter_candidates": [asdict(p) for p in params], "metric_candidates": [asdict(m) for m in metrics]}}
                output = Path(output)
                output.mkdir(parents=True, exist_ok=True)
                (output / "preflight.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
                (output / "model-snapshot.json").write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
                return record
            finally:
                if owned:
                    await client.call_tool("disconnect", {}, timeout=60)
