# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Validated configuration contract for Fluent parameter experiments."""

from __future__ import annotations

import ipaddress
import json
import math
import os
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
def validate_adapter(raw):
    if isinstance(raw, dict) and raw.get('kind') == 'perforated_wall_position.v1':
        from .perforated_wall_position import validate_adapter as validate_position, FIELDS
        value = dict(raw)
        field = value.pop('field', None)
        if field not in FIELDS:
            raise ValueError('Unknown position component')
        return {**validate_position(value), 'field': field}
    from .native_axis_group import validate_adapter as validate_axis
    return validate_axis(raw)


class SpecError(ValueError):
    """Raised when an experiment specification is unsafe or incomplete."""


_TOKEN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_ALLOWED_CONNECT_KWARGS = {
    "precision",
    "processor_count",
    "ui_mode",
    "product_version",
    "dimension",
    "mode",
    "gpu",
    "case_file_name",
    "case_data_file_name",
    "graphics_driver",
    "scheduler_options",
    "start_timeout",
    "cleanup_on_exit",
    "cwd",
}
_OPERATORS = {"<", "<=", ">", ">=", "=="}


def _mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise SpecError(f"{label} must be an object")
    return value


def _non_empty_string(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SpecError(f"{label} must be a non-empty string")
    return value.strip()


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise SpecError(f"{label} must be numeric")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise SpecError(f"{label} must be numeric") from exc
    if not math.isfinite(result):
        raise SpecError(f"{label} must be finite")
    return result


def _path(value: Any, label: str) -> str:
    path = _non_empty_string(value, label)
    tokens = path.split(".")
    if any(not _TOKEN.fullmatch(token) for token in tokens):
        raise SpecError(
            f"{label} must be a dot-separated Fluent settings path containing only identifiers"
        )
    return path


def _expand_env(value: Any) -> Any:
    if isinstance(value, str):

        def replace(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in os.environ:
                raise SpecError(
                    f"environment variable {name} is required by the Fluent spec"
                )
            return os.environ[name]

        return _ENV.sub(replace, value)
    if isinstance(value, list):
        return [_expand_env(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): _expand_env(item) for key, item in value.items()}
    return value


def _is_loopback(hostname: str | None) -> bool:
    if not hostname:
        return False
    if hostname.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True)
class ConnectionSpec:
    endpoint: str = "http://127.0.0.1:18000/mcp"
    job_endpoint: str | None = None
    baseline_sha256: str | None = None
    connect_kwargs: dict[str, Any] = field(default_factory=dict)
    client_timeout_seconds: int = 300
    # The FastMCP client default, short tools, connection establishment, and a
    # submitted solver transaction have different latency budgets.
    tool_timeout_seconds: int = 60
    connect_timeout_seconds: int = 300
    solve_timeout_seconds: int = 1800
    allow_remote_endpoint: bool = False
    reuse_existing_session: bool = False
    disconnect_on_exit: bool = True
    auxiliary_inventory: dict | None = None

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> ConnectionSpec:
        endpoint = _non_empty_string(
            _expand_env(raw.get("endpoint", cls.endpoint)), "connection.endpoint"
        )
        parsed = urlparse(endpoint)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise SpecError("connection.endpoint must be an HTTP(S) MCP URL")
        allow_remote = bool(raw.get("allow_remote_endpoint", False))
        if not allow_remote and not _is_loopback(parsed.hostname):
            raise SpecError(
                "non-loopback Fluent MCP endpoints require allow_remote_endpoint=true"
            )
        job_endpoint_raw = _expand_env(raw.get("job_endpoint"))
        job_endpoint = None
        if job_endpoint_raw is not None:
            job_endpoint = _non_empty_string(
                job_endpoint_raw, "connection.job_endpoint"
            )
            parsed_job = urlparse(job_endpoint)
            if parsed_job.scheme not in {"http", "https"} or not parsed_job.hostname:
                raise SpecError("connection.job_endpoint must be an HTTP(S) MCP URL")
            if not allow_remote and not _is_loopback(parsed_job.hostname):
                raise SpecError(
                    "non-loopback Fluent Job MCP endpoints require "
                    "allow_remote_endpoint=true"
                )
        baseline_sha256 = raw.get("baseline_sha256")
        if baseline_sha256 is not None:
            baseline_sha256 = _non_empty_string(
                baseline_sha256, "connection.baseline_sha256"
            ).lower()
            if not re.fullmatch(r"[0-9a-f]{64}", baseline_sha256):
                raise SpecError(
                    "connection.baseline_sha256 must contain 64 hexadecimal characters"
                )
        kwargs = dict(
            _mapping(raw.get("connect_kwargs", {}), "connection.connect_kwargs")
        )
        unknown = sorted(set(kwargs) - _ALLOWED_CONNECT_KWARGS)
        if unknown:
            raise SpecError(f"unsupported Fluent connect kwargs: {', '.join(unknown)}")
        kwargs = _expand_env(kwargs)
        from .auxiliary_files import validate_inventory
        try:
            auxiliary_inventory = validate_inventory(raw.get('auxiliary_inventory'))
        except ValueError as exc:
            raise SpecError(str(exc)) from exc
        if auxiliary_inventory is not None and kwargs.get('cwd') != auxiliary_inventory['cwd']:
            raise SpecError('Solver cwd must match approved companion inventory')
        timeout = int(raw.get("client_timeout_seconds", 300))
        if not 1 <= timeout <= 86400:
            raise SpecError(
                "connection.client_timeout_seconds must be between 1 and 86400"
            )
        tool_timeout = int(raw.get("tool_timeout_seconds", 60))
        connect_timeout = int(raw.get("connect_timeout_seconds", 300))
        solve_timeout = int(raw.get("solve_timeout_seconds", 1800))
        for label, value in (
            ("tool_timeout_seconds", tool_timeout),
            ("connect_timeout_seconds", connect_timeout),
            ("solve_timeout_seconds", solve_timeout),
        ):
            if not 1 <= value <= 86400:
                raise SpecError(f"connection.{label} must be between 1 and 86400")
        return cls(
            endpoint=endpoint,
            job_endpoint=job_endpoint,
            baseline_sha256=baseline_sha256,
            connect_kwargs=kwargs,
            auxiliary_inventory=auxiliary_inventory,
            client_timeout_seconds=timeout,
            tool_timeout_seconds=tool_timeout,
            connect_timeout_seconds=connect_timeout,
            solve_timeout_seconds=solve_timeout,
            allow_remote_endpoint=allow_remote,
            reuse_existing_session=bool(raw.get("reuse_existing_session", False)),
            disconnect_on_exit=bool(raw.get("disconnect_on_exit", True)),
        )


@dataclass(frozen=True)
class ParameterSpec:
    name: str
    collection_path: str
    object_name: str
    property_path: str
    unit: str | None = None

    minimum: float | None = None
    maximum: float | None = None
    step: float | None = None
    log: bool = False
    native_control: dict | None = None

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any], index: int) -> ParameterSpec:
        prefix = f"parameters[{index}]"
        minimum = raw.get("minimum")
        maximum = raw.get("maximum")
        step = raw.get("step")
        result = cls(
            name=_non_empty_string(raw.get("name"), f"{prefix}.name"),
            collection_path=_path(
                raw.get("collection_path"), f"{prefix}.collection_path"
            ),
            object_name=_non_empty_string(
                raw.get("object_name"), f"{prefix}.object_name"
            ),
            property_path=_path(raw.get("property_path"), f"{prefix}.property_path"),
            unit=(
                _non_empty_string(raw.get("unit"), f"{prefix}.unit")
                if raw.get("unit") is not None
                else None
            ),
            minimum=_number(minimum, f"{prefix}.minimum")
            if minimum is not None
            else None,
            maximum=_number(maximum, f"{prefix}.maximum")
            if maximum is not None
            else None,
            step=_number(step, f"{prefix}.step") if step is not None else None,
            log=bool(raw.get("log", False)),
            native_control=validate_adapter(raw.get('native_control')),
        )
        if (
            result.minimum is not None
            and result.maximum is not None
            and result.minimum > result.maximum
        ):
            raise SpecError(f"{prefix}.minimum cannot exceed maximum")
        if result.step is not None and result.step <= 0:
            raise SpecError(f"{prefix}.step must be greater than zero")
        if result.log and result.step is not None:
            raise SpecError(f"{prefix}.step and log=true cannot be combined")
        if result.log and result.minimum is not None and result.minimum <= 0:
            raise SpecError(f"{prefix}.minimum must be positive when log=true")
        return result

    def validate_value(self, value: Any, label: str) -> float:
        numeric = _number(value, label)
        if self.minimum is not None and numeric < self.minimum:
            raise SpecError(f"{label}={numeric} is below minimum {self.minimum}")
        if self.maximum is not None and numeric > self.maximum:
            raise SpecError(f"{label}={numeric} exceeds maximum {self.maximum}")
        return numeric


