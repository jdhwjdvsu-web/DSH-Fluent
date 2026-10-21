"""Five read-only engineering tools over recorded facts, never a Fluent client."""
from dataclasses import fields
import hashlib
import json
import math
from pathlib import Path
import time

from jsonschema import Draft202012Validator
from pydantic import ValidationError

from dsh_fluent.capability_registry import CapabilityRegistry
from dsh_fluent.mapping_contract import mapping_dsl_contract
from dsh_fluent.mapping_runtime import evaluate_expression, validate_mapping_spec
from dsh_fluent.mapping_schema import MappingExpression, MappingSpec
from dsh_fluent.metric_catalog import MetricCandidate
from dsh_fluent.model_profile import UIParameter
from dsh_fluent.task_schema import SimulationTaskObject


def obj(properties=None, required=()):
    return {"type": "object", "properties": properties or {}, "required": list(required), "additionalProperties": False}


STRING = {"type": "string"}
OPEN_OBJECT = {"type": "object", "additionalProperties": True}
DEFINITIONS = [
    ("capabilities_search", "capabilities.search", "Search real Case-scoped capabilities by meaning or zone; no solver access.",
     obj({"query": STRING, "zone": STRING})),
    ("capabilities_describe", "capabilities.describe", "Describe a discovered capability ID, its units, parameters, prerequisites and limitations.",
     obj({"capability_id": STRING}, ("capability_id",))),
    ("model_inspect", "model.inspect", "Read persisted Case scan facts, adjustable parameters, metrics and geometry limitations; UNKNOWN if Case binding cannot be verified.", obj()),
    ("mapping_validate", "mapping.validate", "Validate a proposed MappingSpec and task against the existing DSL and Case registry, or inspect the contract with no arguments. No writes or geometry changes.",
     obj({"mapping": OPEN_OBJECT, "task": OPEN_OBJECT})),
    ("math_evaluate", "math.evaluate", "Evaluate a bounded Mapping DSL scalar expression with explicit units. Supports add/subtract/multiply/divide/negate/sin_deg/cos_deg; no code execution. Values have value and unit fields.",
     obj({"expression": OPEN_OBJECT, "values": OPEN_OBJECT}, ("expression",))),
]


