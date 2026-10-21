# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Opt-in deterministic base/extension policy; final acceptance remains with Gate."""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class IterationExtensionPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    base_iterations: int = Field(gt=0, le=2500)
    extension_iterations: int = Field(gt=0, le=1000)
    maximum_iterations: int = Field(gt=0, le=2500)
    thermal_window_size: int = Field(ge=2, le=1000)
    temperature_stability_thresholds: dict[str, float]
    residual_thresholds: dict[str, float]
    mass_balance_threshold: float
    energy_balance_threshold: float
    policy_version: Literal[1] = 1
    preset_basis: list[dict]
    confidence: float = Field(ge=0, le=1)
    assumptions: list[str]
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")

    @staticmethod
    def fingerprint(raw: dict) -> str:
        body = {k: v for k, v in raw.items() if k != 'digest'}
        return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False,
            allow_nan=False, separators=(',', ':')).encode()).hexdigest()

    @model_validator(mode='after')
    def server_safety_rules(self):
        # Approved server bounds, independent of a candidate or an LLM response.
        if (self.base_iterations <= self.thermal_window_size
                or self.extension_iterations <= self.thermal_window_size
                or self.maximum_iterations < self.base_iterations
                or (self.maximum_iterations-self.base_iterations) % self.extension_iterations):
            raise ValueError('Invalid base/window/extension/hard-limit relationship')
        values = [*self.temperature_stability_thresholds.values(),
                  *self.residual_thresholds.values(), self.mass_balance_threshold, self.energy_balance_threshold]
        if (len(self.temperature_stability_thresholds) != 2 or not self.residual_thresholds
                or not self.preset_basis or not self.assumptions
                or any(not math.isfinite(v) or v <= 0 for v in values)
                or not 0 < self.mass_balance_threshold < 1
                or not 0 < self.energy_balance_threshold < 1):
            raise ValueError('Finite, positive approved convergence criteria and preset evidence required')
        if self.digest != self.fingerprint(self.model_dump()):
            raise ValueError('Iteration extension policy digest mismatch')
        return self

    def require_solver_binding(self, iterations, guard, residuals):
        if (not guard or iterations != self.base_iterations
                or guard['window'] != self.thermal_window_size
                or self.temperature_stability_thresholds != {
                    name: guard['temperature_span_K'] for name in guard['temperature_reports']}
                or residuals != self.residual_thresholds
                or guard['mass_relative_tolerance'] != self.mass_balance_threshold
                or guard['heat_relative_tolerance'] != self.energy_balance_threshold):
            raise ValueError('Extension policy must preserve the approved solver/Gate criteria')


def classify_convergence(policy, thermal, reports, stdout, *, integrity=True, solver_ok=True,
                         temperature_readback=None):
    """Use existing window evaluation; uncertain/missing evidence never extends."""
    failure = 'NON_EXTENDABLE_FAILURE'
    if (not integrity or not solver_ok or thermal.get('samples') != policy.thermal_window_size
            or thermal.get('error') or not thermal.get('residual_window_complete')
            or not thermal.get('residual_window_finite')
            or re.search(r'divergence detected|floating point exception|segmentation (?:fault|violation)|fatal error', stdout, re.I)):
        return failure
    values = [r.get('value') for r in reports.values()]
    metrics = [thermal.get('mass_error_max'), thermal.get('heat_error_max'),
               *thermal.get('temperature_spans_K', {}).values()]
    if any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in values+metrics):
        return failure
    temperatures = temperature_readback if temperature_readback is not None else reports
    if any(name not in temperatures or not math.isfinite(temperatures[name]['value'])
           or temperatures[name]['value'] <= 0
           for name in policy.temperature_stability_thresholds):
        return failure
    # No approved recovery rule exists for failed conservation: stop conservatively.
    if (thermal['mass_error_max'] > policy.mass_balance_threshold
            or thermal['heat_error_max'] > policy.energy_balance_threshold):
        return failure
    if thermal.get('passed') is True:
        return 'CONVERGED'
    if set(thermal.get('temperature_spans_K', {})) != set(policy.temperature_stability_thresholds):
        return failure
    return 'EXTENDABLE_NOT_CONVERGED'


def stop_reason(classification, iterations, policy):
    if classification == 'EXTENDABLE_NOT_CONVERGED':
        return 'NOT_CONVERGED_AT_MAX_ITERATIONS' if iterations >= policy.maximum_iterations else None
    return classification