@dataclass(frozen=True)
class ParameterConstraintSpec:
    """Safe linear combination constraint; no arbitrary expression evaluation."""

    name: str
    coefficients: dict[str, float]
    operator: str
    value: float

    @classmethod
    def from_dict(
        cls, raw: Mapping[str, Any], index: int
    ) -> ParameterConstraintSpec:
        prefix = f"parameter_constraints[{index}]"
        coefficients_raw = _mapping(
            raw.get("coefficients"), f"{prefix}.coefficients"
        )
        if not coefficients_raw:
            raise SpecError(f"{prefix}.coefficients must not be empty")
        operator = _non_empty_string(raw.get("operator"), f"{prefix}.operator")
        if operator not in _OPERATORS:
            raise SpecError(f"{prefix}.operator is not supported")
        return cls(
            name=_non_empty_string(raw.get("name"), f"{prefix}.name"),
            coefficients={
                _non_empty_string(name, f"{prefix}.coefficient name"): _number(
                    coefficient, f"{prefix}.coefficients.{name}"
                )
                for name, coefficient in coefficients_raw.items()
            },
            operator=operator,
            value=_number(raw.get("value"), f"{prefix}.value"),
        )


@dataclass(frozen=True)
class ReportSpec:
    name: str
    kind: str
    locations: tuple[str, ...]
    report_type: str | None = None
    field_name: str | None = None
    numerator_report: str | None = None
    denominator_report: str | None = None
    epsilon: float = 1e-12
    unit: str | None = None
    # Fixed server-side subtraction only; these fields never contain expressions.
    minuend_report: str | None = None
    subtrahend_report: str | None = None
    operation: str | None = None
    pressure_reference: dict | None = None
    # Fluent flux compute can include global sources even for one boundary.
    # Keep the legacy default, but require an explicit sealed boundary contract
    # for newly discovered boundary metrics.
    flux_component: str = "net"

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any], index: int) -> ReportSpec:
        prefix = f"reports[{index}]"
        kind = _non_empty_string(raw.get("kind"), f"{prefix}.kind").lower()
        if kind not in {"surface", "volume", "flux", "existing", "derived_ratio", "derived_scalar"}:
            raise SpecError(
                f"{prefix}.kind must be surface, volume, flux, existing, derived_ratio, or derived_scalar"
            )
        locations_raw = raw.get("locations")
        if not isinstance(locations_raw, list) or not locations_raw:
            raise SpecError(f"{prefix}.locations must be a non-empty list")
        locations = tuple(
            _non_empty_string(item, f"{prefix}.locations") for item in locations_raw
        )
        report_type = raw.get("report_type")
        # ``field`` is the public JSON key; ``field_name`` keeps dataclass
        # round-trips compatible with ``ExperimentSpec.to_dict()``.
        field_name = raw.get("field", raw.get("field_name"))
        if kind in {"surface", "volume"} and (
            report_type is None or field_name is None
        ):
            raise SpecError(
                f"{prefix} {kind} reports require report_type and field"
            )
        report_type_value = (
            _non_empty_string(report_type, f"{prefix}.report_type")
            if report_type is not None
            else None
        )
        flux_component = raw.get("flux_component", "net")
        if flux_component not in {"net", "boundary"} or (kind != "flux" and flux_component != "net"):
            raise SpecError(f"{prefix}.flux_component must be net or boundary (flux only)")
        if kind == "existing" and report_type_value not in {"lift", "drag"}:
            raise SpecError(f"{prefix} existing report_type must be lift or drag")
        numerator = raw.get("numerator_report")
        denominator = raw.get("denominator_report")
        if kind == "derived_ratio" and (numerator is None or denominator is None):
            raise SpecError(f"{prefix} derived_ratio requires numerator_report and denominator_report")
        numerator_value = (
            _non_empty_string(numerator, f"{prefix}.numerator_report")
            if numerator is not None else None
        )
        denominator_value = (
            _non_empty_string(denominator, f"{prefix}.denominator_report")
            if denominator is not None else None
        )
        if numerator_value is not None and numerator_value == denominator_value:
            raise SpecError(f"{prefix} ratio numerator and denominator must differ")
        epsilon = _number(raw.get("epsilon", 1e-12), f"{prefix}.epsilon")
        if epsilon <= 0:
            raise SpecError(f"{prefix}.epsilon must be positive")
        reference = raw.get('pressure_reference')
        if reference is not None:
            from .derived_scalar import validate_pressure_reference
            try:
                reference = validate_pressure_reference(reference)
            except ValueError as exc:
                raise SpecError(str(exc)) from exc
        minuend, subtrahend = raw.get('minuend_report'), raw.get('subtrahend_report')
        if kind == 'derived_scalar':
            allowed = {'name', 'kind', 'locations', 'unit', 'minuend_report',
                       'subtrahend_report', 'operation', 'pressure_reference',
                       'report_type', 'field_name', 'numerator_report', 'denominator_report', 'epsilon'}
            if set(raw) - allowed or raw.get('operation') != 'subtract' or raw.get('unit') != 'Pa':
                raise SpecError('derived_scalar allows only approved pressure subtraction in Pa; no expressions')
            minuend = _non_empty_string(minuend, f'{prefix}.minuend_report')
            subtrahend = _non_empty_string(subtrahend, f'{prefix}.subtrahend_report')
            if reference is None:
                raise SpecError('derived_scalar requires explicit pressure_reference')
        return cls(
            name=_non_empty_string(raw.get("name"), f"{prefix}.name"),
            kind=kind,
            locations=locations,
            report_type=report_type_value,
            field_name=(
                _non_empty_string(field_name, f"{prefix}.field")
                if field_name is not None
                else None
            ),
            numerator_report=numerator_value,
            denominator_report=denominator_value,
            epsilon=epsilon,
            unit=(
                _non_empty_string(raw.get("unit"), f"{prefix}.unit")
                if raw.get("unit") is not None else None
            ),
            minuend_report=minuend,
            subtrahend_report=subtrahend,
            operation=raw.get('operation'),
            pressure_reference=reference,
            flux_component=flux_component,
        )


