"""Explicit, task-bound Effusion configurations. No default choice, solver or LLM.

Each configuration is a scientific input record, not native mapping qualification.
The original Case/Data and definition hashes are rechecked on every configuration.
"""
from __future__ import annotations

from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
from uuid import uuid4

from fastapi import Request
from pydantic import Field, field_validator

from ..history import atomic_json
from ..metric_catalog import resolve_metrics
from .effusion import ANGLE_DEFINITION, NearestPolicy, digest, file_sha
from .schema import NumericRange, StrictContract, _number


class ObjectiveCandidate(StrictContract):
    metric_id: str
    display_name: str
    physical_meaning: str
    direction: str
    unit: str
    zone_or_surface: list[str]
    availability: str
    readback_source: dict
    limitations: list[str]
    report_spec: dict


def objective_candidates(profile, *, source_file):
    """Only server MetricCatalog definitions; no performance values are read."""
    rows = []
    for m in resolve_metrics(profile["signature"]):
        if m.locations != ("wall-liner",) or m.field_name != "temperature":
            continue
        rows.append(ObjectiveCandidate(metric_id=m.key, display_name=m.label,
            physical_meaning="Maximum wall-surface facet temperature; mesh-dependent hotspot" if m.report_type == "surface-facetmax"
                            else "Area-weighted mean wall-surface temperature; not coolant heat-removal rate",
            direction=m.recommended_direction, unit=m.unit, zone_or_surface=list(m.locations),
            availability="DEFINITION_AVAILABLE_RUNTIME_FIELD_UNCHECKED",
            readback_source={"source_file": str(source_file), "source_sha256": file_sha(source_file),
                             "case_sha256": profile["case_sha256"], "catalog_version": "1.2",
                             "energy": profile["signature"]["physics"].get("energy"),
                             "formal_current_inspection": False},
            limitations=["No solver response evaluated", "Not a film-cooling-effectiveness definition",
                         "Current native field/report availability must be rechecked after mapping qualification"],
            report_spec=m.report_spec()).model_dump(mode="json"))
    return rows


class ObjectiveConfigurationRequest(StrictContract):
    context_digest: str
    metric_id: str
    direction: str
    zone_or_surface: list[str]
    unit: str


class RangeConfigurationRequest(StrictContract):
    context_digest: str
    lower: float
    upper: float
    unit: str
    range_source: str = Field(min_length=4, max_length=2000)
    source_kind: str

    @field_validator("lower", "upper", mode="before")
    @classmethod
    def strict_numbers(cls, value):
        return _number(value, "configured bound")


class ConventionConfigurationRequest(StrictContract):
    context_digest: str
    convention_digest: str
    mapping_test_angle: float | None = None

    @field_validator("mapping_test_angle", mode="before")
    @classmethod
    def strict_angle(cls, value):
        return None if value is None else _number(value, "mapping test angle")


