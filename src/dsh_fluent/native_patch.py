# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Fixed-shape scalar patch with whole-zone native min/max readback.

No zone-name inference or Case parsing: callers bind a reviewed native zone and
field. Explicit custom-function arguments avoid ambiguous native command defaults.
"""
from __future__ import annotations


def patch_lines(domain: str, zone: str, variable_expression: str, reference: str,
                value: float, *, evidence_name: str) -> list[str]:
    # variable_expression is a fixed generator-owned symbol, never an LLM path.
    if variable_expression != '__vp_patch_native':
        raise ValueError('Patch generator requires its fixed native-variable symbol')
    return [
        "solver.settings.solution.initialization.patch.calculate_patch("
        f"domain={domain!r}, cell_zones={[zone]!r}, variable=__vp_patch_native, "
        f"reference_frame={reference!r}, use_custom_field_function=False, "
        f"custom_field_function_name='', value={value!r})",
        "__vp_patch_names = []",
        "for __vp_suffix, __vp_type in [('min', 'volume-min'), ('max', 'volume-max')]:",
        "    __vp_name = 'vp-native-patch-' + __vp_suffix",
        "    solver.settings.solution.report_definitions.volume[__vp_name] = {}",
        "    __vp_report = solver.settings.solution.report_definitions.volume[__vp_name]",
        "    __vp_report.report_type = __vp_type",
        "    __vp_report.field = __vp_patch_native",
        f"    __vp_report.cell_zones = {[zone]!r}",
        "    __vp_patch_names.append(__vp_name)",
        "__vp_patch_raw = solver.settings.solution.report_definitions.compute(report_defs=__vp_patch_names)",
        "__vp_patch_values = {}",
        "for __vp_row in __vp_patch_raw:",
        "    for __vp_name in __vp_patch_names:",
        "        if __vp_name in __vp_row:",
        "            __vp_patch_values[__vp_name] = float(__vp_row[__vp_name][0])",
        "if len(__vp_patch_values) != 2:",
        "    raise ValueError('Native patch field min/max readback missing')",
        "for __vp_value in __vp_patch_values.values():",
        f"    if not abs(__vp_value - {value!r}) <= 1e-8:",
        "        raise ValueError('Native patch field min/max mismatch')",
        f"{evidence_name} = {{'verified': True, 'domain': {domain!r}, 'cell_zone': {zone!r}, "
        f"'native_variable': __vp_patch_native, 'target_value': {value!r}, "
        "'min': __vp_patch_values['vp-native-patch-min'], 'max': __vp_patch_values['vp-native-patch-max']}",
    ]
