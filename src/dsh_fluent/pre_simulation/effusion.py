# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Auditable perforated-wall inclination mapping. No solver or search operations.

Point-point coordinates specify a cylinder axis, not a native Fluent scalar
angle. This module declares a project convention explicitly and preserves the
baseline tangential azimuth. Registration is not execution authority.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path


PARAMETER_ID = "effusion_hole_angle"
MAPPING_ID = "effusion_hole_angle.v1"
MAPPING_VERSION = "1"
ANGLE_DEFINITION = "inclination from local wall tangent plane; baseline tangential azimuth frozen"
STATUSES = {"EXACT", "VERIFIED_NEAREST", "AMBIGUOUS", "MISSING", "DUPLICATE"}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False, separators=(",", ":")).encode()).hexdigest()


def file_sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def norm(a):
    return math.sqrt(dot(a, a))


def unit(a):
    if len(a) != 3 or not all(math.isfinite(v) for v in a) or norm(a) < 1e-12:
        raise ValueError("Invalid 3D direction")
    return tuple(v / norm(a) for v in a)


@dataclass(frozen=True)
class Hole:
    hole_id: str
    position: tuple[float, float, float]
    point2: tuple[float, float, float]
    diameter: float
    cd: float
    normal: tuple[float, float, float]

    def __post_init__(self):
        unit(self.direction)
        if not all(math.isfinite(x) for x in (*self.position, *self.point2, self.diameter, self.cd)):
            raise ValueError("Nonfinite hole definition")
        if self.diameter <= 0 or not 0 < self.cd <= 1 or abs(norm(self.normal) - 1) > 1e-9:
            raise ValueError("Invalid diameter, coefficient or normal")

    @property
    def direction(self):
        return unit(sub(self.point2, self.position))

    @property
    def inclination(self):
        return math.degrees(math.asin(min(1, abs(dot(self.direction, self.normal)))))

    @property
    def tangent(self):
        d, n = self.direction, self.normal
        return unit(tuple(d[i] - dot(d, n) * n[i] for i in range(3)))

    @property
    def azimuth(self):
        # Cylindrical reference: axial +Z projected onto local tangent plane.
        n = self.normal
        z = unit(tuple((1.0 if i == 2 else 0.0) - n[2] * n[i] for i in range(3)))
        c = (n[1]*z[2]-n[2]*z[1], n[2]*z[0]-n[0]*z[2], n[0]*z[1]-n[1]*z[0])
        return math.degrees(math.atan2(dot(self.tangent, c), dot(self.tangent, z)))


@dataclass(frozen=True)
class HoleSetIdentity:
    hole_set_id: str
    source_file: str
    source_sha256: str
    case_file: str
    case_sha256: str
    wall_zone: str
    extraction_wall_zone: str
    holes: tuple[Hole, ...]
    normal_provenance: str
    coordinate_system: str = "Case Cartesian SI (m); cylindrical liner axis +Z"

    def __post_init__(self):
        if len(self.holes) != 35 or len({h.hole_id for h in self.holes}) != 35:
            raise ValueError("Approved set requires 35 unique hole identities")
        if len({h.position for h in self.holes}) != 35:
            raise ValueError("Duplicate hole positions")
        for h in self.holes:
            h.tangent  # reject normal-axis degeneracy

    def public_dict(self):
        result = asdict(self)
        result.update(hole_count=35, expected_hole_ids=[h.hole_id for h in self.holes],
                      source_definition="Fluent discrete point-point ext-discrete cylinder axes",
                      angle_reference_definition=ANGLE_DEFINITION)
        for row, hole in zip(result["holes"], self.holes):
            row.update(baseline_direction=hole.direction, baseline_inclination=hole.inclination,
                       baseline_azimuth=hole.azimuth)
        result["hole_set_digest"] = digest(result)
        return result


