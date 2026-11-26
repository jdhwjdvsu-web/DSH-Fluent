"""Evidence and approval checks for the protected five-material comparison."""

import json

from dsh_fluent.execution_validation import digest

from .resources import safe_path, sha

SCOPE = "100w_five_material_study.v1"
PROJECT = "material-study-100w"
GRADES = {"A": "Aluminum", "B": "6063-T5", "C": "C11000", "D": "C26000", "E": "304"}
FIELDS = ("density", "specific_heat", "thermal_conductivity")
SOURCE_FIELDS = (
    "temper", "reference_temperature", "temperature_range", "confidence", "differences",
)


def from_content(content):
    return (content.get("plan_object") or {}).get("material_study")


def checks(reviews, task, content, evidence_ids):
    """Validate that Agent-selected data links to actual Task source retrieval."""
    from dsh_fluent.material_study import CASE_SHA256, DATA_SHA256, contract

    model = reviews.binding(task)["model"]
    if (model.get("case_sha256"), model.get("data_sha256")) != (CASE_SHA256, DATA_SHA256):
        raise ValueError("MATERIAL_STUDY_BASELINE_MISMATCH")
    proposal = from_content(content)
    if not isinstance(proposal, dict) or set(proposal) != {"materials", "baseline_event_id"} or content.get("mode") != "NONE":
        raise ValueError("MATERIAL_STUDY_PRIOR_CONTRACT_REQUIRED")
    rows = proposal["materials"]
    if not isinstance(rows, dict) or set(rows) != set(GRADES):
        raise ValueError("MATERIAL_STUDY_REQUIRES_EXACT_FIVE_GRADES")
    rows_found = {}
    with reviews.store.db() as db:
        for event_id in evidence_ids:
            event = db.execute(
                "SELECT payload FROM events WHERE id=? AND task_id=? AND kind='tool.result'",
                (event_id, task),
            ).fetchone()
            if event:
                rows_found[event_id] = json.loads(event[0])
    evidence = {}
    baseline = _baseline(reviews, task, rows_found, proposal["baseline_event_id"])
    publisher_catalog = _source_catalog()
    evidence_root = reviews.store.root.parent / "outputs" / task
    base = rows["A"]
    if not isinstance(base, dict) or set(base) != {"grade", *FIELDS} or base.get("grade") != GRADES["A"]:
        raise ValueError("MATERIAL_STUDY_NATIVE_ALUMINUM_REQUIRED")
    for group in "BCDE":
        row = rows[group]
        expected = {"grade", "source_event_ids", "property_basis", *FIELDS, *SOURCE_FIELDS}
        if (not isinstance(row, dict) or set(row) != expected or row["grade"] != GRADES[group]
                or any(not isinstance(row[k], str) or not row[k].strip() for k in SOURCE_FIELDS)):
            raise ValueError("MATERIAL_STUDY_GRADE_CONTEXT_REQUIRED:" + group)
        ids = row["source_event_ids"]
        if not isinstance(ids, list) or not ids or any(type(i) is not int or i not in rows_found for i in ids):
            raise ValueError("MATERIAL_STUDY_SOURCE_EVENT_REQUIRED:" + group)
        sources = {}
        documents = {}
        publishers = set()
        for i in ids:
            item = rows_found[i]
            source = item.get("source") or {}
            if (not item.get("ok") or item.get("tool") not in {"capabilities_describe", "research_read"}
                    or source.get("kind") != "MATERIAL_SOURCE" or source.get("grade") != GRADES[group]):
                raise ValueError("MATERIAL_STUDY_SOURCE_GRADE_MISMATCH:" + group)
            source_id = source.get("id")
            descriptor = publisher_catalog.get(source_id)
            record = item.get("data") or {}
            if (not descriptor or descriptor["grade"] != GRADES[group]
                    or record.get("source_url") != descriptor["source_url"]
                    or record.get("status") != "RETRIEVED"):
                raise ValueError("MATERIAL_STUDY_SOURCE_RECEIPT_REQUIRED:" + group)
            receipt = safe_path(evidence_root,record["evidence"],exists=True)
            raw = safe_path(evidence_root,record["raw_evidence"],exists=True)
            document = json.loads(receipt.read_text(encoding="utf-8"))
            if (sha(receipt) != record["evidence_sha256"] or sha(raw) != source["sha256"]
                    or document.get("sha256") != source["sha256"] or document.get("raw_evidence") != str(raw)
                    or document.get("source_id") != source_id or document.get("status") != "RETRIEVED"):
                raise ValueError("MATERIAL_STUDY_SOURCE_BYTES_CHANGED:" + group)
            documents[i] = document
            publishers.add(descriptor["publisher"].split(" C1")[0].split(" C2")[0].split(" architectural")[0])
            sources[source_id] = {"source_id": source_id, "sha256": source["sha256"], "tool_event": i,
                                  "receipt_sha256": record["evidence_sha256"]}
        if len(publishers) < 2 or len({value["sha256"] for value in sources.values()}) < 2:
            raise ValueError("MATERIAL_STUDY_REQUIRES_SOURCE_COMPARISON:" + group)
        basis = row["property_basis"]
        if not isinstance(basis, dict) or set(basis) != set(FIELDS):
            raise ValueError("MATERIAL_STUDY_PROPERTY_BASIS_REQUIRED:" + group)
        for field, attribution in basis.items():
            if (not isinstance(attribution, dict) or set(attribution) != {"source_event_id", "interpretation"}
                    or type(attribution["source_event_id"]) is not int
                    or attribution["source_event_id"] not in documents
                    or not isinstance(attribution["interpretation"], str)
                    or not attribution["interpretation"].strip()):
                raise ValueError("MATERIAL_STUDY_PROPERTY_SOURCE_REQUIRED:" + group + ":" + field)
            doc = documents[attribution["source_event_id"]]
            # Excerpts are retained even when a PDF table uses columns the row locator cannot parse.
            if not doc.get("excerpts"):
                raise ValueError("MATERIAL_STUDY_PROPERTY_SOURCE_EXCERPT_REQUIRED:" + group + ":" + field)
        evidence[group] = {"documents": list(sources.values()), "property_basis": basis}
    values = {name: {k: row[k] for k in FIELDS} for name, row in rows.items()}
    return {"material_contract": contract(values), "baseline": baseline, "sources": evidence}


