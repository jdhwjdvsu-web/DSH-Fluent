"""Run constrained Fluent design points through the official PyFluent-MCP."""

from __future__ import annotations

import asyncio
import hashlib
import json
import operator
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .codegen import (
    build_evaluate_point_code,
    extract_result_payload,
    normalize_computed_reports,
    normalize_spec_reports,
    parse_iteration_statistics,
    parse_last_residuals,
)
from .spec import ConstraintSpec, ExperimentSpec
from .history import append_jsonl, atomic_json
from .session_identity import SessionObservation, continuity_error


class FluentExperimentError(RuntimeError):
    """Raised when the MCP or Fluent execution contract fails."""


class FluentStateUncertainError(FluentExperimentError):
    """Raised when a submitted solve may still be running and must not be retried."""

    def __init__(self, message: str, *, diagnosis: dict[str, Any] | None = None):
        super().__init__(message)
        self.diagnosis = diagnosis


class DuplicateTrialError(FluentExperimentError):
    """An existing trial identity must not be submitted to Fluent again."""


_COMPARISONS: dict[str, Callable[[float, float], bool]] = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "==": operator.eq,
}


def _structured(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return structured
    content = getattr(result, "content", None) or []
    for item in content:
        text = getattr(item, "text", None)
        if text:
            try:
                value = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                return value
    return {}


def _tool_error(result: Any) -> str | None:
    if getattr(result, "is_error", False):
        return "MCP tool returned an error"
    data = _structured(result)
    if data.get("status") == "error":
        return str(data.get("message") or data.get("error_code") or "unknown MCP error")
    return None


def _evaluate_constraints(
    reports: dict[str, dict[str, Any]], constraints: tuple[ConstraintSpec, ...]
) -> list[dict[str, Any]]:
    evaluations = []
    for constraint in constraints:
        actual = float(reports[constraint.report]["value"])
        passed = _COMPARISONS[constraint.operator](actual, constraint.value)
        evaluations.append(
            {
                "report": constraint.report,
                "operator": constraint.operator,
                "limit": constraint.value,
                "actual": actual,
                "passed": passed,
            }
        )
    return evaluations


def _evaluate_residuals(
    residuals: dict[str, Any] | None, thresholds: dict[str, float]
) -> dict[str, Any]:
    if not thresholds:
        return {"required": False, "passed": None, "checks": []}
    values = residuals.get("values", {}) if residuals else {}
    checks = []
    aliases = {
        'mixture-fraction': ('mixture-fraction', 'fmean'),
        'mixture-fraction-variance': ('mixture-fraction-variance', 'fvar'),
        'progress-variable': ('progress-variable', 'premixc'),
    }
    for name, threshold in thresholds.items():
        candidates = [key for key in aliases.get(name, (name,)) if key in values]
        native_name = candidates[0] if len(candidates) == 1 else None
        actual = values.get(native_name) if native_name is not None else None
        checks.append(
            {
                "name": name,
                "native_name": native_name,
                "threshold": threshold,
                "actual": actual,
                "passed": actual is not None and actual <= threshold,
            }
        )
    return {
        "required": True,
        "passed": all(check["passed"] for check in checks),
        "checks": checks,
    }


class FluentExperimentRunner:
    """Orchestrate one validated experiment over a FastMCP client."""

    def __init__(
        self, spec: ExperimentSpec, output_dir: str | Path, client_factory=None,
        *, execution_context=None,
    ):
        self.spec = spec
        self.output_dir = Path(output_dir)
        self.client_factory = client_factory
        self.execution_context = execution_context
        self._client_context = None
        self._client = None
        self._connected_by_runner = False
        self._state_uncertain = False
        self._session_observation: SessionObservation | None = None
        self._context_generations: dict = {}
        self.artifact_identity: dict = {}

    async def _check_session(self, stage: str, trial_id: str | None = None) -> None:
        try:
            status = await self._call(self._client, "session_status", {})
            current = SessionObservation.from_status(status)
            from .execution_context import fresh_controlled
            fresh = fresh_controlled(self.spec)
            error = continuity_error(self._session_observation, current, fresh_controlled=fresh)
            if fresh and (not current.mcp_server_epoch_id or current.connection_generation is None):
                error = 'Fresh controlled execution requires observable epoch and connection generation'
            generations = {k:status[k] for k in ('case_load_generation','data_load_generation','context_generation') if k in status}
            if fresh and self._context_generations:
                expected_generations = dict(self._context_generations)
                if stage == 'after_trial' and 'context_generation' in expected_generations:
                    expected_generations['context_generation'] += 1  # One serialized run_code transaction.
                if generations != expected_generations:
                    error = 'Execution context load/mutation generation changed unexpectedly'
            expected = ((self.spec.execution_contract or {}).get("pre_simulation") or {}).get("runtime_continuity_reference")
            if fresh:
                expected = (self.spec.execution_contract or {}).get('execution_context_reference') or expected
            if expected and (expected.get("mcp_endpoint") != self.spec.connection.endpoint
                    or expected.get("mcp_server_epoch_id") != current.mcp_server_epoch_id
                    or expected.get("connection_generation") != current.connection_generation):
                error = "ExecutionBinding runtime continuity changed; refusing Fluent submission/result"
            previous = self._session_observation
            if error:
                continuity = "BLOCKED"
            elif previous is None:
                continuity = "BASELINE_RECORDED" if current.fluent_session_id else "UNVERIFIED_IDENTITY"
            elif previous.fluent_session_id and current.fluent_session_id == previous.fluent_session_id:
                continuity = "CONFIRMED_CASE_AND_SESSION" if (
                    previous.case_identity_status == "VERIFIED"
                    and current.case_identity_status == "VERIFIED"
                ) else "CONFIRMED_SESSION_ID"
            else:
                continuity = "UNVERIFIED_IDENTITY"
            append_jsonl(self.output_dir / "session_audit.jsonl", {
                **current.to_dict(), "stage": stage, "trial_id": trial_id,
                "session_identity_status": current.identity_status,
                "active_case_identity": current.case_identity,
                "observation_time": current.observed_at,
                "continuity": continuity,
                "continuity_result": continuity,
                "execution_context_mode": 'FRESH_CONTROLLED' if fresh else 'RECOVERY_STRICT',
                "context_generations": generations,
            })
        except Exception as exc:
            self._state_uncertain = True
            raise FluentStateUncertainError("Read-only session check failed; no new Fluent submission is permitted",
                                           diagnosis={"request_dispatched": stage == "after_trial", "stage": stage}) from exc
        if error:
            self._state_uncertain = True
            raise FluentStateUncertainError(error, diagnosis={**current.to_dict(),
                                            "request_dispatched": stage == "after_trial", "stage": stage})
        self._session_observation = current
        self._context_generations = generations

    def _new_client(self):
        if self.client_factory is not None:
            return self.client_factory(
                self.spec.connection.endpoint,
                self.spec.connection.client_timeout_seconds,
            )
        try:
            from fastmcp import Client
        except ImportError as exc:
            raise FluentExperimentError(
                "fastmcp is required in the Vegapunk runtime to call PyFluent-MCP"
            ) from exc
        return Client(
            self.spec.connection.endpoint,
            timeout=self.spec.connection.client_timeout_seconds,
        )

    async def _call(
        self, client, name: str, arguments: dict[str, Any], *, timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        result = await client.call_tool(
            name,
            arguments,
            timeout=timeout_seconds or self.spec.connection.tool_timeout_seconds,
            raise_on_error=False,
        )
        if name == 'run_code':
            self._last_execution_response = _structured(result)
        error = _tool_error(result)
        if error:
            raise FluentExperimentError(f"{name} failed: {error}")
        return _structured(result)

    async def _validated_run_code(
        self, client, code: str, *, run_timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        validation = await self._call(client, "validate_code", {"code": code})
        if validation.get("status") != "ok":
            raise FluentExperimentError(
                f"PyFluent-MCP rejected generated code: {validation.get('message')}"
            )
        try:
            execution = await self._call(
                client, "run_code", {"code": code},
                timeout_seconds=run_timeout_seconds or self.spec.connection.solve_timeout_seconds,
            )
        except asyncio.CancelledError:
            self._state_uncertain = True
            raise
        except Exception as exc:
            self._state_uncertain = True
            raise FluentStateUncertainError(
                "the MCP connection failed after Fluent code was submitted; "
                "the solver state is uncertain and this trial must not be retried"
            ) from exc
        if execution.get("status") != "ok":
            raise FluentExperimentError(
                f"Fluent code execution failed: {execution.get('message')}"
            )
        return execution

    async def open_session(self) -> None:
        """Open one MCP client and one serial Fluent session for multiple trials."""

        from .execution_validation import validate_fixed_position
        validate_fixed_position(self.spec, self.execution_context)
        if self._client is not None:
            return
        from .auxiliary_files import verify_inventory
        verify_inventory(self.spec.connection.connect_kwargs.get('case_file_name', ''),
                         self.spec.connection.auxiliary_inventory)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._client_context = self._new_client()
        try:
            self._client = await self._client_context.__aenter__()
            status = await self._call(self._client, "session_status", {})
            if not isinstance(status.get("connected"), bool):
                raise FluentExperimentError("session_status did not confirm connection state; refusing connect")
            if status.get("connected"):
                if not self.spec.connection.reuse_existing_session:
                    raise FluentExperimentError(
                        "PyFluent-MCP already has a solver session; set "
                        "reuse_existing_session=true only when that session is intentional"
                    )
            else:
                connect_result = await self._call(
                    self._client,
                    "connect",
                    {"connect_kwargs": self.spec.connection.connect_kwargs},
                    timeout_seconds=self.spec.connection.connect_timeout_seconds,
                )
                if connect_result.get("status") != "ok":
                    raise FluentExperimentError(
                        f"Fluent connection failed: {connect_result.get('message')}"
                    )
                self._connected_by_runner = True
            await self._check_session("open_session")
        except Exception:
            if self._client_context is not None:
                await self._client_context.__aexit__(None, None, None)
            self._client_context = None
            self._client = None
            self._connected_by_runner = False
            raise

    def _validate_parameters(self, parameters: Mapping[str, Any]) -> dict[str, float]:
        by_name = {parameter.name: parameter for parameter in self.spec.parameters}
        missing = sorted(set(by_name) - set(parameters))
        extra = sorted(set(parameters) - set(by_name))
        if missing or extra:
            raise FluentExperimentError(
                f"parameter mismatch; missing={missing}, extra={extra}"
            )
        return {
            name: by_name[name].validate_value(value, f"parameters.{name}")
            for name, value in parameters.items()
        }

    async def evaluate_point(
        self,
        parameters: Mapping[str, Any],
        *,
        name: str,
        artifact_stem: str | None = None,
    ) -> dict[str, Any]:
        """Reload the baseline case, solve once, and return structured reports."""

        from .execution_validation import validate_fixed_position
        validate_fixed_position(self.spec, self.execution_context, parameters)
        if self._client is None:
            raise FluentExperimentError(
                "open_session() must be called before evaluate_point()"
            )
        from .spec import DesignPointSpec

        values = self._validate_parameters(parameters)
        if self.spec.solver.iteration_extension_policy is not None:
            from .iteration_extension import IterationExtensionPolicy
            policy = IterationExtensionPolicy.model_validate(self.spec.solver.iteration_extension_policy)
            policy.require_solver_binding(self.spec.solver.iterations, self.spec.solver.thermal_guard,
                                          self.spec.solver.residual_thresholds)
        from .execution_context import fresh_controlled
        if fresh_controlled(self.spec):
            from .profile_store import case_sha256
            case_file = self.spec.connection.connect_kwargs.get('case_file_name')
            if not case_file or case_sha256(case_file) != self.spec.connection.baseline_sha256:
                raise FluentExperimentError('Fresh controlled Case SHA mismatch')
        if self.spec.solver.thermal_guard:
            from .thermal_guard import verify_thermal_data
            verify_thermal_data(self.spec.solver.thermal_guard)
        point = DesignPointSpec(name=name, values=values)
        stem = re_safe_name(artifact_stem or name, fallback="trial")
        code_dir = self.output_dir / "generated_code"
        log_dir = self.output_dir / "solver_stdout"
        code_dir.mkdir(parents=True, exist_ok=True)
        log_dir.mkdir(parents=True, exist_ok=True)
        if ((code_dir / f"{stem}.py").exists()
                or (self.output_dir / "trial_results" / f"{stem}.json").exists()):
            raise DuplicateTrialError(
                f"trial identity {stem} already has execution artifacts; refusing duplicate submission"
            )
        if self._state_uncertain:
            raise FluentStateUncertainError("Runner is blocked by an unresolved runtime state")
        from .auxiliary_files import verify_inventory
        verify_inventory(self.spec.connection.connect_kwargs.get('case_file_name', ''),
                         self.spec.connection.auxiliary_inventory)
        await self._check_session("before_trial", stem)
        capture_config=(self.spec.execution_contract or {}).get('diagnostic_capture')
        capture_directory=None
        if capture_config:
            fields=capture_config.get('native_fields')
            if fields and (not self._session_observation or self._session_observation.fluent_version!=fields['native_version']):
                raise FluentExperimentError('NATIVE_CAPTURE_RUNTIME_VERSION_NOT_QUALIFIED')
            capture_directory=self.output_dir/'diagnostic-capture'/stem
            if not capture_directory.resolve().is_relative_to(self.output_dir.resolve()):raise ValueError('CAPTURE_PATH_ESCAPES_JOB')
            capture_directory.mkdir(parents=True,exist_ok=False)
        code=build_evaluate_point_code(self.spec,point,capture_directory=capture_directory) if capture_config else build_evaluate_point_code(self.spec,point)
        (code_dir / f"{stem}.py").write_text(code, encoding="utf-8")

        started = time.perf_counter()
        self._last_execution_response = None
        try:
            execution = await self._validated_run_code(self._client, code)
        except FluentStateUncertainError as exc:
            # A returned tool error may contain useful partial stdout even when
            # the safety contract still classifies the solver state as uncertain.
            # Persist it without changing retry/stop semantics.
            if isinstance(self._last_execution_response, dict):
                atomic_json(log_dir / f'{stem}.execution_error.json', self._last_execution_response)
                (log_dir / f'{stem}.log').write_text(str(self._last_execution_response.get('stdout', '')), encoding='utf-8')
            from .runtime_reliability import diagnose_runtime, save_diagnosis
            try:
                diagnosis = await diagnose_runtime(
                    self.output_dir, stem, self.spec.connection.endpoint,
                    parameters=values, request_dispatched=True,
                    expected_session=self._session_observation,
                )
                save_diagnosis(self.output_dir, diagnosis)
                exc.diagnosis = diagnosis.to_dict()
            except Exception as diagnosis_exc:  # Preserve the submitted-solve error.
                exc.diagnosis = {"diagnosis_error": str(diagnosis_exc)}
            raise
        elapsed = time.perf_counter() - started
        stdout = str(execution.get("stdout", ""))
        (log_dir / f"{stem}.log").write_text(stdout, encoding="utf-8")
        await self._check_session("after_trial", stem)
        payload = extract_result_payload(stdout)
        numerical_base=payload.get('diagnostic_numerical_readback')
        material_followup=(self.spec.execution_contract or {}).get('material_followup')
        followup_courant=payload.get('material_pseudo_courant')
        field_snapshots=[]
        if fresh_controlled(self.spec):
            ack = payload.get('execution_context_load_ack') or {}
            guard = self.spec.solver.thermal_guard
            if (ack.get('state') != 'VALID' or ack.get('case_load_acknowledged') is not True
                    or ack.get('case_sha256') != self.spec.connection.baseline_sha256
                    or (guard and (ack.get('data_load_acknowledged') is not True
                        or ack.get('data_sha256') != guard['data_sha256']))):
                raise FluentExperimentError('Fresh controlled baseline load acknowledgement missing')
        extension_policy = self.spec.solver.iteration_extension_policy
        extension_audit = []
        if extension_policy is not None:
            from .iteration_extension import IterationExtensionPolicy, classify_convergence, stop_reason
            from .thermal_guard import evaluate_thermal_guard
            from .codegen import build_extension_code
            policy = IterationExtensionPolicy.model_validate(extension_policy)
            policy.require_solver_binding(self.spec.solver.iterations, self.spec.solver.thermal_guard,
                                          self.spec.solver.residual_thresholds)
            base_ack = payload.get('execution_context_load_ack')
            segment_stdout = stdout
            segment_budget = policy.base_iterations
            actual = 0
            consecutive = 0
            while True:
                segment_count = parse_iteration_statistics(segment_stdout,
                    initial_segment_iterations=segment_budget-policy.thermal_window_size)['iterations_actual']
                actual = actual + segment_count if segment_count is not None else None
                if capture_config and capture_config.get('native_fields'):
                    field_snapshots.append({'actual_added':actual,'segment_actual':segment_count,
                        'native_iteration':parse_iteration_statistics(segment_stdout)['last_iteration_number'],
                        'native_fields':payload.get('native_field_snapshot',{'status':'EVIDENCE_INCOMPLETE','reason':'MISSING_SEGMENT_SNAPSHOT'})})
                guard_evaluation = evaluate_thermal_guard(self.spec.solver.thermal_guard,
                    payload.get('thermal_history_raw', []), segment_stdout, policy.residual_thresholds)
                try:
                    current_reports = normalize_spec_reports(payload.get('computed_reports'), self.spec)
                    snapshots = [normalize_computed_reports(row, set(policy.temperature_stability_thresholds))
                                 for row in payload['thermal_history_raw']]
                    temperatures = {n:{'value':min(row[n]['value'] for row in snapshots)}
                                    for n in policy.temperature_stability_thresholds}
                    integrity = payload.get('parameters') == values and segment_count == segment_budget
                except (ValueError, TypeError, KeyError, IndexError):
                    current_reports, temperatures, integrity = {}, {}, False
                classification = classify_convergence(policy, guard_evaluation, current_reports,
                    segment_stdout, integrity=integrity, temperature_readback=temperatures)
                effective = classification
                entry = dict(iterations_actual=actual, classification=classification,
                    thermal_guard=guard_evaluation, policy_digest=policy.digest)
                if material_followup:
                    native_stop = parse_iteration_statistics(segment_stdout)['last_iteration_number']
                    expected_start = material_followup['start_iterations'][name]
                    if actual is None or native_stop != expected_start + actual:
                        raise FluentExperimentError('Material follow-up native iteration provenance changed')
                    initial = 1 if material_followup.get('checkpoint') else None
                    if followup_courant != {'initial':initial,'applied':material_followup['pseudo_courant']}:
                        raise FluentExperimentError('Material follow-up numerical readback missing')
                    if classification != 'NON_EXTENDABLE_FAILURE':
                        from .material_study import evaluate_measurements
                        entry['material_study'] = evaluate_measurements(self.spec, values, payload,
                            current_reports, payload['thermal_history_raw'], native_stop)
                    entry.update(native_last_iteration=native_stop, gate_window_passed=classification=='CONVERGED',
                                 residuals=parse_last_residuals(segment_stdout))
                    consecutive = consecutive + 1 if classification=='CONVERGED' else 0
                    required = material_followup.get('consecutive_passes',1)
                    if classification=='CONVERGED' and consecutive<required and actual<policy.maximum_iterations:
                        effective = 'EXTENDABLE_NOT_CONVERGED'
                    entry['consecutive_passes'] = consecutive
                reason = stop_reason(effective, actual, policy)
                extension_audit.append({**entry,'stop_reason':reason})
                atomic_json(self.output_dir / 'iteration_checks' / f'{stem}.json', extension_audit)
                if reason is not None:
                    break
                # Exact counter continuity before and after EACH serialized segment.
                await self._check_session('before_trial', stem)
                extension_code = build_extension_code(self.spec, point,capture_directory=capture_directory) if capture_config else build_extension_code(self.spec,point)
                (code_dir / f'{stem}-extension-{len(extension_audit):02d}.py').write_text(extension_code, encoding='utf-8')
                extension_execution = await self._validated_run_code(self._client, extension_code)
                segment_stdout = str(extension_execution.get('stdout', ''))
                stdout += '\n' + segment_stdout
                (log_dir / f'{stem}.log').write_text(stdout, encoding='utf-8')
                await self._check_session('after_trial', stem)
                payload = extract_result_payload(segment_stdout)
                segment_budget = policy.extension_iterations
            if base_ack is not None:
                payload['execution_context_load_ack'] = base_ack
            if numerical_base is not None:
                payload['diagnostic_numerical_readback']={**numerical_base,**payload.get('diagnostic_numerical_readback',{})}
            elapsed = time.perf_counter()-started
        elif capture_config and capture_config.get('native_fields'):
            field_snapshots.append({'actual_added':parse_iteration_statistics(stdout)['iterations_actual'],
                'native_iteration':parse_iteration_statistics(stdout)['last_iteration_number'],
                'native_fields':payload.get('native_field_snapshot',{'status':'EVIDENCE_INCOMPLETE','reason':'MISSING_SEGMENT_SNAPSHOT'})})
        reports = normalize_spec_reports(payload.get("computed_reports"), self.spec)
        monitor_history: dict[str, list[float]] = {}
        if self.spec.optimization is not None:
            monitor_names = {
                monitor.report
                for monitor in self.spec.optimization.numerical_monitors
            }
            monitor_history = {name: [] for name in monitor_names}
            for snapshot in payload.get("monitor_history_raw", []):
                normalized_snapshot = normalize_spec_reports(
                    snapshot, self.spec, monitor_names
                )
                for report_name in monitor_names:
                    monitor_history[report_name].append(
                        float(normalized_snapshot[report_name]["value"])
                    )
        objective_report = reports[self.spec.objective.report]
        constraints = _evaluate_constraints(reports, self.spec.constraints)
        residuals = parse_last_residuals(stdout)
        iteration_statistics = parse_iteration_statistics(stdout, initial_segment_iterations=(
            (min(5,self.spec.solver.iterations-self.spec.solver.thermal_guard['window']) if (self.spec.execution_contract or {}).get('temperature_history_scope')=='full' else self.spec.solver.iterations - self.spec.solver.thermal_guard['window'])
            if self.spec.solver.thermal_guard else (
                self.spec.solver.combustion_preset['cold_iterations']
                if self.spec.solver.combustion_preset else None)))
        convergence = _evaluate_residuals(
            residuals, self.spec.solver.residual_thresholds
        )
        result: dict[str, Any] = {
            "name": name,
            "status": "completed",
            "parameters": payload.get("parameters", values),
            "objective_value": float(objective_report["value"]),
            "objective_unit": objective_report.get("unit"),
            "reports": reports,
            "diagnostic_reports": {key: reports[key] for key in
                (self.spec.execution_contract or {}).get('diagnostic_report_names', []) if key in reports},
            "residuals": residuals,
            "convergence": convergence,
            "constraints": constraints,
            "monitor_history": monitor_history,
            "iterations_requested": self.spec.solver.iterations,
            **iteration_statistics,
            "elapsed_seconds": elapsed,
            "baseline_reloaded": True,
            "fluent_session_id": self._session_observation.fluent_session_id if self._session_observation else None,
            "session_identity_status": self._session_observation.identity_status if self._session_observation else "UNAVAILABLE",
            "error": None,
        }
        # Preserve the already measured thermal window, including true iteration
        # indices. No interpolation or guessed per-sample wall-clock timestamps.
        thermal_raw=payload.get('temperature_history_raw',payload.get('thermal_history_raw',[]))
        from .material_study import KEY as MATERIAL_STUDY, evaluate_measurements
        if (self.spec.execution_contract or {}).get(MATERIAL_STUDY) is not None:
            result[MATERIAL_STUDY] = evaluate_measurements(
                self.spec, values, payload, reports, thermal_raw, (residuals or {}).get('iteration'))
        result['temperature_history']=[]
        if thermal_raw and self.spec.solver.thermal_guard:
            names=set(self.spec.solver.thermal_guard['temperature_reports'])
            last=(residuals or {}).get('iteration')
            offsets=payload.get('temperature_iteration_offsets')
            if offsets is not None:
                if (len(offsets)!=len(thermal_raw) or any(type(x) is not int for x in offsets)
                        or any(a>=b for a,b in zip(offsets,offsets[1:])) or offsets[0]<1
                        or offsets[-1]!=iteration_statistics['iterations_actual']):
                    raise FluentExperimentError('Recorded temperature iteration offsets do not match actual solve work')
            for index,snapshot in enumerate(thermal_raw):
                # Thermal-guard report definitions are generated separately and
                # need not be members of the task's general ReportSpec list.
                reports_at_iteration=normalize_computed_reports(snapshot,names)
                iteration=(last-iteration_statistics['iterations_actual']+offsets[index] if last is not None and offsets is not None else
                    last-len(thermal_raw)+index+1 if last is not None else None)
                result['temperature_history'].append({'iteration':iteration,
                    'temperatures':reports_at_iteration})
        from .native_command_errors import native_command_errors
        result['native_command_errors'] = native_command_errors(stdout)
        if self.spec.solver.numerical_policy:
            from .native_numerical_qualification import readback_matches
            result['numerical_policy_evidence'] = payload.get('numerical_policy_evidence')
            evidence = result['numerical_policy_evidence'] or {}
            if (evidence.get('policy') != self.spec.solver.numerical_policy
                    or evidence.get('protected_state_unchanged') is not True
                    or not readback_matches(self.spec.solver.numerical_policy['role'], evidence.get('native_readback'), self.spec.solver.numerical_policy['value'])):
                raise FluentExperimentError('Qualified numerical policy native evidence missing or inconsistent')
        from .solver_diagnostics import diagnose_stdout
        try:
            result['solver_diagnostics'] = diagnose_stdout(stdout, cold_iterations=(
                self.spec.solver.combustion_preset['cold_iterations']
                if self.spec.solver.combustion_preset else None))
        except ValueError as exc:
            result['solver_diagnostics'] = {'status': 'UNAVAILABLE', 'error': str(exc), 'changes_gate': False}
        if any(p.native_control for p in self.spec.parameters):
            result['native_axis_evidence'] = payload.get('native_axis_evidence', [])
            result['native_position_evidence'] = payload.get('native_position_evidence', [])
        if self.spec.solver.combustion_preset:
            from .combustion_preset import evaluate_stage_evidence
            result["combustion_preset"] = evaluate_stage_evidence(
                self.spec.solver.combustion_preset,
                payload.get("combustion_stage_history"),
            )
            result["combustion_stage_history"] = payload.get(
                "combustion_stage_history", []
            )
        if extension_policy is not None:
            result.update(iterations_actual=actual, extensions_used=len(extension_audit)-1,
                iterations_requested=policy.base_iterations + (len(extension_audit)-1)*policy.extension_iterations,
                iteration_count_source='sum_of_verified_segment_counts',
                iteration_extension_policy_digest=policy.digest, stop_reason=reason,
                iteration_checks=extension_audit, serialized_solve_transactions=len(extension_audit))
            if reason == 'NON_EXTENDABLE_FAILURE':
                result.update(status='failed', error='Non-extendable convergence or result integrity failure')
        if (
            self.spec.optimization is not None
            and self.spec.optimization.enable_legacy_mass_balance
        ):
            optimization = self.spec.optimization
            inlet = reports[optimization.mass_flow_in_report]
            outlet = reports[optimization.mass_flow_out_report]
            result.update(
                {
                    "mass_flow_in": abs(float(inlet["value"])),
                    "mass_flow_out": abs(float(outlet["value"])),
                    "mass_flow_unit": inlet.get("unit") or outlet.get("unit"),
                }
            )
        if self.spec.solver.thermal_guard:
            from .thermal_guard import evaluate_thermal_guard
            result['thermal_guard'] = evaluate_thermal_guard(self.spec.solver.thermal_guard, payload.get('thermal_history_raw', []), stdout, self.spec.solver.residual_thresholds)
            result['thermal_history_raw'] = payload.get('thermal_history_raw', [])
        if fresh_controlled(self.spec):
            result['execution_context'] = {**payload['execution_context_load_ack'],
                'mcp_server_epoch_id':self._session_observation.mcp_server_epoch_id,
                'connection_generation':self._session_observation.connection_generation}
        if material_followup:
            result['material_followup_readback']={'pseudo_courant':followup_courant,
                'start_iteration':material_followup['start_iterations'][name],
                'consecutive_passes':consecutive,
                'sustained':consecutive>=material_followup.get('consecutive_passes',1)}
        if payload.get('diagnostic_numerical_readback') is not None:
            result['diagnostic_numerical_readback']=payload['diagnostic_numerical_readback']
        if capture_config:
            native_start=(result['last_iteration_number']-result['iterations_actual']
                if type(result.get('iterations_actual')) is int and type(result.get('last_iteration_number')) is int else None)
            from .diagnostic_capture import save_code,archive,has_save_ack
            # Only save after the synchronous solve response and continuity
            # check. An unknown/disconnected solver is never taken over here.
            await self._check_session('before_trial',stem)
            saved=await self._validated_run_code(self._client,save_code(capture_directory))
            if not has_save_ack(saved.get('stdout')):
                self._state_uncertain=True
                raise FluentStateUncertainError('Final save acknowledgement missing; do not replay save or solve')
            await self._check_session('after_trial',stem)
            result['diagnostic_capture']=archive(capture_directory,
                native_start=native_start,
                actual_added=result['iterations_actual'],names=capture_config['reports'],
                required_metrics=capture_config['required_metrics'],snapshots=field_snapshots,
                qualified_metrics=(capture_config.get('native_fields') or {}).get('provides_metrics',[]),
                provenance={**self.artifact_identity,'task_id':(self.spec.execution_contract or {}).get('diagnostic_task_id'),
                    'input_case_path':self.spec.connection.connect_kwargs.get('case_file_name'),
                    'input_case_sha256':self.spec.connection.baseline_sha256,
                    'input_data_sha256':(self.spec.solver.thermal_guard or {}).get('data_sha256'),
                    'input_data_path':(self.spec.solver.thermal_guard or {}).get('data_file'),
                    'stop_reason':result.get('stop_reason'),'save_phase':'AFTER_CONFIRMED_SOLVE',
                    'numerical_readback':result.get('diagnostic_numerical_readback'),
                    'native_profile_sha256':capture_config.get('native_profile_sha256')})
            result['elapsed_seconds']=time.perf_counter()-started
        if MATERIAL_STUDY in result:
            from .material_study import artifact_capture, capture_code
            directory = self.output_dir / 'material-results' / stem
            directory.mkdir(parents=True, exist_ok=False)
            await self._check_session('before_trial', stem)
            captured = await self._validated_run_code(
                self._client, capture_code(directory), run_timeout_seconds=self.spec.connection.tool_timeout_seconds)
            await self._check_session('after_trial', stem)
            capture_stdout = str(captured.get('stdout', ''))
            (directory / 'native-capture.log').write_text(capture_stdout, encoding='utf-8')
            artifacts = artifact_capture(directory, capture_stdout)
            result[MATERIAL_STUDY]['artifacts'] = artifacts
            result[MATERIAL_STUDY]['gradient'] = artifacts.get('native_details', {}).get(
                'gradient', {'status': 'NOT_AVAILABLE', 'reason': 'NATIVE_CAPTURE_NOT_AVAILABLE'})
            result['elapsed_seconds'] = time.perf_counter() - started
        return result

    async def close_session(self) -> str | None:
        """Disconnect a runner-owned solver and close the MCP client context."""

        warning = None
        try:
            if self._state_uncertain:
                warning = "solver state uncertain; no automatic Fluent exit or disconnect was sent"
            elif (
                self._client is not None
                and self._connected_by_runner
                and self.spec.connection.disconnect_on_exit
            ):
                try:
                    await self._check_session("before_cleanup")
                except FluentStateUncertainError as exc:
                    return "solver session uncertain; no exit or disconnect was sent: " + str(exc)
                try:
                    if self.spec.solver.thermal_guard:
                        # This serial CHT workflow owns the session. Wait for its
                        # local processes to exit before the next licensed Job.
                        await self._validated_run_code(
                            self._client, 'solver.exit(timeout=15, wait=15)\n',
                            run_timeout_seconds=self.spec.connection.tool_timeout_seconds,
                        )
                except Exception as exc:
                    warning = 'explicit owned-session exit: ' + str(exc)
                    if self._state_uncertain:
                        return warning + '; no disconnect was sent'
                try:
                    await self._call(self._client, "disconnect", {})
                except Exception as exc:  # noqa: BLE001 - preserve cleanup warning
                    warning = str(exc)
        finally:
            if self._client_context is not None:
                await self._client_context.__aexit__(None, None, None)
            self._client_context = None
            self._client = None
            self._connected_by_runner = False
            self._state_uncertain = False
            self._session_observation = None
        return warning

    async def run(self) -> dict[str, Any]:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        canonical_spec = json.dumps(
            self.spec.to_dict(),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        result_document: dict[str, Any] = {
            "schema_version": 1,
            "task_name": self.spec.task_name,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "spec_sha256": hashlib.sha256(canonical_spec.encode("utf-8")).hexdigest(),
            "endpoint": self.spec.connection.endpoint,
            "design_points": [],
        }
        await self.open_session()
        try:
            for index, point in enumerate(self.spec.design_points):
                safe_name = re_safe_name(point.name, fallback=f"point-{index + 1}")
                try:
                    evaluated = await self.evaluate_point(
                        point.values, name=point.name, artifact_stem=safe_name
                    )
                    valid = all(
                        item["passed"] for item in evaluated.get("constraints", [])
                    ) and (
                        not evaluated["convergence"]["required"]
                        or evaluated["convergence"]["passed"]
                    )
                    point_result = {**evaluated, "status": "ok", "valid": valid}
                except FluentStateUncertainError:
                    raise
                except Exception as exc:  # noqa: BLE001 - record point failure in batch mode
                    point_result = {
                        "name": point.name,
                        "status": "error",
                        "parameters": point.values,
                        "error": str(exc),
                        "valid": False,
                    }
                result_document["design_points"].append(point_result)
        finally:
            warning = await self.close_session()
            if warning:
                result_document["disconnect_warning"] = warning

        self._finalize(result_document)
        return result_document

    def _finalize(self, document: dict[str, Any]) -> None:
        successful = [
            point for point in document["design_points"] if point.get("status") == "ok"
        ]
        valid = [point for point in successful if point.get("valid")]
        objective = self.spec.objective
        if valid:
            reverse = objective.direction == "maximize"
            best = sorted(
                valid,
                key=lambda point: point["reports"][objective.report]["value"],
                reverse=reverse,
            )[0]
            objective_value = float(best["reports"][objective.report]["value"])
            objective_score = (
                objective_value
                if objective.direction == "maximize"
                else -objective_value
            )
            document["best_design_point"] = best["name"]
            document["objective"] = {
                "report": objective.report,
                "direction": objective.direction,
                "value": objective_value,
                "score": objective_score,
                "unit": best["reports"][objective.report].get("unit"),
            }
        else:
            objective_score = 0.0
            document["best_design_point"] = None
            document["objective"] = {
                "report": objective.report,
                "direction": objective.direction,
                "value": None,
                "score": objective_score,
                "unit": None,
            }
        total = len(document["design_points"])
        constraint_checks = [
            check for point in successful for check in point.get("constraints", [])
        ]
        convergence_required = any(
            point.get("convergence", {}).get("required") for point in successful
        )
        convergence_passed = [
            point.get("convergence", {}).get("passed") is True for point in successful
        ]
        means = {
            "objective_score": objective_score,
            "successful_design_point_rate": len(successful) / total if total else 0.0,
            "valid_design_point_rate": len(valid) / total if total else 0.0,
            "constraint_pass_rate": (
                sum(bool(check["passed"]) for check in constraint_checks)
                / len(constraint_checks)
                if constraint_checks
                else 1.0
            ),
            "convergence_score": (
                sum(convergence_passed) / len(convergence_passed)
                if convergence_required and convergence_passed
                else 1.0
            ),
        }
        document["completed_at"] = datetime.now(timezone.utc).isoformat()
        atomic_json(self.output_dir / "fluent_result.json", document)
        final_info = {
            self.spec.task_name: {
                "means": means,
                "best_design_point": document["best_design_point"],
                "objective": document["objective"],
                "artifact": "fluent_result.json",
            }
        }
        atomic_json(self.output_dir / "final_info.json", final_info)


def re_safe_name(value: str, fallback: str) -> str:
    """Return a filesystem-safe audit artifact stem."""

    import re

    safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", value).strip("-._")
    return safe[:80] or fallback


def run_experiment(spec: ExperimentSpec, output_dir: str | Path) -> dict[str, Any]:
    """Synchronous convenience entry point used by task launchers."""

    return asyncio.run(FluentExperimentRunner(spec, output_dir).run())