class EffusionConfigurationStore:
    def __init__(self, directory):
        self.directory = Path(directory)

    def read(self, name):
        path=self.directory/name
        if name.endswith('_configuration.json') and not path.exists():return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def context(self):
        return self.read("admission_context.json")

    def check_context(self, requested_digest):
        c = self.context()
        expected = digest({k: v for k, v in c.items() if k != "context_digest"})
        if requested_digest != c["context_digest"] or expected != c["context_digest"]:
            raise ValueError("STALE_ADMISSION_CONTEXT")
        for item in c["pinned_files"]:
            if file_sha(item["file"]) != item["sha256"]:
                raise ValueError("PINNED_ARTIFACT_CHANGED")
        return c

    def _save(self, name, payload, context):
        now = datetime.now(timezone.utc).isoformat()
        record = {"status": "CONFIGURED", "configuration_id": "effusion-config-"+uuid4().hex,
                  "created_at": now,
                  "context_digest": context["context_digest"], "payload": payload}
        record["digest"] = digest(record)
        # Retain previous configurations; no silent replacement or loss of provenance.
        target = self.directory/name
        if target.exists():
            old = self.read(name)
            if old.get("status") == "CONFIGURED":
                atomic_json(self.directory/"configuration_history"/(old["configuration_id"]+".json"), old)
        atomic_json(target, record)
        return record

    def configure_objective(self, request):
        r = ObjectiveConfigurationRequest.model_validate(request)
        c = self.check_context(r.context_digest)
        rows = self.read("objective_candidates.json")["candidates"]
        selected = next((item for item in rows if item["metric_id"] == r.metric_id), None)
        if selected is None:
            raise ValueError("OBJECTIVE_NOT_IN_METRIC_CATALOG")
        if r.direction not in ("minimize", "maximize"):
            raise ValueError("OBJECTIVE_DIRECTION_REQUIRED")
        if r.unit != selected["unit"] or r.zone_or_surface != selected["zone_or_surface"]:
            raise ValueError("OBJECTIVE_UNIT_OR_SURFACE_MISMATCH")
        return self._save("objective_configuration.json", {"metric": r.metric_id, "direction": r.direction,
            "zone_or_surface": r.zone_or_surface, "unit": r.unit, "report_spec": selected["report_spec"],
            "physical_meaning": selected["physical_meaning"]}, c)

    def configure_range(self, request):
        r = RangeConfigurationRequest.model_validate(request)
        c = self.check_context(r.context_digest)
        bounds = NumericRange(lower=r.lower, upper=r.upper, unit=r.unit)
        if bounds.unit != "deg" or not 0 < bounds.lower <= bounds.upper < 90:
            raise ValueError("NONDEGENERATE_DEG_RANGE_REQUIRED")
        if r.source_kind not in ("USER_PROJECT_DESIGN_REQUIREMENT", "REVIEWED_ENGINEERING_LIMIT"):
            raise ValueError("REFERENCE_FILES_OR_LLM_CANNOT_DEFINE_HARD_RANGE")
        return self._save("angle_range_configuration.json", {"feasible_range": bounds.model_dump(),
            "range_source": r.range_source, "source_kind": r.source_kind,
            "geometry_qualification": "PENDING; hard-domain configuration does not certify native feasibility",
            "range_digest": digest({"bounds": bounds.model_dump(), "source": r.range_source, "kind": r.source_kind})}, c)

    def configure_convention(self, request):
        r = ConventionConfigurationRequest.model_validate(request)
        c = self.check_context(r.context_digest)
        convention = self.read("hole_mapper_v2.json")
        if r.convention_digest != convention["convention_digest"]:
            raise ValueError("CONVENTION_DIGEST_MISMATCH")
        if r.mapping_test_angle is not None:
            if r.mapping_test_angle is None or not 0 < r.mapping_test_angle < 90:
                raise ValueError("EXPLICIT_MAPPING_TEST_ANGLE_REQUIRED")
        return self._save("angle_convention_configuration.json", {"convention_digest": r.convention_digest,
            "definition": ANGLE_DEFINITION, "normal_provenance": convention["normal_provenance"],
            "mapping_test_angle": r.mapping_test_angle,
            "no_solve_policy": ["NO_INITIALIZE", "NO_ITERATE", "NO_SOLVE", "WORKING_COPY_ONLY"],
            "nearest_policy": NearestPolicy().__dict__}, c)

    def state(self):
        context = self.context()
        configurations = {k: self.read(f) for k, f in (("objective", "objective_configuration.json"),
                    ("range", "angle_range_configuration.json"), ("convention", "angle_convention_configuration.json"))}
        integrity = True
        try:
            self.check_context(context["context_digest"])
        except (ValueError, OSError):
            integrity = False
        for configuration in configurations.values():
            if configuration.get("status") == "CONFIGURED":
                integrity = integrity and configuration.get("context_digest") == context["context_digest"]
                integrity = integrity and configuration.get("digest") == digest({k: v for k, v in configuration.items() if k != "digest"})
        configured = all(v.get("status") == "CONFIGURED" for v in configurations.values()) and integrity
        formal_intent = None
        if configured:
            formal_intent = {"variable": "effusion_hole_angle", "unit": "deg",
                "objective": configurations["objective"]["payload"],
                "feasible_range": configurations["range"]["payload"],
                "fixed_conditions": ["35_holes", "hole_positions", "hole_diameters", "Cd", "baseline_tangential_azimuth",
                                     "mesh", "FGM", "DPM", "materials", "main_flow_conditions", "coolant_conditions", "combustion_setup"],
                "constraints": [], "configuration_ids": [v["configuration_id"] for v in configurations.values()],
                "context_digest": context["context_digest"]}
            formal_intent["user_intent_digest"] = digest(formal_intent)
        native = self.read("runtime_tagging_audit.json")
        native_qualified = (native.get("verification_level") in ("DIRECT_RUNTIME_VERIFIED", "CONTROLLED_LOAD_VERIFIED")
            and native.get("expected") == native.get("mapped") == native.get("unique") == 35
            and all(native.get(key) == 0 for key in ("missing", "ambiguous", "duplicate"))
            and native.get("correct_wall_zone") is True and native.get("azimuth_preserved") is True
            and native.get("angle_convention_preserved") is True
            and native.get("context_digest") == context["context_digest"]
            and native.get("case_sha256") == context["case_sha256"])
        from .effusion_semantic import read_semantic_view
        semantic = read_semantic_view(self.directory, context["context_digest"]) if configured else None
        return {"context": context, "objective_candidates": self.read("objective_candidates.json"),
            "range_candidates": self.read("angle_range_candidates.json"), "mapper": self.read("hole_mapper_v2.json"),
            "references": self.read("reference_v2_comparison.json"), "configurations": configurations,
            "integrity_verified": integrity, "configuration_prerequisites_passed": configured,
            "formal_user_intent": formal_intent, "native_qualified": native_qualified,
            "model_inspector_admitted": configured and native_qualified,
            "prior_reasoner_admitted": bool(semantic),
            "semantic_prior": semantic,
            "native_mapping_smoke": self.read("native_mapping_smoke.json"),
            "prior_status": "FROZEN" if semantic else "NOT_EVALUATED", "no_current_task_solve": True,
            "next_step": "NATIVE_HOLE_FOOTPRINT_UNVERIFIED" if semantic else "NATIVE_MAPPING_QUALIFICATION_REQUIRED" if configured else "SCIENTIFIC_CONFIGURATION_REQUIRED"}