@dataclass(frozen=True)
class DesignPointSpec:
    name: str
    values: dict[str, float]


@dataclass(frozen=True)
class ObjectiveSpec:
    report: str
    direction: str

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> ObjectiveSpec:
        direction = _non_empty_string(
            raw.get("direction"), "objective.direction"
        ).lower()
        if direction not in {"minimize", "maximize"}:
            raise SpecError("objective.direction must be minimize or maximize")
        return cls(
            report=_non_empty_string(raw.get("report"), "objective.report"),
            direction=direction,
        )


@dataclass(frozen=True)
class ConstraintSpec:
    report: str
    operator: str
    value: float

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any], index: int) -> ConstraintSpec:
        operator = _non_empty_string(
            raw.get("operator"), f"constraints[{index}].operator"
        )
        if operator not in _OPERATORS:
            raise SpecError(f"constraints[{index}].operator is not supported")
        return cls(
            report=_non_empty_string(raw.get("report"), f"constraints[{index}].report"),
            operator=operator,
            value=_number(raw.get("value"), f"constraints[{index}].value"),
        )


@dataclass(frozen=True)
class SolverSpec:
    initialization: str = "hybrid"
    iterations: int = 100
    residual_thresholds: dict[str, float] = field(default_factory=dict)
    thermal_guard: dict[str, Any] | None = None
    iteration_chunk_size: int | None = None
    iteration_extension_policy: dict[str, Any] | None = None
    combustion_preset: dict[str, Any] | None = None
    numerical_policy: dict[str, Any] | None = None

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> SolverSpec:
        initialization = _non_empty_string(
            raw.get("initialization", "hybrid"), "solver.initialization"
        ).lower()
        if initialization not in {"hybrid", "standard", "none"}:
            raise SpecError("solver.initialization must be hybrid, standard, or none")
        iterations_raw = raw.get("iterations", 100)
        if isinstance(iterations_raw, bool):
            raise SpecError("solver.iterations must not be bool")
        iterations = int(iterations_raw)
        if not 1 <= iterations <= 1_000_000:
            raise SpecError("solver.iterations must be between 1 and 1000000")
        chunk_raw = raw.get("iteration_chunk_size")
        if chunk_raw is not None:
            if isinstance(chunk_raw, bool) or not isinstance(chunk_raw, int) or not 1 <= chunk_raw <= iterations:
                raise SpecError("solver.iteration_chunk_size must be an integer within the iteration limit")
        thresholds_raw = _mapping(
            raw.get("residual_thresholds", {}), "solver.residual_thresholds"
        )
        thresholds = {
            _non_empty_string(name, "residual name"): _number(
                value, f"solver.residual_thresholds.{name}"
            )
            for name, value in thresholds_raw.items()
        }
        if any(value <= 0 for value in thresholds.values()):
            raise SpecError("residual thresholds must be greater than zero")
        from .thermal_guard import validate_thermal_guard
        try:
            thermal_guard = validate_thermal_guard(raw.get('thermal_guard'))
        except ValueError as exc:
            raise SpecError(str(exc)) from exc
        if thermal_guard and (initialization != 'none' or iterations <= thermal_guard['window'] or not thresholds):
            raise SpecError('thermal_guard requires pinned continuation, initialization=none, residual thresholds and iterations > window')
        if thermal_guard and chunk_raw is not None:
            raise SpecError('thermal_guard has its own fixed iteration window; iteration_chunk_size is unsupported')
        extension = raw.get('iteration_extension_policy')
        if extension is not None:
            from .iteration_extension import IterationExtensionPolicy
            try:
                extension = IterationExtensionPolicy.model_validate(extension)
                extension.require_solver_binding(iterations, thermal_guard, thresholds)
                extension = extension.model_dump(mode='json')
            except ValueError as exc:
                raise SpecError(str(exc)) from exc
        from .combustion_preset import validate_combustion_preset
        try:
            combustion_preset = validate_combustion_preset(
                raw.get("combustion_preset"),
                initialization=initialization,
                iterations=iterations,
            )
        except ValueError as exc:
            raise SpecError(str(exc)) from exc
        if combustion_preset and (thermal_guard or extension or chunk_raw is not None):
            raise SpecError(
                "combustion_preset owns staged iteration; thermal_guard, iteration "
                "extension and iteration_chunk_size are unsupported"
            )
        from .numerical_policy import validate_policy
        try:
            numerical_policy = validate_policy(raw.get('numerical_policy'))
        except ValueError as exc:
            raise SpecError(str(exc)) from exc
        return cls(
            initialization=initialization,
            iterations=iterations,
            residual_thresholds=thresholds,
            thermal_guard=thermal_guard,
            iteration_chunk_size=chunk_raw,
            iteration_extension_policy=extension,
            combustion_preset=combustion_preset,
            numerical_policy=numerical_policy,
        )