def parse_input(path):
    """Strict one-pair SI reader; arbitrary header order and row order normalized."""
    lines = [x.strip() for x in Path(path).read_text(encoding="utf-8-sig").splitlines()
             if x.strip() and not x.lstrip().startswith("//")]
    if len(lines) < 8 or lines[0] != "1" or lines[4] != "discrete point-point ext-discrete":
        raise ValueError("Unsupported perforated-wall definition")
    if not lines[3].startswith("coupled ") or lines[5] != "dynamic incompressible":
        raise ValueError("Unsupported coupling or flow formulation")
    header = lines[6].lstrip("%").split()
    if not lines[6].startswith("%") or set(header) != {"x1", "y1", "z1", "x2", "y2", "z2", "diameter", "cd"} or len(header) != 8:
        raise ValueError("Invalid hole header")
    rows = []
    for line in lines[7:]:
        values = [float(x) for x in line.split()]
        if len(values) != 8 or not all(math.isfinite(v) for v in values):
            raise ValueError("Invalid hole row")
        row = dict(zip(header, values))
        rows.append(row)
    rows.sort(key=lambda r: (r["z1"], -r["y1"], r["x1"]))
    return lines[2], lines[3].split()[1], rows


def identify(source, case):
    wall, extraction, rows = parse_input(source)
    holes = tuple(Hole(f"hole-{i:02d}", tuple(r[k] for k in ("x1", "y1", "z1")),
                       tuple(r[k] for k in ("x2", "y2", "z2")), r["diameter"], r["cd"],
                       unit((r["x1"], r["y1"], 0))) for i, r in enumerate(rows, 1))
    return HoleSetIdentity("effusion-official-35", str(Path(source).resolve()), file_sha(source),
                           str(Path(case).resolve()), file_sha(case), wall, extraction, holes,
                           "DRAFT analytic cylindrical radial normal at Point1; requires mesh-normal/semantics review")


@dataclass(frozen=True)
class EffusionMapping:
    hole_set: HoleSetIdentity | None = None
    mapping_id: str = MAPPING_ID
    version: str = MAPPING_VERSION
    input_variables: tuple[str, ...] = (PARAMETER_ID,)
    output_rule_ids: tuple[str, ...] = (PARAMETER_ID,)
    input_unit: str = "deg"
    output_unit: str = "35 point-point cylinder definitions (m)"
    formula: str = "d(theta)=cos(theta)*frozen_baseline_tangent + sign(d0 dot n)*sin(theta)*n"

    def forward(self, angle_deg):
        """Pure definition generation, NOT authorization to mutate Fluent."""
        if self.hole_set is None:
            raise ValueError("Mapping requires a bound HoleSetIdentity")
        if isinstance(angle_deg, bool) or not isinstance(angle_deg, (float, int)) or not math.isfinite(angle_deg) or not 0 < angle_deg < 90:
            raise ValueError("Nondegenerate geometric convention requires 0 < angle < 90 deg; not an approved feasible range")
        theta = math.radians(angle_deg)
        rows = []
        for h in self.hole_set.holes:
            sign = 1 if dot(h.direction, h.normal) >= 0 else -1
            direction = tuple(math.cos(theta)*t + sign*math.sin(theta)*n for t, n in zip(h.tangent, h.normal))
            length = norm(sub(h.point2, h.position))
            end = tuple(p + length*d for p, d in zip(h.position, direction))
            rows.append({"hole_id": h.hole_id, "position": h.position, "point2": end,
                         "direction": direction, "inclination_deg": float(angle_deg),
                         "azimuth_deg": h.azimuth, "diameter": h.diameter, "cd": h.cd, "unit": "m"})
        return rows


