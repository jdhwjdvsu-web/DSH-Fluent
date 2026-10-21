# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Fixed-shape scanner with an opt-in strictly read-only planning mode.

Legacy scans retain their existing vector probe for compatibility. Planning
must explicitly select strict_read_only=True, which never includes that probe.
"""
from __future__ import annotations

import json
from pathlib import Path

from .direct_run import _call
from .parameter_rules import RULES, collection_path
from .runner import FluentExperimentError
from .pressure_direction import probe_code, read_only_probe_code

SCANNER_VERSION = "1.9"
MARKER = "VEGAPUNK_MODEL="
BOUNDARIES = ("velocity_inlet", "pressure_inlet", "mass_flow_inlet", "pressure_outlet", "outflow", "wall", "symmetry", "interior", "interface", "periodic", "fan", "porous_jump")


def build_introspection_code(*, strict_read_only: bool = False) -> str:
    lines = [
        "import json",
        "__vp_model = {'boundaries': [], 'materials': [], 'physics': {}, 'solver_readbacks': {}, 'reports': [], 'observations': [], 'warnings': []}",
    ]

    def probe(statement: str, label: str) -> None:
        lines.extend(["try:", *["    " + row for row in statement.splitlines()],
                      "except Exception as __vp_error:",
                      f"    __vp_model['warnings'].append({label!r} + ': ' + str(__vp_error)[:240])"])

    probe("__vp_model['fluent_version'] = str(solver.get_fluent_version())", "version")
    probe("__vp_model['product_version'] = solver.get_fluent_version().value", "product version")
    probe("__vp_model['solver_type'] = solver.settings.setup.general.solver.type.get_state()", "solver")
    probe("__vp_model['time_regime'] = solver.settings.setup.general.solver.time.get_state()", "time regime")
    probe("__vp_model['dimension'] = 2 if solver.settings.setup.general.solver.two_dim_space.is_active() else 3", "dimension")
    probe(
        "__vp_model['pressure_reference'] = {"
        "'kind': 'static_gauge', 'unit': 'Pa', "
        "'operating_pressure_pa': float(solver.settings.setup.general.operating_conditions.operating_pressure.get_state()), "
        "'source': 'solver.settings.setup.general.operating_conditions.operating_pressure.get_state', "
        "'verification': 'VERIFIED'}",
        "native operating pressure reference (SI Pa)",
    )
    for key, expression in {
        "energy": "solver.settings.setup.models.energy.enabled.get_state()",
        "turbulence": "solver.settings.setup.models.viscous.model.get_state() not in ('laminar', 'inviscid')",
        "viscous_model": "solver.settings.setup.models.viscous.model.get_state()",
        "species": "solver.settings.setup.models.species.model.get_state()",
        "multiphase": "solver.settings.setup.models.multiphase.model.get_state()",
    }.items():
        probe(f"__vp_model['physics'][{key!r}] = {expression}", key)
    probe(
        "__vp_model['solver_readbacks']['pseudo_time_formulation'] = "
        "solver.settings.solution.methods.pseudo_time_method.formulation.segregated_solver.get_state()",
        "pseudo time formulation",
    )
    probe(
        "__vp_model['solver_readbacks']['pseudo_time_courant_number'] = "
        "solver.settings.solution.controls.pseudo_time_method_local_time_step."
        "pseudo_time_courant_number.get_state()",
        "pseudo time courant",
    )
    for kind in BOUNDARIES:
        probe(f"for __vp_name in solver.settings.setup.boundary_conditions.{kind}.get_object_names():\n    __vp_model['boundaries'].append({{'name': __vp_name, 'type': {kind!r}}})", kind)
    for kind in ("fluid", "solid"):
        probe(f"for __vp_name in solver.settings.setup.materials.{kind}.get_object_names():\n    __vp_model['materials'].append({{'name': __vp_name, 'type': {kind!r}}})", kind)
    probe("__vp_model['reports'] = solver.settings.solution.report_definitions.get_state()", "reports")
    probe("__vp_model['zone_topology'] = solver.fields.field_data.surfaces()", "surface topology")
    probe("__vp_model['cell_zones'] = [{'name': name, 'type': 'fluid'} for name in solver.settings.setup.cell_zone_conditions.fluid.get_object_names()] + [{'name': name, 'type': 'solid'} for name in solver.settings.setup.cell_zone_conditions.solid.get_object_names()]", "cell zones")
    probe("__vp_model['physics']['porous_zones'] = [name for name in solver.settings.setup.cell_zone_conditions.fluid.get_object_names() if solver.settings.setup.cell_zone_conditions.fluid[name].porous_zone.porous.get_state() is True]", "porous media")
    # Fixed allowlist of get_state reads. Definitions include nonconstant property
    # laws, direction frames, fan/pressure jumps and zone source terms verbatim.
    for group, base in (("boundaries", "boundary_conditions"), ("materials", "materials"),
                        ("cell_zones", "cell_zone_conditions")):
        probe(
            f"for __vp_obj in __vp_model.get({group!r}, []):\n"
            "    try:\n"
            f"        __vp_node = getattr(solver.settings.setup.{base}, __vp_obj['type'])[__vp_obj['name']]\n"
            "        __vp_obj['definition'] = __vp_node.get_state()\n"
            f"        __vp_obj['source'] = 'solver.settings.setup.{base}.' + __vp_obj['type'] + '[' + __vp_obj['name'] + '].get_state'\n"
            "    except Exception as __vp_error:\n"
            "        __vp_obj['definition_verification'] = 'UNKNOWN'\n"
            "        __vp_model['warnings'].append(str(__vp_error)[:160])",
            group + " definitions",
        )
    probe("__vp_model['heat_sources'] = [{'name': z['name'], 'zone': z['name'], 'definition': z['definition']['source_terms'], 'source': z['source'], 'verification': 'VERIFIED'} for z in __vp_model.get('cell_zones', []) if 'source_terms' in z.get('definition', {})]", "heat source definitions")
    for rule in RULES:
        if rule.id.startswith("flow_direction_"):
            continue  # vector components are probed as a complete atomic group below
        base = f"solver.settings.{collection_path(rule)}[__vp_name]"
        node = f"{base}.{rule.path}"
        checks = f"{node}.is_active() and not {node}.is_read_only()"
        if rule.option_path:
            checks += f" and {base}.{rule.option_path}.get_state() in ('constant', 'value')"
        statement = f"for __vp_name in solver.settings.{collection_path(rule)}.get_object_names():\n"
        statement += "    try:\n"
        statement += f"        if {checks}:\n"
        statement += f"            __vp_model['observations'].append({{'rule_id': {rule.id!r}, 'collection': {rule.collection!r}, 'object_name': __vp_name, 'value': {node}.get_state(), 'native_min': {node}.min(), 'native_max': {node}.max(), 'editable': True}})\n"
        statement += "    except Exception as __vp_error:\n"
        statement += f"        __vp_model['warnings'].append({rule.id!r} + ':' + __vp_name + ': ' + str(__vp_error)[:160])"
        probe(statement, rule.id)
    from .native_control_discovery import discovery_code, MARKER as NATIVE_MARKER
    native_lines = [line for line in discovery_code().splitlines() if not line.startswith(f'print({NATIVE_MARKER!r}')]
    lines.extend(native_lines)
    lines.append("__vp_model['native_controls'] = __vp_native")
    if strict_read_only:
        lines.extend(read_only_probe_code().splitlines())
    else:
        lines.extend(probe_code().splitlines())
    lines.append(f"print({MARKER!r} + json.dumps(__vp_model, allow_nan=False))")
    return "\n".join(lines) + "\n"


async def scan_model(
    endpoint: str, connect_kwargs: dict, audit_dir: Path, *, strict_read_only: bool = False
) -> dict:
    from fastmcp import Client

    audit_dir.mkdir(parents=True, exist_ok=True)
    code = build_introspection_code(strict_read_only=strict_read_only)
    (audit_dir / "introspection.py").write_text(code, encoding="utf-8")
    owned = False
    async with Client(endpoint, timeout=600) as client:
        status = await _call(client, "session_status", {})
        if status.get("connected"):
            raise FluentExperimentError("MCP 已有活动会话；扫描不会接管或关闭它")
        try:
            await _call(client, "connect", {"connect_kwargs": connect_kwargs})
            owned = True
            validation = await _call(client, "validate_code", {"code": code})
            (audit_dir / "validation.json").write_text(json.dumps(validation, ensure_ascii=False), encoding="utf-8")
            if validation.get("status") != "ok":
                raise FluentExperimentError("模型扫描代码未通过 MCP 验证")
            result = await _call(client, "run_code", {"code": code})
            stdout = str(result.get("stdout", ""))
            (audit_dir / "stdout.log").write_text(stdout, encoding="utf-8")
            for line in reversed(stdout.splitlines()):
                if line.startswith(MARKER):
                    signature = json.loads(line[len(MARKER):])
                    if not signature.get("fluent_version") or not signature.get("boundaries"):
                        raise FluentExperimentError("模型扫描缺少版本或边界信息，拒绝生成可执行目录")
                    return signature
            raise FluentExperimentError("MCP 未返回结构化模型扫描结果")
        finally:
            if owned:
                await _call(client, "disconnect", {})