def mount_effusion_configuration(app, directory):
    """Task-local real web routes; browser is read-only off loopback.

    Configuration records supply scientific inputs; they are not approval receipts.
    """
    from fastapi import HTTPException, Request
    from fastapi.responses import JSONResponse
    directory = Path(directory)
    if not (directory/"admission_context.json").is_file():
        return
    store = EffusionConfigurationStore(directory)


    @app.get("/api/effusion/admission")
    async def state():
        return store.state()

    @app.post("/api/effusion/configure/{kind}")
    async def configure(kind: str, request: Request):
        host = request.client.host if request.client else ""
        try:
            local = ipaddress.ip_address(host).is_loopback
        except ValueError:
            local = host == "testclient"  # in-process fixture transport, not a routable hostname
        if not local:
            raise HTTPException(403, "Configuration endpoint is local only")
        if request.headers.get("Origin") not in (None, str(request.base_url).rstrip("/")):
            raise HTTPException(403, "CROSS_ORIGIN_CONFIGURATION_FORBIDDEN")
        action = {"objective": store.configure_objective, "range": store.configure_range, "convention": store.configure_convention}.get(kind)
        if action is None:
            raise HTTPException(404, "Unknown configuration kind")
        try:
            result = action(await request.json())
            return {"configuration": result, "state": store.state()}
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc
