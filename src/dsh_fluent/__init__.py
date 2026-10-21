# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Deterministic Ansys Fluent experiment integration for Vegapunk.

The package intentionally keeps PyFluent-MCP in a separate process.  Vegapunk
only depends on the MCP protocol and a constrained experiment specification.
"""

from .runner import (
    FluentExperimentError,
    FluentExperimentRunner,
    FluentStateUncertainError,
)
from .directive import OptimizationDirective, load_optimization_directive
from .spec import ExperimentSpec, OptimizationSpec, SpecError, load_experiment_spec

__all__ = [
    "ExperimentSpec",
    "FluentExperimentError",
    "FluentExperimentRunner",
    "FluentStateUncertainError",
    "OptimizationSpec",
    "OptimizationDirective",
    "SpecError",
    "load_experiment_spec",
    "load_optimization_directive",
]