class ToolError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class Tools:
    def __init__(self, snapshot_path, kind="recorded_native_scan"):
        if kind not in {"recorded_native_scan", "offline_fixture"}:
            raise ValueError("INVALID_SNAPSHOT_KIND")
        self.path = Path(snapshot_path).resolve()
        self.kind = kind
        raw = self.path.read_bytes()
        self.digest = hashlib.sha256(raw).hexdigest()
        document = json.loads(raw)
        self.profile = document.get("profile", document)
        parameter_fields = {f.name for f in fields(UIParameter)}
        metric_fields = {f.name for f in fields(MetricCandidate)}
        parameters = {p["key"]: UIParameter(**{k: v for k, v in p.items() if k in parameter_fields})
                      for p in self.profile.get("parameter_candidates", [])}
        metrics = {p["key"]: MetricCandidate(**{k: v for k, v in p.items() if k in metric_fields})
                   for p in self.profile.get("metric_candidates", [])}
        self.registry = CapabilityRegistry(self.profile, parameters, metrics)
        self.definitions = {native: (canonical, schema) for native, canonical, _, schema in DEFINITIONS}

    def binding(self):
        if self.kind == "offline_fixture":
            return "OFFLINE_FIXTURE"
        case = self.profile.get("case_file")
        if not case or not self.profile.get("case_sha256"):
            return "UNKNOWN"
        path = Path(case)
        try:
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
        except OSError:
            return "UNKNOWN"
        return "RECORDED_NATIVE_SCAN" if digest == self.profile["case_sha256"] else "UNKNOWN"

    def schemas(self):
        return [{"name": name, "canonical_name": canonical, "description": description, "parameters": schema}
                for name, canonical, description, schema in DEFINITIONS]

    def call(self, name, arguments, *, task_id, session_id, call_id, stopped=False):
        started = time.monotonic()
        source = {"kind": self.kind, "snapshot_sha256": self.digest,
                  "case_sha256": self.profile.get("case_sha256"), "binding": self.binding(),
                  "live_solver_contacted": False, "physical_validity": "NOT_VERIFIED"}
        result = {"ok": False, "tool": name, "task_id": task_id, "session_id": session_id,
                  "call_id": call_id, "source": source, "read_only": True}
        try:
            if stopped:
                raise ToolError("FUTURE_OPERATIONS_BLOCKED")
            if name not in self.definitions:
                raise ToolError("READ_ONLY_TOOL_NOT_ALLOWED")
            Draft202012Validator(self.definitions[name][1]).validate(arguments)
            if len(json.dumps(arguments)) > 48000:
                raise ToolError("INPUT_TOO_LARGE")
            if source["binding"] == "UNKNOWN" and name.startswith("capabilities_"):
                raise ToolError("CASE_BINDING_UNKNOWN")
            data = self.execute(name, arguments, source["binding"])
            result.update(ok=True, data=data, error=None)
        except ToolError as exc:
            result["error"] = {"code": exc.code, "recoverable": True}
        except (ValidationError, ValueError, TypeError, KeyError, ZeroDivisionError, OverflowError) as exc:
            result["error"] = {"code": "INVALID_TOOL_INPUT", "type": type(exc).__name__, "recoverable": True}
        except Exception as exc:
            # jsonschema.ValidationError is deliberately normalized without echoing arbitrary input.
            result["error"] = {"code": "INVALID_TOOL_INPUT" if type(exc).__name__ == "ValidationError" else "TOOL_FAILED",
                               "type": type(exc).__name__, "recoverable": True}
        result["elapsed_ms"] = round((time.monotonic() - started) * 1000, 3)
        return result

    def execute(self, name, args, binding):
        if name == "capabilities_search":
            query = args.get("query", "").strip().lower()
            zone = args.get("zone", "").strip().lower()
            candidates = self.registry.available()
            matches = []
            for item in candidates:
                parameters = [self.registry.parameters[k].public_dict() for k in item["available_parameter_ids"]]
                text = json.dumps([item, parameters], ensure_ascii=False).lower()
                if (not query or any(term in text for term in query.split())) and (not zone or zone in text):
                    matches.append(item)
            return {"registry_version": self.registry.version, "capabilities": matches,
                    "count": len(matches), "geometry_change_verified": False}
        if name == "capabilities_describe":
            item = self.registry.get(args["capability_id"])
            if item is None:
                raise ToolError("CAPABILITY_NOT_FOUND")
            return {"capability": item.public_dict(),
                    "parameters": [self.registry.parameters[k].public_dict() for k in item.available_parameter_ids],
                    "verification": "CATALOG_CONTRACT_ONLY", "geometry_change_verified": False}
        if name == "model_inspect":
            if binding == "UNKNOWN":
                return {"status": "UNKNOWN", "parameters": [], "reason": "Case missing, changed or not bound"}
            signature = self.profile.get("signature", {})
            return {"status": binding, "fluent_version": self.profile.get("fluent_version"),
                    "dimension": self.profile.get("dimension"),
                    "boundaries": [{"name": b["name"], "type": b["type"]} for b in signature.get("boundaries", [])],
                    "parameters": [p.public_dict() for p in self.registry.parameters.values()],
                    "metrics": [m.public_dict() for m in self.registry.metrics.values()],
                    "geometry": {"actual_geometry_modification_available": False,
                                 "note": "Boundary direction changes do not rotate physical geometry. CAD/remeshing must be separately qualified."}}
        if name == "mapping_validate":
            if not args:
                return {"mode": "contract", "contract": mapping_dsl_contract(), "validated_mapping": False}
            if binding == "UNKNOWN":
                raise ToolError("CASE_BINDING_UNKNOWN")
            if set(args) != {"mapping", "task"}:
                raise ToolError("MAPPING_AND_TASK_REQUIRED")
            spec = MappingSpec.model_validate(args["mapping"])
            task = SimulationTaskObject.model_validate(args["task"])
            errors = validate_mapping_spec(spec, task, self.registry)
            return {"valid": not errors, "errors": errors, "validation": "CONTRACT_ONLY",
                    "native_readback": "NOT_VERIFIED", "physical_validity": "NOT_VERIFIED"}
        if name == "math_evaluate":
            expression = MappingExpression.model_validate(args["expression"])
            values = args.get("values", {})
            dimensions, numeric = {}, {}
            for key, quantity in values.items():
                if set(quantity) != {"value", "unit"} or type(quantity["value"]) not in {int, float} or not math.isfinite(quantity["value"]):
                    raise ToolError("INVALID_QUANTITY")
                numeric[key] = quantity["value"]
                dimensions[key] = quantity["unit"]
            count = [0]

            def units(node, depth=0):
                count[0] += 1
                if depth > 12 or count[0] > 128:
                    raise ToolError("EXPRESSION_LIMIT")
                if node.ref is not None:
                    return dimensions[node.ref]
                if node.value is not None:
                    return "1"
                op = node.op.value
                child = [units(item, depth + 1) for item in node.args]
                if op in {"add", "subtract"} and len(child) == 2:
                    if child[0] != child[1]:
                        raise ToolError("UNIT_MISMATCH")
                    return child[0]
                if op == "negate" and len(child) == 1:
                    return child[0]
                if op in {"sin_deg", "cos_deg"} and child == ["deg"]:
                    return "1"
                if op in {"multiply", "divide"} and len(child) == 2:
                    if op == "divide" and child[0] == child[1]:
                        return "1"
                    if child[1] == "1":
                        return child[0]
                    if op == "multiply" and child[0] == "1":
                        return child[1]
                    return f"({child[0]}{'*' if op == 'multiply' else '/'}{child[1]})"
                raise ToolError("OPERATOR_OR_UNIT_NOT_SUPPORTED")

            unit = units(expression)
            value = evaluate_expression(expression, numeric)
            if type(value) not in {int, float} or not math.isfinite(value):
                raise ToolError("NONFINITE_RESULT")
            return {"value": value, "unit": unit, "verification": "DETERMINISTIC_ARITHMETIC",
                    "physical_validity": "NOT_VERIFIED"}
        raise ToolError("READ_ONLY_TOOL_NOT_ALLOWED")