def reference_compare(identity, path, angle):
    wall, extraction, rows = parse_input(path)
    mapped = EffusionMapping(identity).forward(angle)
    failures = []
    errors = []
    if len(rows) != 35 or wall != identity.wall_zone or extraction != identity.extraction_wall_zone:
        failures.append("count or wall identity")
    for row, expected, baseline in zip(rows, mapped, identity.holes):
        actual = Hole(baseline.hole_id, tuple(row[k] for k in ("x1", "y1", "z1")),
                      tuple(row[k] for k in ("x2", "y2", "z2")), row["diameter"], row["cd"], baseline.normal)
        checks = {"position": norm(sub(actual.position, baseline.position)) < 1e-9,
                  "diameter": abs(actual.diameter-baseline.diameter) < 1e-9,
                  "cd": abs(actual.cd-baseline.cd) < 1e-9,
                  "direction": norm(sub(actual.direction, expected["direction"])) < 1e-6,
                  "inclination": abs(actual.inclination-angle) < 1e-4,
                  "azimuth": abs(actual.azimuth-baseline.azimuth) < 1e-4}
        errors.append({"hole_id": baseline.hole_id, "checks": checks,
                       "inclination_error_deg": actual.inclination-angle,
                       "azimuth_error_deg": actual.azimuth-baseline.azimuth})
        if not all(checks.values()):
            failures.append(baseline.hole_id)
    return {"file": str(path), "sha256": file_sha(path), "angle_deg": angle,
            "status": "FAIL" if failures else "PASS", "failures": failures, "holes": errors,
            "comparison": "canonical normalized axes, not arbitrary Point2 length",
            "ordering": "z1 ascending, y1 descending, x1 ascending", "unit": "m",
            "permitted_use": "MAPPING_VALIDATION_ONLY; never performance evidence"}


@dataclass(frozen=True)
class NearestPolicy:
    tolerance_m: float = 0.0005
    ambiguity_gap_m: float = 0.000001
    minimum_axis_normal_cosine: float = 0.05
    version: str = "effusion-nearest.v1"
    rationale: str = "Fixed before audit: quarter of official 2mm diameter; no post-result enlargement"

    def __post_init__(self):
        if not all(math.isfinite(x) and x > 0 for x in (self.tolerance_m, self.ambiguity_gap_m, self.minimum_axis_normal_cosine)):
            raise ValueError("Invalid nearest policy")
        if self.minimum_axis_normal_cosine > 1 or self.ambiguity_gap_m > self.tolerance_m:
            raise ValueError("Invalid nearest policy geometry")

    def classify(self, *, distance, runner_up, correct_zone, aligned):
        if not correct_zone or not aligned or not math.isfinite(distance) or distance > self.tolerance_m:
            return "MISSING"
        if runner_up is not None and (not math.isfinite(runner_up) or runner_up-distance <= self.ambiguity_gap_m):
            return "AMBIGUOUS"
        return "VERIFIED_NEAREST"


class HoleSetConsistencyGate:
    def evaluate(self, identity, audit, *, semantics_verified, references_pass, runtime_readback_verified):
        rows = audit["holes"]
        if any(r["status"] not in STATUSES for r in rows):
            raise ValueError("Invalid mapping status")
        ids = [r["hole_id"] for r in rows]
        faces = [r["mapped_face_id"] for r in rows if r["mapped_face_id"] is not None]
        counts = Counter(r["status"] for r in rows)
        checks = {"expected_holes_35": len(identity.holes) == 35,
                  "all_expected_identities": len(ids) == 35 and set(ids) == {h.hole_id for h in identity.holes},
                  "mapped_holes_35": len(faces) == 35,
                  "unique_mappings_35": len(set(faces)) == 35,
                  "missing_zero": counts["MISSING"] == 0,
                  "ambiguous_zero": counts["AMBIGUOUS"] == 0,
                  "duplicate_zero": counts["DUPLICATE"] == 0 and len(faces) == len(set(faces)),
                  "wall_zone": all(r["wall_zone"] == identity.wall_zone for r in rows),
                  "case_binding": audit.get("case_sha256") == identity.case_sha256,
                  "hole_set_binding": audit.get("hole_set_digest") == identity.public_dict()["hole_set_digest"],
                  "angle_definition": semantics_verified and audit.get("angle_definition") == ANGLE_DEFINITION,
                  "azimuth_preserved": references_pass,
                  "mapping_version": audit.get("mapping_id") == MAPPING_ID and audit.get("mapping_version") == MAPPING_VERSION,
                  "actual_fluent_tag_readback": runtime_readback_verified}
        return {"passed": all(checks.values()), "checks": checks,
                "expected": 35, "mapped": len(faces), "unique": len(set(faces)),
                "missing": counts["MISSING"], "ambiguous": counts["AMBIGUOUS"], "duplicate": counts["DUPLICATE"],
                "blocking_reasons": [k for k, v in checks.items() if not v]}


@dataclass(frozen=True)
class EffusionParameterBinding:
    identity: HoleSetIdentity
    audit: dict
    semantics_verified: bool
    references_pass: bool
    runtime_readback_verified: bool
    native_mapping_adapter_verified: bool = False

    @property
    def gate(self):
        result = HoleSetConsistencyGate().evaluate(self.identity, self.audit,
            semantics_verified=self.semantics_verified, references_pass=self.references_pass,
            runtime_readback_verified=self.runtime_readback_verified)
        result["checks"]["native_mapping_adapter_verified"] = self.native_mapping_adapter_verified
        if not self.native_mapping_adapter_verified:
            result["blocking_reasons"].append("native_mapping_adapter_verified")
            result["passed"] = False
        return result

    def validate_files(self, case_sha):
        return (case_sha == self.identity.case_sha256 == file_sha(self.identity.case_file)
                and self.identity.source_sha256 == file_sha(self.identity.source_file))

    def public_dict(self):
        return {"parameter_id": PARAMETER_ID, "display_name": "Effusion Hole Inclination Angle",
                "unit": "deg", "scope": "approved 35-hole perforated-wall set", "variable_type": "continuous",
                "mapping_type": "PERFORATED_WALL_HOLE_SET", "mapping_id": MAPPING_ID,
                "mapping_version": MAPPING_VERSION, "target": self.identity.hole_set_id,
                "hole_set_digest": self.identity.public_dict()["hole_set_digest"],
                "executable": self.gate["passed"], "gate": self.gate, "feasible_range": None}


def prior_admission(*, binding, objective, feasible_source, profile_verified, features_available, evidence_frozen):
    """No UserIntent defaults are allowed to manufacture a formal objective."""
    reasons = []
    if not objective or not all(objective.get(k) for k in ("metric", "direction", "surface", "unit", "approval")) or objective.get("direction") not in ("minimize", "maximize"):
        reasons.append("OBJECTIVE_CONFIRMATION_REQUIRED")
    if (not feasible_source or not feasible_source.get("approval") or not feasible_source.get("provenance")
            or feasible_source.get("unit") != "deg" or feasible_source.get("origin") in ("reference_files", "llm")):
        reasons.append("FEASIBLE_RANGE_CONFIRMATION_REQUIRED")
    else:
        lo, hi = feasible_source.get("lower"), feasible_source.get("upper")
        if any(isinstance(x, bool) or not isinstance(x, (float, int)) or not math.isfinite(x) for x in (lo, hi)) or not 0 < lo <= hi < 90:
            reasons.append("INVALID_FEASIBLE_RANGE")
    if binding is None or not binding.gate["passed"] or not binding.validate_files(binding.identity.case_sha256):
        reasons.append("HOLE_CONSISTENCY_GATE_BLOCKED")
    if not profile_verified:
        reasons.append("MODEL_PROFILE_UNVERIFIED")
    if not features_available:
        reasons.append("PHYSICS_FEATURES_UNAVAILABLE")
    if not evidence_frozen:
        reasons.append("EVIDENCE_NOT_FROZEN")
    return {"allowed": not reasons, "status": reasons[0] if reasons else "READY", "blocking_reasons": reasons}


def validate_prior_evidence(items, *, frozen_hashes=None):
    """Positive allowlist; result-derived categories never enter zero-simulation V1."""
    allowed = {"official_model_definition", "external_publication", "case_readback", "derived_geometry"}
    for item in items:
        if item.get("source_type") not in allowed or item.get("current_task_response") is not False:
            raise ValueError("Evidence firewall rejected response/reference/future evidence")
        if not item.get("source_reference") or not item.get("claim") or not item.get("sha256"):
            raise ValueError("KnowledgePrior requires provenance and a bound claim")
        actual_digest = digest({k: v for k, v in item.items() if k != "sha256"})
        if item["sha256"] != actual_digest:
            raise ValueError("Evidence firewall rejected changed content digest")
        if frozen_hashes is not None and actual_digest not in frozen_hashes:
            raise ValueError("Evidence firewall rejected unfrozen/future evidence")
        if item.get("permitted_use") != "EXPLANATION_ONLY":
            raise ValueError("Unreviewed effusion knowledge is explanation-only")
    return digest(items)