@dataclass(frozen=True)
class ConservationSpec:
    """One configurable mass, salt, or component conservation equation."""

    name: str
    input_reports: tuple[str, ...]
    output_reports: tuple[str, ...]
    relative_tolerance: float
    epsilon: float = 1e-12

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any], index: int) -> ConservationSpec:
        prefix = f"optimization.conservation_checks[{index}]"
        inputs = raw.get("input_reports")
        outputs = raw.get("output_reports")
        if not isinstance(inputs, list) or not inputs:
            raise SpecError(f"{prefix}.input_reports must be a non-empty list")
        if not isinstance(outputs, list) or not outputs:
            raise SpecError(f"{prefix}.output_reports must be a non-empty list")
        tolerance = _number(
            raw.get("relative_tolerance"), f"{prefix}.relative_tolerance"
        )
        epsilon = _number(raw.get("epsilon", 1e-12), f"{prefix}.epsilon")
        if not 0 < tolerance < 1:
            raise SpecError(f"{prefix}.relative_tolerance must be between zero and one")
        if epsilon <= 0:
            raise SpecError(f"{prefix}.epsilon must be positive")
        return cls(
            name=_non_empty_string(raw.get("name"), f"{prefix}.name"),
            input_reports=tuple(
                _non_empty_string(value, f"{prefix}.input_reports")
                for value in inputs
            ),
            output_reports=tuple(
                _non_empty_string(value, f"{prefix}.output_reports")
                for value in outputs
            ),
            relative_tolerance=tolerance,
            epsilon=epsilon,
        )


