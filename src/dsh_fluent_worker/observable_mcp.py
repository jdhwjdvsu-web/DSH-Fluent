# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Launch the upstream Fluent MCP with a read-only enriched status tool.

Execution handlers remain upstream. Disposable local headless sessions use
the public PyFluent bounded/waiting exit inside the upstream disconnect lock.
"""

from __future__ import annotations

import argparse
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from dsh_fluent.controlled_load_attestation import ControlledLoadAttestation
from dsh_fluent.observable_session_status import observe_mcp_session


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def create_server(endpoint: str = "http://127.0.0.1:18000/mcp"):
    from ansys.fluent.mcp.solve import SolveMCP

    class ObservableSolveMCP(SolveMCP):
        def _tool_session_status(self) -> None:
            @self.tool(name="session_status", description="Read-only Fluent runtime/session observation")
            async def session_status() -> dict:
                if self._active_kind is None:
                    base = {"leaf": self.leaf_name, "connected": False, "notes": ["No backend connected."]}
                    observed = await observe_mcp_session(base)
                else:
                    backend = self._backends[self._active_kind]
                    observed = await observe_mcp_session(backend.status(self.leaf_name), backend)
                ledger.observe(observed, self._backends["pyfluent"])
                return {**observed, **ledger.status_fields()}

    class Ledger:
        def __init__(self):
            self.epoch = uuid4().hex  # MCP-process epoch, never a Fluent Session ID.
            self.connection_generation = 0
            self.case_load_generation = 0
            self.context_generation = 0
            self.attestation = None
            self.solver_ref = None
            self.fluent_id = None

        def invalidate(self):
            self.context_generation += 1
            self.attestation = None
            self.solver_ref = None
            self.fluent_id = None

        def observe(self, observed, backend):
            current_id = observed.get("fluent_session_id")
            if (observed.get("connected") is not True
                or observed.get("session_identity_status") == "CONFLICT"
                or (self.fluent_id is not None and current_id != self.fluent_id)
                or (
                self.solver_ref is not None and
                backend._pyfluent._solver is not self.solver_ref
            )):
                self.invalidate()
            elif self.attestation is not None and isinstance(current_id, str) and current_id:
                self.fluent_id = current_id

        def status_fields(self):
            proof = self.attestation.to_dict() if self.attestation else None
            return {
                "mcp_server_epoch_id": self.epoch,
                "connection_generation": self.connection_generation,
                "case_load_generation": self.case_load_generation,
                "context_generation": self.context_generation,
                "no_case_mutation_since_load": proof is not None,
                "controlled_load_attestation": proof,
                "case_identity_assurance": "CONTROLLED_ATTESTED" if proof else "UNKNOWN",
                "case_identity_gate_passed": proof is not None,
                "direct_active_case_identity_available": False,
            }

    ledger = Ledger()
    server = ObservableSolveMCP(name="ansys-fluent-mcp")
    backend = server._backends["pyfluent"]
    raw_connect = backend.connect
    raw_disconnect = backend.disconnect
    raw_run_code = backend._pyfluent.run_code
    from dsh_fluent.owned_session_cleanup import bounded_exit, owned_exit_options
    cleanup_options = {}

    async def controlled_connect(**kwargs):
        nonlocal cleanup_options
        cleanup_options = {}
        ledger.connection_generation += 1
        ledger.invalidate()
        requested_at = _now()
        case_name = kwargs.get("case_file_name")
        # Only a new, headless, local launch can be attested. Attach and GUI
        # sessions cannot exclude unobserved changes to the live model.
        eligible = bool(case_name and kwargs.get("ui_mode") == "no_gui" and
                        not kwargs.get("server_info_file") and
                        not kwargs.get("ip") and not kwargs.get("case_data_file_name"))
        path = Path(case_name).resolve() if eligible else None
        before_sha = _sha256(path) if path and path.is_file() else None
        result = await raw_connect(**kwargs)
        if getattr(result, "status", None) == "ok":
            cleanup_options = owned_exit_options(kwargs)
        if getattr(result, "status", None) == "ok" and case_name:
            ledger.case_load_generation += 1
        try:
            sha_still_matches = bool(path and before_sha and _sha256(path) == before_sha)
        except OSError:
            sha_still_matches = False
        if (eligible and sha_still_matches and getattr(result, "status", None) == "ok"
                and backend.is_connected()):
            ledger.solver_ref = backend._pyfluent._solver
            ledger.fluent_id = None  # populated only from a real readback, never from the epoch
            ledger.attestation = ControlledLoadAttestation.create(
                target_case_path=str(path), target_case_sha256=before_sha,
                mcp_endpoint=endpoint, mcp_server_epoch_id=ledger.epoch,
                connection_generation=ledger.connection_generation,
                load_requested_at=requested_at, load_acknowledged_at=_now(),
                load_acknowledged=True, connected_after_load=True,
                case_load_generation=ledger.case_load_generation,
                no_case_mutation_since_load=True,
            )
        return result

    async def controlled_disconnect(*args, **kwargs):
        nonlocal cleanup_options
        ledger.invalidate()
        solver = backend._pyfluent._solver
        original_exit = getattr(solver, 'exit', None)
        if cleanup_options and callable(original_exit):
            # Upstream invokes this only after acquiring its operation lock.
            solver.exit = bounded_exit(original_exit, cleanup_options)
        try:
            return await raw_disconnect(*args, **kwargs)
        finally:
            cleanup_options = {}
            if solver is not None and callable(original_exit):
                solver.exit = original_exit

    async def mutating_code(*args, **kwargs):
        ledger.invalidate()  # arbitrary code may load Case/Data/mesh or edit settings
        return await raw_run_code(*args, **kwargs)

    backend.connect = controlled_connect
    backend.disconnect = controlled_disconnect
    backend._pyfluent.run_code = mutating_code
    for name in ("activate_component", "deactivate_component", "update_component", "refresh_component"):
        original = getattr(backend, name)

        async def invalidating_component(*args, _original=original, **kwargs):
            ledger.invalidate()
            return await _original(*args, **kwargs)

        setattr(backend, name, invalidating_component)

    @server.tool(name="read_only_model_snapshot", description="Fixed strict-read-only ModelInspector scan")
    async def read_only_model_snapshot() -> dict:
        from dsh_fluent.model_introspection import MARKER, build_introspection_code
        if not ledger.attestation or not backend.is_connected():
            return {"status": "error", "error_code": "attestation_unavailable"}
        proof = ledger.attestation
        code = build_introspection_code(strict_read_only=True)
        try:
            result = await raw_run_code(code)
            if ledger.attestation is not proof or backend._pyfluent._solver is not ledger.solver_ref:
                raise RuntimeError("Case continuity changed during strict scan")
            if getattr(result, "status", None) == "error" or getattr(result, "error_code", None):
                raise RuntimeError(getattr(result, "message", "strict scan failed"))
            for line in reversed(str(getattr(result, "stdout", "")).splitlines()):
                if line.startswith(MARKER):
                    import json
                    return {"status": "ok", "signature": json.loads(line[len(MARKER):])}
            raise RuntimeError("strict scan returned no model marker")
        except Exception as exc:
            ledger.invalidate()
            return {"status": "error", "error_code": "strict_scan_failed", "message": str(exc)}

    @server.tool(name="read_only_numerical_snapshot", description="Fixed bounded read-only public Settings numerical diagnostic snapshot; never grants writes")
    async def read_only_numerical_snapshot() -> dict:
        import asyncio
        from dsh_fluent.native_numerical_diagnostics import snapshot
        if not ledger.attestation or not backend.is_connected():
            return {"status": "error", "error_code": "attestation_unavailable"}
        proof, solver_ref = ledger.attestation, ledger.solver_ref
        lock = backend._pyfluent._lock
        try:
            await asyncio.wait_for(lock.acquire(), timeout=1.0)
        except asyncio.TimeoutError:
            return {"status": "error", "error_code": "session_busy"}
        try:
            if backend._pyfluent._solver is not solver_ref:
                raise RuntimeError("Solver reference changed before diagnostic read")
            evidence = await asyncio.to_thread(snapshot, solver_ref)
            if ledger.attestation is not proof or backend._pyfluent._solver is not solver_ref:
                raise RuntimeError("Case continuity changed during diagnostic read")
            return {"status": "ok", "snapshot": evidence,
                    "controlled_load_attestation": proof.to_dict(),
                    "direct_identity_status": "NOT_PROVEN_BY_CONFIGURATION_SNAPSHOT"}
        except Exception as exc:
            ledger.invalidate()
            return {"status": "error", "error_code": "numerical_snapshot_failed", "message": str(exc)}
        finally:
            lock.release()

    @server.tool(name="read_only_numerical_candidate", description="Fixed semantic numerical candidate and full protected Settings snapshot; no writes or CFD")
    async def read_only_numerical_candidate(role: str = "dpm_source_relaxation") -> dict:
        import asyncio
        from dsh_fluent.native_numerical_qualification import inspect_candidate
        if not ledger.attestation or not backend.is_connected():
            return {"status": "error", "error_code": "attestation_unavailable"}
        proof, solver_ref = ledger.attestation, ledger.solver_ref
        lock = backend._pyfluent._lock
        try:
            await asyncio.wait_for(lock.acquire(), timeout=1.0)
        except asyncio.TimeoutError:
            return {"status": "error", "error_code": "session_busy"}
        try:
            evidence = await asyncio.to_thread(inspect_candidate, solver_ref, role)
            if ledger.attestation is not proof or backend._pyfluent._solver is not solver_ref:
                raise RuntimeError("Case continuity changed during candidate inspection")
            return {"status": "ok", "candidate": evidence, "controlled_load_attestation": proof.to_dict()}
        except Exception as exc:
            ledger.invalidate()
            return {"status": "error", "error_code": "candidate_inspection_failed", "message": str(exc)}
        finally:
            lock.release()

    @server.tool(name="qualify_numerical_single_value", description="Reviewed fixed semantic single-value acceptance only; never initialization/iteration/Case save; source reload recovery required")
    async def qualify_numerical_single_value(role: str, value: bool | float,
            expected_snapshot_sha256: str, approval: dict) -> dict:
        import asyncio
        import json
        from dsh_fluent.native_numerical_qualification import qualify_single_value
        if not ledger.attestation or not backend.is_connected():
            return {"status": "error", "error_code": "attestation_unavailable"}
        proof, solver_ref = ledger.attestation, ledger.solver_ref
        expected = {"scope": "zero_iteration_single_value_qualification", "role": role,
                    "value": value, "source_case_sha256": proof.target_case_sha256}
        try:
            if any(approval.get(key) != val for key, val in expected.items()):
                raise ValueError("Review is not bound to this qualification scope/value/source Case")
            if not approval.get('approved_by') or not approval.get('planning_attempt_id'):
                raise ValueError("Delegated human review provenance required")
            canonical = {key: val for key, val in approval.items() if key != 'fingerprint'}
            review_sha = hashlib.sha256(json.dumps(canonical, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
            if approval.get('fingerprint') != review_sha:
                raise ValueError("Qualification review fingerprint mismatch")
        except Exception as exc:
            return {"status": "error", "error_code": "qualification_review_invalid", "message": str(exc)}
        lock = backend._pyfluent._lock
        try:
            await asyncio.wait_for(lock.acquire(), timeout=1.0)
        except asyncio.TimeoutError:
            return {"status": "error", "error_code": "session_busy"}
        try:
            if ledger.attestation is not proof or backend._pyfluent._solver is not solver_ref:
                raise RuntimeError("Controlled source load changed before qualification")
            ledger.invalidate()  # A Settings write cannot retain a no-mutation assertion.
            result = await asyncio.to_thread(qualify_single_value, solver_ref, role=role, value=value,
                                            expected_snapshot_sha256=expected_snapshot_sha256)
            if backend._pyfluent._solver is not solver_ref:
                raise RuntimeError("Solver reference changed during qualification")
            return {"status": "ok", "qualification": result, "source_load_proof_before_change": proof.to_dict(),
                    "review": approval, "case_identity_assurance_after_change": "MUTATED_RELOAD_REQUIRED"}
        except Exception as exc:
            ledger.invalidate()
            return {"status": "error", "error_code": "single_value_qualification_failed", "message": str(exc),
                    "solver_iterations": 0, "cfd_authorized": False, "recovery": "NEW_OWNED_SOURCE_CASE_LOAD_REQUIRED"}
        finally:
            lock.release()

    return server


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Fluent MCP with conservative session observability")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18000)
    args = parser.parse_args(argv)
    create_server(f"http://{args.host}:{args.port}/mcp").run(transport="http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