def _baseline(reviews, task, rows_found, event_id):
    from dsh_fluent.material_study import CASE_SHA256, DATA_SHA256, fixed_materials

    event = rows_found.get(event_id) if type(event_id) is int else None
    data = (event or {}).get("data") or {}
    source = (event or {}).get("source") or {}
    if (not event or not event.get("ok") or event.get("tool") != "fluent_adapter_test"
            or source.get("kind") != "MATERIAL_BASELINE"
            or data.get("status") != "NATIVE_CASE_AND_DATABASE_ALUMINUM_VERIFIED"):
        raise ValueError("MATERIAL_STUDY_NATIVE_BASELINE_EVENT_REQUIRED")
    workspace = reviews.store.root.parent
    session = reviews.store.task(task)["session_id"]
    evidence_dir = workspace / "material-studies" / task / session
    receipt = safe_path(evidence_dir, data["evidence_path"], exists=True)
    raw = safe_path(evidence_dir, data["raw_evidence"], exists=True)
    observed = json.loads(receipt.read_text(encoding="utf-8"))
    if (sha(receipt) != source["sha256"] or source["sha256"] != data["evidence_sha256"]
            or sha(raw) != observed.get("raw_sha256") or observed.get("raw_evidence") != str(raw)
            or (observed.get("task"), observed.get("session")) != (task, session)
            or (observed.get("case_sha256"), observed.get("data_sha256")) != (CASE_SHA256, DATA_SHA256)
            or any(observed.get(k) != 0 for k in ("material_write_calls", "solver_iterations_requested"))
            or any(observed.get(k) != fixed_materials()["A"]
                   for k in ("aluminum_readback", "native_database_aluminum"))):
        raise ValueError("MATERIAL_STUDY_NATIVE_BASELINE_BYTES_CHANGED")
    return {"tool_event": event_id, "receipt_sha256": sha(receipt), "raw_sha256": sha(raw)}



def _source_catalog():
    from ..ui_v05.material_sources import catalog
    return {entry["source_id"]: entry for entry in catalog()}


def current_scope(reviews, task):
    prior = reviews.current(task)["stages"]["prior"]["draft"]
    if not prior:
        raise ValueError("MATERIAL_STUDY_PRIOR_NOT_PUBLISHED")
    payload = prior["payload"]
    facts = checks(reviews, task, payload["content"], payload["evidence_event_ids"])
    return digest(facts), facts


def approval_scope(controller, task, stage, draft):
    reviews = controller.app.state.reviews
    scope, _ = current_scope(reviews, task)
    payload = draft["payload"]
    if stage == "prior":
        if draft["sha"] != reviews.current(task)["stages"]["prior"]["draft"]["sha"]:
            raise ValueError("MATERIAL_STUDY_STALE_PRIOR")
        return scope
    plan = from_content(payload["content"])
    if not isinstance(plan, dict) or plan.get("scope_sha256") != scope:
        raise ValueError("MATERIAL_STUDY_REVIEW_SCOPE_CHANGED")
    if stage == "execution":
        compiled = payload["content"].get("compiled_contract") or {}
        if (compiled.get("material_study") or {}).get("scope_sha256") != scope:
            raise ValueError("MATERIAL_STUDY_COMPILED_SCOPE_CHANGED")
    return scope