@dataclass(frozen=True)
class NumericalMonitorSpec:
    report: str
    window: int = 10
    max_relative_slope: float = 1e-4
    max_relative_span: float = 1e-3

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any], index: int) -> NumericalMonitorSpec:
        prefix = f"optimization.numerical_monitors[{index}]"
        window = int(raw.get("window", 10))
        slope = _number(
            raw.get("max_relative_slope", 1e-4), f"{prefix}.max_relative_slope"
        )
        span = _number(
            raw.get("max_relative_span", 1e-3), f"{prefix}.max_relative_span"
        )
        if window < 3:
            raise SpecError(f"{prefix}.window must be at least three")
        if slope < 0 or span < 0:
            raise SpecError(f"{prefix} thresholds cannot be negative")
        return cls(
            report=_non_empty_string(raw.get("report"), f"{prefix}.report"),
            window=window,
            max_relative_slope=slope,
            max_relative_span=span,
        )


@dataclass(frozen=True)
class OptimizationSpec:
    """Small, explicit Optuna contract for the Fluent walking skeleton."""

    study_name: str = "fluent_demo_v01"
    target_trials: int = 6
    sampler_seed: int = 42
    n_startup_trials: int = 2
    mass_flow_in_report: str = "mass-flow-in"
    mass_flow_out_report: str = "mass-flow-out"
    # Native Net computed over the complete reviewed boundary selection. Unlike
    # two individual flux Nets, this includes each global source exactly once.
    native_mass_balance_report: str | None = None
    mass_balance_relative_tolerance: float = 0.001
    mass_balance_epsilon: float = 1e-12
    enable_legacy_mass_balance: bool = True
    verify_invalid_parameter_gate: bool = True
    max_attempts_per_trial: int = 2
    heartbeat_seconds: float = 2.0
    trial_timeout_seconds: float = 3600.0
    conservation_checks: tuple[ConservationSpec, ...] = ()
    numerical_monitors: tuple[NumericalMonitorSpec, ...] = ()
    max_wall_time_seconds: float | None = None
    no_improvement_trials: int | None = None
    target_objective: float | None = None
    maximum_failed_trials: int | None = None

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> OptimizationSpec:
        target_trials_raw = raw.get("target_trials", cls.target_trials)
        startup_trials_raw = raw.get("n_startup_trials", cls.n_startup_trials)
        if isinstance(target_trials_raw, bool) or isinstance(startup_trials_raw, bool):
            raise SpecError("optimization Trial counts must not be bool")
        target_trials = int(target_trials_raw)
        startup_trials = int(startup_trials_raw)
        tolerance = _number(
            raw.get(
                "mass_balance_relative_tolerance",
                cls.mass_balance_relative_tolerance,
            ),
            "optimization.mass_balance_relative_tolerance",
        )
        epsilon = _number(
            raw.get("mass_balance_epsilon", cls.mass_balance_epsilon),
            "optimization.mass_balance_epsilon",
        )
        if target_trials < 1:
            raise SpecError("optimization.target_trials must be at least one")
        if not 0 <= startup_trials <= target_trials:
            raise SpecError(
                "optimization.n_startup_trials must be between zero and target_trials"
            )
        if not 0 < tolerance < 1:
            raise SpecError(
                "optimization.mass_balance_relative_tolerance must be between zero and one"
            )
        if epsilon <= 0:
            raise SpecError("optimization.mass_balance_epsilon must be positive")
        max_attempts = int(
            raw.get("max_attempts_per_trial", cls.max_attempts_per_trial)
        )
        heartbeat = _number(
            raw.get("heartbeat_seconds", cls.heartbeat_seconds),
            "optimization.heartbeat_seconds",
        )
        trial_timeout = _number(
            raw.get("trial_timeout_seconds", cls.trial_timeout_seconds),
            "optimization.trial_timeout_seconds",
        )
        if not 1 <= max_attempts <= 10:
            raise SpecError(
                "optimization.max_attempts_per_trial must be between one and ten"
            )
        if heartbeat <= 0 or trial_timeout <= 0 or heartbeat >= trial_timeout:
            raise SpecError(
                "optimization heartbeat must be positive and shorter than Trial timeout"
            )
        checks_raw = raw.get("conservation_checks", [])
        if not isinstance(checks_raw, list):
            raise SpecError("optimization.conservation_checks must be a list")
        conservation_checks = tuple(
            ConservationSpec.from_dict(
                _mapping(value, f"optimization.conservation_checks[{index}]"), index
            )
            for index, value in enumerate(checks_raw)
        )
        check_names = [check.name for check in conservation_checks]
        if len(check_names) != len(set(check_names)):
            raise SpecError("optimization conservation check names must be unique")
        monitors_raw = raw.get("numerical_monitors", [])
        if not isinstance(monitors_raw, list):
            raise SpecError("optimization.numerical_monitors must be a list")
        numerical_monitors = tuple(
            NumericalMonitorSpec.from_dict(
                _mapping(value, f"optimization.numerical_monitors[{index}]"), index
            )
            for index, value in enumerate(monitors_raw)
        )
        max_wall_time = raw.get("max_wall_time_seconds")
        if max_wall_time is not None:
            max_wall_time = _number(max_wall_time, "optimization.max_wall_time_seconds")
            if not 0 < max_wall_time <= 7 * 24 * 3600:
                raise SpecError("optimization.max_wall_time_seconds must be in (0, 604800]")
        no_improvement = raw.get("no_improvement_trials")
        if no_improvement is not None:
            if isinstance(no_improvement, bool):
                raise SpecError("optimization.no_improvement_trials must not be bool")
            no_improvement = int(no_improvement)
            if not 1 <= no_improvement <= target_trials:
                raise SpecError("optimization.no_improvement_trials must be between one and target_trials")
        target_objective = raw.get("target_objective")
        if target_objective is not None:
            target_objective = _number(target_objective, "optimization.target_objective")
        maximum_failed = raw.get("maximum_failed_trials")
        if maximum_failed is not None:
            if isinstance(maximum_failed, bool):
                raise SpecError("optimization.maximum_failed_trials must not be bool")
            maximum_failed = int(maximum_failed)
            if not 0 <= maximum_failed <= 1000:
                raise SpecError("optimization.maximum_failed_trials must be between zero and 1000")
        return cls(
            study_name=_non_empty_string(
                raw.get("study_name", cls.study_name), "optimization.study_name"
            ),
            target_trials=target_trials,
            sampler_seed=int(raw.get("sampler_seed", cls.sampler_seed)),
            n_startup_trials=startup_trials,
            mass_flow_in_report=_non_empty_string(
                raw.get("mass_flow_in_report", cls.mass_flow_in_report),
                "optimization.mass_flow_in_report",
            ),
            mass_flow_out_report=_non_empty_string(
                raw.get("mass_flow_out_report", cls.mass_flow_out_report),
                "optimization.mass_flow_out_report",
            ),
            native_mass_balance_report=(
                _non_empty_string(raw['native_mass_balance_report'], 'optimization.native_mass_balance_report')
                if raw.get('native_mass_balance_report') is not None else None),
            mass_balance_relative_tolerance=tolerance,
            mass_balance_epsilon=epsilon,
            enable_legacy_mass_balance=bool(
                raw.get("enable_legacy_mass_balance", True)
            ),
            verify_invalid_parameter_gate=bool(
                raw.get("verify_invalid_parameter_gate", True)
            ),
            max_attempts_per_trial=max_attempts,
            heartbeat_seconds=heartbeat,
            trial_timeout_seconds=trial_timeout,
            conservation_checks=conservation_checks,
            numerical_monitors=numerical_monitors,
            max_wall_time_seconds=max_wall_time,
            no_improvement_trials=no_improvement,
            target_objective=target_objective,
            maximum_failed_trials=maximum_failed,
        )


