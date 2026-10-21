# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Allowlisted scalar arithmetic over explicit, unit-checked report bindings.

V1 supports only area-averaged static pressure A minus B in the same native
pressure reference. No expression language, eval, or solver-side expression.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from collections.abc import Mapping


def validate_pressure_reference(raw):
    keys = {'kind', 'unit', 'operating_pressure_pa', 'source', 'verification'}
    if not isinstance(raw, dict) or set(raw) != keys:
        raise ValueError('Pressure reference requires explicit approved definition')
    value = raw['operating_pressure_pa']
    if (raw['kind'] != 'static_gauge' or raw['unit'] != 'Pa'
            or raw['verification'] != 'VERIFIED' or not isinstance(raw['source'], str)
            or not raw['source'].strip() or isinstance(value, bool)
            or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0):
        raise ValueError('Pressure reference must be verified static gauge pressure in Pa')
    return dict(raw)


@dataclass(frozen=True)
class SafeDerivedScalarMetric:
    name: str
    minuend_report: str
    subtrahend_report: str
    unit: str
    pressure_reference: dict
    operation: str = 'subtract'

    def validate_binding(self, reports, locations):
        if self.operation != 'subtract' or self.unit != 'Pa':
            raise ValueError('Only approved pressure subtraction in Pa is supported')
        reference = validate_pressure_reference(self.pressure_reference)
        if self.minuend_report == self.subtrahend_report:
            raise ValueError('Pressure operands must differ')
        operands = []
        for name in (self.minuend_report, self.subtrahend_report):
            report = reports.get(name)
            if (report is None or report.kind != 'surface'
                    or report.report_type != 'surface-areaavg' or report.field_name != 'pressure'
                    or report.unit != 'Pa' or len(report.locations) != 1
                    or report.pressure_reference != reference):
                raise ValueError('Pressure operands require explicit surface-areaavg static pressure, Pa and common reference')
            operands.append(report.locations[0])
        if len(set(operands)) != 2 or tuple(locations) != tuple(operands):
            raise ValueError('Pressure surface binding must be explicit, distinct and ordered A then B')

    def evaluate(self, normalized: Mapping):
        values = []
        for name in (self.minuend_report, self.subtrahend_report):
            raw = normalized.get(name, {})
            value = raw.get('value')
            if (raw.get('unit') != self.unit or isinstance(value, bool)
                    or not isinstance(value, (float, int)) or not math.isfinite(value)):
                raise ValueError('Pressure readback must be finite and explicitly in Pa: ' + name)
            values.append(value)
        value = values[0] - values[1]
        if not math.isfinite(value):
            raise ValueError('Derived pressure difference is non-finite')
        return {'value': value, 'unit': self.unit, 'operation': self.operation,
                'derived_from': [self.minuend_report, self.subtrahend_report],
                'operand_values': values, 'pressure_reference': dict(self.pressure_reference)}


def from_report(report):
    return SafeDerivedScalarMetric(report.name, report.minuend_report,
                                   report.subtrahend_report, report.unit,
                                   report.pressure_reference, report.operation)
