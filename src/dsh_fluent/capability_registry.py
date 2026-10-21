# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Versioned facts exposed to, but never selected on behalf of, the LLM."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from .metric_catalog import MetricCandidate
from .model_profile import UIParameter


CAPABILITY_REGISTRY_VERSION = "3.6"


@dataclass(frozen=True)
class Capability:
    capability_id: str
    version: str
    semantic_keys: tuple[str, ...]
    supported_zone_types: tuple[str, ...]
    required_physics: tuple[str, ...]
    required_model_capabilities: tuple[str, ...]
    available_parameter_ids: tuple[str, ...]
    available_metric_ids: tuple[str, ...]
    source_unit: str
    native_unit: str
    hard_range: tuple[float, float] | None
    coordinate_system: str | None
    assumptions: tuple[str, ...]
    description: str
    executable: bool

    def public_dict(self) -> dict[str, Any]:
        return asdict(self)


class CapabilityRegistry:
    """Case-scoped view over versioned server capabilities."""

    def __init__(
        self,
        profile: Mapping[str, Any],
        parameters: Mapping[str, UIParameter],
        metrics: Mapping[str, MetricCandidate],
    ) -> None:
        self.profile = profile
        self.parameters = dict(parameters)
        self.metrics = dict(metrics)
        self.version = CAPABILITY_REGISTRY_VERSION
        self._capabilities = self._build()

    def _build(self) -> dict[str, Capability]:
        metric_ids = tuple(sorted(self.metrics))
        result: dict[str, Capability] = {}
        for parameter in self.parameters.values():
            if parameter.rule_id.startswith("flow_direction_"):
                continue  # a single component is not an independent DIRECT control
            capability_id = f"direct.{parameter.rule_id or 'numeric'}.v1"
            current = result.get(capability_id)
            position = (parameter.native_control or {}).get('kind') == 'perforated_wall_position.v1'
            ids = tuple(sorted({*(current.available_parameter_ids if current else ()), parameter.key}))
            result[capability_id] = Capability(
                capability_id=capability_id,
                version="1.0",
                semantic_keys=(parameter.rule_id or parameter.key,),
                supported_zone_types=(parameter.category,),
                required_physics=(),
                required_model_capabilities=("qualified_native_position_array", "paired_wall_polygon_intersection", "four_linked_position_components") if position else (("native_discrete_axis_group", "mesh_wall_normal_readback") if parameter.native_control else ("active_constant_numeric_parameter",)),
                available_parameter_ids=ids,
                available_metric_ids=metric_ids,
                source_unit=parameter.unit,
                native_unit=parameter.unit,
                hard_range=None if position else (parameter.hard_min, parameter.hard_max),
                coordinate_system=parameter.native_control['reference'] if parameter.native_control else None,
                assumptions=("原生孔位四变量完整联动；旋转双端点并保留每孔局部方向；每个候选先经两侧真实网格交会/间距Gate，再正式文件导入和读回；需用户批准搜索域、K先验和基线执行；孔位资格不等于求解收敛",) if position else (("原生孔轴组联动，固定锚点、轴长、方位、孔径和流量系数；不是入口方向代理；软件角度域不等于可行搜索范围",) if parameter.native_control else ("一对一绑定到扫描确认的活动、非只读常数节点",)),
                description=f"直接控制 {parameter.label}",
                executable=True,
            )

        direction_groups = {}
        for parameter in self.parameters.values():
            if parameter.rule_id in {"flow_direction_x", "flow_direction_y", "flow_direction_z"}:
                group = direction_groups.setdefault((parameter.collection_path, parameter.object_name), {})
                group[parameter.rule_id] = parameter.key
        direction_ids = tuple(sorted(key for group in direction_groups.values()
                                     if set(group) == {"flow_direction_x", "flow_direction_y", "flow_direction_z"}
                                     for key in group.values()))
        result["mapped.fan_incidence_2d.v1"] = Capability(
            capability_id="mapped.fan_incidence_2d.v1",
            version="1.1",
            semantic_keys=("fan_installation_angle", "wind_direction", "relative_incidence_angle"),
            supported_zone_types=("pressure_inlet", "velocity_inlet"),
            required_physics=("flow",),
            required_model_capabilities=("flow_direction_x", "flow_direction_y"),
            available_parameter_ids=direction_ids,
            available_metric_ids=metric_ids,
            source_unit="deg",
            native_unit="dimensionless",
            hard_range=(-360.0, 360.0),
            coordinate_system="Case coordinate system; XY plane",
            assumptions=("固定几何代理", "每个入口必须选完整 XYZ；每个向量独立归一化；XY代理的Z必须为0"),
            description="入射角映射到扫描确认的入口方向分量；可同一角度联动多个入口，逐入口输出完整XYZ",
            executable=bool(direction_ids),
        )
        return result

    def get(self, capability_id: str) -> Capability | None:
        return self._capabilities.get(capability_id)

    def require(self, capability_id: str) -> Capability:
        capability = self.get(capability_id)
        if capability is None:
            raise ValueError(f"capability_id 不属于服务端 Capability Registry：{capability_id}")
        return capability

    def available(self) -> list[dict[str, Any]]:
        return [item.public_dict() for item in self._capabilities.values()]

    def validate_parameter_ids(self, capability_id: str, parameter_ids: Iterable[str]) -> list[str]:
        capability = self.require(capability_id)
        errors = []
        for parameter_id in parameter_ids:
            if parameter_id not in self.parameters:
                errors.append(f"parameter_id 不属于当前扫描目录：{parameter_id}")
            elif parameter_id not in capability.available_parameter_ids:
                errors.append(f"parameter_id 不属于能力 {capability_id}：{parameter_id}")
        if not capability.executable:
            errors.append(f"当前 Case 缺少能力 {capability_id} 所需的全部底层参数")
        return errors

    def validate_metric_ids(self, capability_id: str, metric_ids: Iterable[str]) -> list[str]:
        capability = self.require(capability_id)
        return [
            f"metric_id 不属于能力 {capability_id}：{metric_id}"
            for metric_id in metric_ids
            if metric_id not in self.metrics or metric_id not in capability.available_metric_ids
        ]

    def _case_evidence(self) -> dict[str, Any]:
        """Return system-owned facts that a planning node may safely cite.

        Paths never enter the model context.  The selected Case identity and a
        same-stem data artifact are converted to immutable fingerprints, while
        existing Fluent report definitions are reduced to their public names
        and physical selections.
        """

        from .position_qualification import catalog_view
        signature, position_compatibility = catalog_view(self.profile)
        reports: list[dict[str, Any]] = []
        report_groups = signature.get("reports") or signature.get("existing_reports") or {}
        for kind, definitions in report_groups.items():
            if not isinstance(definitions, Mapping):
                continue
            for name, definition in definitions.items():
                if not isinstance(definition, Mapping):
                    continue
                selections = (
                    definition.get("boundaries")
                    or definition.get("surface_names")
                    or definition.get("cell_zones")
                    or []
                )
                reports.append(
                    {
                        "name": str(definition.get("name") or name),
                        "kind": str(kind),
                        "report_type": definition.get("report_type"),
                        "field": definition.get("field"),
                        "selections": list(selections),
                    }
                )

        paired_data: dict[str, Any] | None = None
        case_value = self.profile.get("case_file")
        if case_value:
            case_path = Path(str(case_value))
            if case_path.name.lower().endswith(".cas.h5"):
                data_path = case_path.with_name(case_path.name[:-7] + ".dat.h5")
                if data_path.is_file():
                    digest = hashlib.sha256()
                    with data_path.open("rb") as handle:
                        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                            digest.update(chunk)
                    paired_data = {
                        "artifact_reference": "paired-case-data",
                        "sha256": digest.hexdigest(),
                        "same_stem_as_selected_case": True,
                    }

        physics = signature.get("physics") or signature.get("physical_models") or {}
        energy_enabled = physics.get("energy") is True
        species_model = physics.get("species")
        if isinstance(species_model, Mapping):
            species_model = species_model.get("option") or species_model.get("model")
        fluid_zones = sorted(
            str(item.get("name"))
            for item in signature.get("cell_zones", [])
            if isinstance(item, Mapping) and item.get("type") == "fluid" and item.get("name")
        )
        combustion_presets: list[dict[str, Any]] = []
        if energy_enabled and species_model == "partially-premixed-combustion" and fluid_zones:
            combustion_presets.append({
                "preset_id": "fgm-staged-ignition-v1",
                "eligibility": {
                    "energy_enabled": True,
                    "species_model": "partially-premixed-combustion",
                    "fluid_cell_zones": fluid_zones,
                },
                "configurable_stage_budget": {
                    'cold_iterations': {'minimum': 1, 'maximum': 10000},
                    'reacting_iterations': {'minimum': 1, 'maximum': 10000},
                    'sample_interval': {'minimum': 1, 'maximum': 10000},
                    'total_iterations_maximum': 10000,
                    'maximum_reacting_samples': 1000,
                    'instruction': 'Defaults are not convergence evidence. V3 may propose a different bounded stage budget for human approval; no residual/Gate relaxation and no runtime Codex continuation.'},
                "recommended_defaults": {
                    "initialization": "hybrid",
                    "cold_iterations": 300,
                    "reacting_iterations": 400,
                    "sample_interval": 100,
                    "ignition_patch": {
                        "domain": "mixture",
                        "cell_zone": fluid_zones[0],
                        "variable": "progress-variable",
                        "reference_frame": "Relative to Cell Zone",
                        "value": 1.0,
                    },
                },
                "contract": (
                    "The planning agent copies the protected initialization/ignition fields; stage counts "
                    "may be proposed within configurable_stage_budget for explicit human approval. "
                    "Cold solve, ignition patch, reacting solve, evidence capture and Gate are one "
                    "native Runner contract; no external stage orchestration is permitted."
                ),
            })

        return {
            "selected_case_sha256": self.profile.get("case_sha256"),
            "scientific_companion_inventory": self.profile.get('auxiliary_inventory'),
            "model_signature_sha256": self.profile.get("signature_sha256"),
            "paired_data_artifact": paired_data,
            "initial_solution_contract": {
                "default": "case_only",
                "paired_data_presence_is_not_execution_binding": True,
                "paired_data_execution_requires": "explicit approved thermal_guard initial data binding",
                "scientific_companion_inventory_is_initial_solution": False,
            },
            "existing_reports": sorted(reports, key=lambda item: (item["kind"], item["name"])),
            "solver_readbacks": dict(signature.get("solver_readbacks") or {}),
            "read_only_run_diagnostic_catalog": {
                "version": "1.0", "interface": "POST /api/models/run-diagnostics",
                "scope": "Persisted terminal native Job evidence only; no Fluent/MCP calls, CFD, setting or Gate change",
                "requires": "Explicit residual_window, rolling_windows, metric_samples and phase; Job must match selected Case SHA",
                "outputs": ["raw residual windows and signed trend/span/oscillation", "native objective and complete mass sample windows",
                            "bound native monitor/DPM settings or explicit UNKNOWN", "prequalified single policies, never inferred domains"],
                "limits": "Descriptive only, no stability/Gate thresholds or independent-repeatability claim; missing/partial/conflicting histories remain unknown",
            },
            "read_only_run_diagnostic_findings": self.profile.get('run_diagnostic_findings', [])[-3:],
            "qualified_numerical_policy_catalog": [
                {'policy': item['policy'], 'qualification_status': item['qualification_status'],
                 'native_range_status': item['native_range_status'],
                 'contract': 'Only this qualified value, not a discovered range. Requires new V3 proposal and human CFD approval; applied/read back/protected before initialization in one atomic native Runner transaction. No physical/randomization/monitor/Gate changes.'}
                for item in self.profile.get('numerical_qualifications', [])],
            "native_perforated_model_flags": signature.get('native_controls', {}).get('model_flags', {}),
            "native_position_arrays": signature.get('native_controls', {}).get('position_arrays', []),
            "position_qualification_compatibility": position_compatibility,
            "qualified_native_position_arrays": [
                {'index':a['index'], 'surface':a['surface'], 'layout':a['layout'],
                 'frame':a['frame'], 'task_id':a['task_id'], 'case_sha256':a['case_sha256'],
                 'adapter_sha256':a['adapter_sha256'], 'qualification':a['qualification'],
                 'search_domain_approved':False,
                 'required_linked_variables':['axial_shift','axial_pitch','circumferential_shift','circumferential_pitch'],
                 'instruction':'Native position controls, NOT CAD remeshing or inclination proxy. All four DIRECT components together; propose bounds from paired wall evidence then request human domain/prior/baseline execution approval. No trusted convergence implied.'}
                for a in signature.get('native_controls', {}).get('position_groups', [])],
            "wall_thermal_conditions": [
                {'surface': b['name'], 'thermal': b.get('definition', {}).get('thermal'), 'verification': 'NATIVE_SETTINGS_READBACK'}
                for b in signature.get('boundaries', []) if b.get('type') == 'wall'
            ],
            "native_axis_groups": [{
                'group_index': g['index'], 'hole_count': len(g['frames']),
                'injection_surface': g['state']['injection_thread'],
                'extraction_surface': g['state'].get('extraction_thread'),
                'coupled': g['state'].get('coupled'),
                'native_method': g['state']['holes_setup']['method'],
                'baseline_angle_range_deg': [min(f['baseline_angle_deg'] for f in g['frames']), max(f['baseline_angle_deg'] for f in g['frames'])],
                'reference': g['reference'],
                'mesh_frame_max_distance_m': max(f['distance_m'] for f in g['frames']),
                'verification': 'NATIVE_MESH_READBACK',
            } for g in signature.get('native_controls', {}).get('axis_groups', []) if g.get('frames')],
            "configured_ui_model_preset": ({
                'kind':'CONFIGURED_EXECUTION_POLICY',
                'solver_requirements':self.profile['ui_model_preset']['solver_requirements'],
                'instruction':'Copy only solver_requirements into task.solver_requirements; budgets and display metadata are separate.'
            } if self.profile.get('ui_model_preset') else None),
            "combustion_preset_catalog": combustion_presets,
            "execution_invariants": [
                "每个 Trial 从相同 Case 基线及其批准的配对 data 重新加载",
                "执行器只写入已批准的原生参数；其余几何、网格、材料、物理模型和边界设置由 Case SHA256 固定",
                "非参数化固定设置不需要用户提供虚构的参数 ID",
            ],
        }

    def llm_context(self) -> dict[str, Any]:
        return {
            "registry_version": self.version,
            "capabilities": self.available(),
            "case_parameter_ids": [item.public_dict() for item in self.parameters.values()],
            "case_metric_ids": [item.public_dict() for item in self.metrics.values()],
            "case_evidence": self._case_evidence(),
        }