@dataclass(frozen=True)
class ExperimentSpec:
    schema_version: int
    task_name: str
    connection: ConnectionSpec
    solver: SolverSpec
    parameters: tuple[ParameterSpec, ...]
    reports: tuple[ReportSpec, ...]
    design_points: tuple[DesignPointSpec, ...]
    objective: ObjectiveSpec
    parameter_constraints: tuple[ParameterConstraintSpec, ...] = ()
    constraints: tuple[ConstraintSpec, ...] = ()
    optimization: OptimizationSpec | None = None
    execution_contract: dict[str, Any] | None = None

    @classmethod
    def from_dict(cls, raw_value: Mapping[str, Any]) -> ExperimentSpec:
        raw = _mapping(raw_value, "experiment spec")
        schema_version = int(raw.get("schema_version", 1))
        if schema_version != 1:
            raise SpecError(
                f"unsupported Fluent experiment schema version: {schema_version}"
            )
        parameters_raw = raw.get("parameters")
        reports_raw = raw.get("reports")
        points_raw = raw.get("design_points")
        if not isinstance(parameters_raw, list):
            raise SpecError("parameters must be a list")
        fixed_combustion_baseline = bool(
            isinstance(raw.get("solver"), Mapping)
            and raw.get("solver", {}).get("combustion_preset")
        )
        if not parameters_raw and not fixed_combustion_baseline:
            raise SpecError("parameters must be a non-empty list")
        if not isinstance(reports_raw, list) or not reports_raw:
            raise SpecError("reports must be a non-empty list")
        if not isinstance(points_raw, list) or not points_raw:
            raise SpecError("design_points must be a non-empty list")

        parameters = tuple(
            ParameterSpec.from_dict(_mapping(item, f"parameters[{index}]"), index)
            for index, item in enumerate(parameters_raw)
        )
        parameter_by_name = {parameter.name: parameter for parameter in parameters}
        if len(parameter_by_name) != len(parameters):
            raise SpecError("parameter names must be unique")
        parameter_constraints_raw = raw.get("parameter_constraints", [])
        if not isinstance(parameter_constraints_raw, list):
            raise SpecError("parameter_constraints must be a list")
        parameter_constraints = tuple(
            ParameterConstraintSpec.from_dict(
                _mapping(item, f"parameter_constraints[{index}]"), index
            )
            for index, item in enumerate(parameter_constraints_raw)
        )
        for combination in parameter_constraints:
            unknown = sorted(set(combination.coefficients) - set(parameter_by_name))
            if unknown:
                raise SpecError(
                    f"parameter constraint {combination.name} references unknown "
                    f"parameters: {', '.join(unknown)}"
                )

        reports = tuple(
            ReportSpec.from_dict(_mapping(item, f"reports[{index}]"), index)
            for index, item in enumerate(reports_raw)
        )
        report_names = {report.name for report in reports}
        if len(report_names) != len(reports):
            raise SpecError("report names must be unique")
        from .derived_scalar import from_report
        for report in reports:
            if report.kind == 'derived_scalar':
                try:
                    from_report(report).validate_binding({r.name: r for r in reports}, report.locations)
                except ValueError as exc:
                    raise SpecError(str(exc)) from exc

        design_points: list[DesignPointSpec] = []
        point_names: set[str] = set()
        for index, item in enumerate(points_raw):
            point_raw = _mapping(item, f"design_points[{index}]")
            name = _non_empty_string(
                point_raw.get("name"), f"design_points[{index}].name"
            )
            if name in point_names:
                raise SpecError("design point names must be unique")
            point_names.add(name)
            values_raw = _mapping(
                point_raw.get("values"), f"design_points[{index}].values"
            )
            missing = sorted(set(parameter_by_name) - set(values_raw))
            extra = sorted(set(values_raw) - set(parameter_by_name))
            if missing or extra:
                raise SpecError(
                    f"design point {name} parameter mismatch; missing={missing}, extra={extra}"
                )
            values = {
                parameter_name: parameter_by_name[parameter_name].validate_value(
                    value, f"design_points[{index}].values.{parameter_name}"
                )
                for parameter_name, value in values_raw.items()
            }
            design_points.append(DesignPointSpec(name=name, values=values))

        objective = ObjectiveSpec.from_dict(_mapping(raw.get("objective"), "objective"))
        if objective.report not in report_names:
            raise SpecError(f"objective report does not exist: {objective.report}")
        constraints_raw = raw.get("constraints", [])
        if not isinstance(constraints_raw, list):
            raise SpecError("constraints must be a list")
        constraints = tuple(
            ConstraintSpec.from_dict(_mapping(item, f"constraints[{index}]"), index)
            for index, item in enumerate(constraints_raw)
        )
        for constraint in constraints:
            if constraint.report not in report_names:
                raise SpecError(
                    f"constraint report does not exist: {constraint.report}"
                )

        solver = SolverSpec.from_dict(_mapping(raw.get("solver", {}), "solver"))

        optimization_raw = raw.get("optimization")
        optimization = (
            OptimizationSpec.from_dict(_mapping(optimization_raw, "optimization"))
            if optimization_raw is not None
            else None
        )
        execution_contract_raw = raw.get("execution_contract")
        execution_contract = None
        if execution_contract_raw is not None:
            execution_contract = json.loads(
                json.dumps(_mapping(execution_contract_raw, "execution_contract"), ensure_ascii=False)
            )
        if optimization is not None:
            for parameter in parameters:
                if parameter.minimum is None or parameter.maximum is None:
                    raise SpecError(
                        f"optimized parameter {parameter.name} requires minimum and maximum"
                    )
                if parameter.minimum == parameter.maximum:
                    raise SpecError(
                        f"optimized parameter {parameter.name} requires a non-zero range"
                    )
            reports_by_name = {report.name: report for report in reports}
            if optimization.native_mass_balance_report is not None:
                report = reports_by_name.get(optimization.native_mass_balance_report)
                if (not optimization.enable_legacy_mass_balance or report is None
                        or report.kind != 'flux' or report.flux_component != 'net'
                        or report.report_type not in {None, 'flux-massflow'} or report.unit != 'kg/s'):
                    raise SpecError('native_mass_balance_report requires native mass Net and reference inlet/outlet fluxes')
                for name in (optimization.mass_flow_in_report, optimization.mass_flow_out_report):
                    reference = reports_by_name.get(name)
                    if reference is None or reference.flux_component != 'boundary' or reference.unit != 'kg/s':
                        raise SpecError('Native mass balance reference must be boundary kg/s, not source-inclusive Net')
            if optimization.enable_legacy_mass_balance:
                for label, report_name in (
                    ("mass_flow_in_report", optimization.mass_flow_in_report),
                    ("mass_flow_out_report", optimization.mass_flow_out_report),
                ):
                    report = reports_by_name.get(report_name)
                    if report is None:
                        raise SpecError(
                            f"optimization.{label} does not exist: {report_name}"
                        )
                    if report.kind != "flux":
                        raise SpecError(
                            f"optimization.{label} must reference a flux report"
                        )
            for check in optimization.conservation_checks:
                for report_name in (*check.input_reports, *check.output_reports):
                    if report_name not in reports_by_name:
                        raise SpecError(
                            f"conservation check {check.name} references unknown "
                            f"report: {report_name}"
                        )
            for monitor in optimization.numerical_monitors:
                if monitor.report not in reports_by_name:
                    raise SpecError(
                        "optimization numerical monitor references unknown report: "
                        f"{monitor.report}"
                    )
                if monitor.window > solver.iterations:
                    raise SpecError(
                        f"numerical monitor window {monitor.window} exceeds "
                        f"solver iterations {solver.iterations}"
                    )
                if solver.thermal_guard and monitor.window > solver.thermal_guard['window']:
                    raise SpecError('numerical monitor window exceeds the thermal sampling window')

        return cls(
            schema_version=schema_version,
            task_name=_non_empty_string(raw.get("task_name"), "task_name"),
            connection=ConnectionSpec.from_dict(
                _mapping(raw.get("connection", {}), "connection")
            ),
            solver=solver,
            parameters=parameters,
            reports=reports,
            design_points=tuple(design_points),
            objective=objective,
            parameter_constraints=parameter_constraints,
            constraints=constraints,
            optimization=optimization,
            execution_contract=execution_contract,
        )

    def to_dict(self) -> dict[str, Any]:
        # ``asdict`` preserves tuples, while specs cross JSON/MCP boundaries and
        # need a canonical JSON-native representation.
        raw = json.loads(json.dumps(asdict(self), ensure_ascii=False))
        if raw['connection'].get('auxiliary_inventory') is None:
            raw['connection'].pop('auxiliary_inventory', None)
        for report in raw['reports']:
            if report.get('flux_component') == 'net':
                report.pop('flux_component', None)
            for key in ('minuend_report', 'subtrahend_report', 'operation', 'pressure_reference'):
                if report.get(key) is None:
                    report.pop(key, None)
        if raw['solver'].get('thermal_guard') is None:
            raw['solver'].pop('thermal_guard', None)
        if raw['solver'].get('iteration_chunk_size') is None:
            raw['solver'].pop('iteration_chunk_size', None)
        if raw['solver'].get('iteration_extension_policy') is None:
            raw['solver'].pop('iteration_extension_policy', None)
        if raw['solver'].get('combustion_preset') is None:
            raw['solver'].pop('combustion_preset', None)
        if raw['solver'].get('numerical_policy') is None:
            raw['solver'].pop('numerical_policy', None)
        if raw.get('optimization') and raw['optimization'].get('native_mass_balance_report') is None:
            raw['optimization'].pop('native_mass_balance_report', None)
        return raw


def load_experiment_spec(path: str | os.PathLike[str]) -> ExperimentSpec:
    """Load a JSON or YAML Fluent experiment specification."""

    spec_path = Path(path)
    try:
        text = spec_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SpecError(f"cannot read Fluent experiment spec: {spec_path}") from exc
    suffix = spec_path.suffix.lower()
    try:
        if suffix in {".yaml", ".yml"}:
            try:
                import yaml
            except ImportError as exc:
                raise SpecError("PyYAML is required to load YAML Fluent specs") from exc
            raw = yaml.safe_load(text)
        else:
            raw = json.loads(text)
    except (json.JSONDecodeError, ValueError) as exc:
        raise SpecError(f"invalid Fluent experiment spec: {exc}") from exc
    return ExperimentSpec.from_dict(_mapping(raw, "experiment spec"))
