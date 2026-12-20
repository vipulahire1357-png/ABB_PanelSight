"""Read-only inventory of registered evidence and unregistered files."""
import hashlib
import os
from pathlib import Path

from django.conf import settings

from ..models import ComparisonResult, GoldenReference, Inspection
from .comparison import validate_reference_integrity, load_inspection_evidence
from .history import HistoryError, file_spec, open_verified, registered_path
from .review import load_report


def audit_evidence():
    issues = []
    registered = set()
    counts = {"references": 0, "inspections": 0, "comparisons": 0, "files": 0, "orphans": 0}

    def issue(code, kind, identifier, role=None):
        issues.append({"code": code, "kind": kind, "id": str(identifier), **({"role": role} if role else {})})

    def check_file(ref, record, kind, role):
        try:
            spec = file_spec(ref, record, kind, role)
            path = registered_path(spec)
            registered.add(path)
            stream, _ = open_verified(spec)
            stream.close()
            counts["files"] += 1
        except HistoryError as exc:
            issue(exc.state, kind, record.id, role)
        except (OSError, ValueError, TypeError, AttributeError):
            issue("invalid", kind, record.id, role)

    for ref in GoldenReference.objects.select_related("project").iterator():
        counts["references"] += 1
        for role in ("source", "canonical", "annotated", "metadata"):
            check_file(ref, ref, "reference", role)
        try:
            evidence = validate_reference_integrity(ref)
            for key in ("perception", "original_perception"):
                info = (evidence.metadata.get(key) or {}).get("image") or {}
                if info.get("sha256") != hashlib.sha256(evidence.image_bytes).hexdigest():
                    issue("perception_image_binding", "reference", ref.id, key)
        except (ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
            issue(getattr(exc, "code", "invalid_reference"), "reference", ref.id)
        except Exception as exc:
            from comparison_engine.exceptions import EvidenceError
            if not isinstance(exc, EvidenceError):
                raise
            issue(exc.code, "reference", ref.id)
        for inspection in Inspection.objects.filter(golden_reference=ref).select_related(
                "golden_reference__project", "source_draft", "current_comparison").iterator():
            counts["inspections"] += 1
            draft = inspection.source_draft
            if (draft.project_id != ref.project_id or draft.golden_reference_id != ref.id or
                    draft.panel_id != inspection.panel_id or draft.state != "submitted"):
                issue("draft_binding", "inspection", inspection.id)
            for role in ("source", "canonical", "annotated", "metadata"):
                check_file(ref, inspection, "inspection", role)
            try:
                evidence = validate_reference_integrity(ref)
                loaded = load_inspection_evidence(inspection, evidence)
                for key in ("perception", "original_perception"):
                    info = (inspection.metadata.get(key) or {}).get("image") or {}
                    if info.get("sha256") != hashlib.sha256(loaded.image_bytes).hexdigest():
                        issue("perception_image_binding", "inspection", inspection.id, key)
            except Exception as exc:
                from comparison_engine.exceptions import EvidenceError
                if not isinstance(exc, (EvidenceError, ValueError, OSError, TypeError, KeyError, AttributeError)):
                    raise
                issue(getattr(exc, "code", "invalid_inspection"), "inspection", inspection.id)
            if inspection.current_comparison_id:
                _, problem = load_report(inspection, inspection.current_comparison, current=True)
                if problem:
                    issue("invalid_current_pointer", "inspection", inspection.id)
            elif inspection.comparison_status != "PENDING_COMPARISON":
                issue("missing_current_pointer", "inspection", inspection.id)

    for record in ComparisonResult.objects.select_related(
            "golden_reference__project", "inspection__golden_reference__project", "inspection__source_draft").iterator():
        counts["comparisons"] += 1
        ref = record.golden_reference
        if record.inspection.golden_reference_id != ref.id:
            issue("comparison_reference_binding", "comparison", record.id)
            continue
        _, problem = load_report(record.inspection, record)
        if problem or (not record.result_path and record.status != "ERROR"):
            issue("invalid_report", "comparison", record.id)
        if record.result_path:
            check_file(ref, record, "comparison", "json")
        if record.annotation_path:
            check_file(ref, record, "comparison", "annotation")

    root = Path(settings.REFERENCE_ROOT).resolve()
    if root.is_dir():
        for directory, subdirs, files in os.walk(root, followlinks=False):
            parent = Path(directory)
            for name in list(subdirs):
                path = parent / name
                if path.resolve() != path or path.is_symlink():
                    subdirs.remove(name)
                    issue("unsafe_directory", "filesystem", hashlib.sha256(str(path.relative_to(root)).encode()).hexdigest()[:16])
            for name in files:
                path = parent / name
                if path not in registered:
                    counts["orphans"] += 1
                    token = hashlib.sha256(str(path.relative_to(root)).encode()).hexdigest()[:16]
                    issue("unregistered_file", "filesystem", token)
    return {"schema_version": "panelsight.audit.v1", "counts": counts, "issues": issues, "ok": not issues}
