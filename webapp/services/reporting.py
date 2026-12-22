"""Read and describe the persisted comparison contracts (legacy, hierarchical v1 and v2)."""
from __future__ import annotations

from hierarchical_comparison import HierarchicalComparisonResult, SCHEMA_VERSION
from hierarchical_comparison.schemas_v2 import SCHEMA_VERSION_V2, HierarchicalComparisonResultV2
from hierarchical_comparison.schemas_v3 import SCHEMA_VERSION_V3, HierarchicalComparisonResultV3
from hierarchical_comparison.schemas_v4 import SCHEMA_VERSION_V4, HierarchicalComparisonResultV4
from comparison_engine.schemas import ComparisonResult as LegacyResult
from comparison_engine.schemas_v2 import COMPARISON_SCHEMA_VERSION_V2, ComparisonResultV2
from comparison_engine.schemas_v3 import COMPARISON_SCHEMA_VERSION_V3, ComparisonResultV3
from spatial_engine.schemas import sha256_json
from inspection_engine.issue_policy import operator_finding


def parse_report(data):
    if isinstance(data, (str, bytes)):
        import json
        data = json.loads(data)
    version = data.get("schema_version")
    model = {SCHEMA_VERSION: HierarchicalComparisonResult,
             SCHEMA_VERSION_V2: HierarchicalComparisonResultV2, SCHEMA_VERSION_V3: HierarchicalComparisonResultV3,
             SCHEMA_VERSION_V4: HierarchicalComparisonResultV4, COMPARISON_SCHEMA_VERSION_V3: ComparisonResultV3,
             COMPARISON_SCHEMA_VERSION_V2: ComparisonResultV2}.get(version, LegacyResult)
    return model.model_validate(data)


def report_columns(report):
    if isinstance(report, HierarchicalComparisonResult):
        e = report.evidence
        reference = {"perception": e.reference_perception_sha256, "spatial": e.reference_spatial_sha256,
                     "slots": e.slot_model_sha256, "verification": e.reference_verification_sha256,
                     "config": e.spatial_config_sha256}
        inspection = {"perception": e.inspection_perception_sha256, "spatial": e.inspection_spatial_sha256,
                      "verification": e.inspection_verification_sha256, "attestations": e.attestation_sha256,
                      "config": e.spatial_config_sha256}
        if isinstance(report, HierarchicalComparisonResultV2):
            # v2 only: v1 column digests must stay byte-identical for historical records.
            reference["signature"] = report.signature.signature_sha256 if report.signature else None
            inspection["absence"] = report.wiring_evidence.absence_verification_sha256 if report.wiring_evidence else None
        return {"config": report.config_sha256,
                "reference_evidence": sha256_json(reference) if e.reference_spatial_sha256 else "",
                "inspection_evidence": sha256_json(inspection) if e.inspection_spatial_sha256 else "",
                "duration": report.metrics.total_ms}
    return {"config": report.config_digest, "reference_evidence": report.evidence.reference_evidence_sha256 or "",
            "inspection_evidence": report.evidence.inspection_evidence_sha256 or "",
            "duration": report.metrics.total_comparison_ms}


def report_header(report):
    if isinstance(report, HierarchicalComparisonResult):
        i, e, cols = report.identity, report.evidence, report_columns(report)
        return {"comparison_id": report.comparison_id, "inspection_id": i.inspection_id,
                "reference_id": i.golden_reference_id, "project_id": i.project_id,
                "panel_id": i.panel_id, "device_class": i.device_class, "attempt": i.attempt_number,
                "status": report.status.value, "schema": report.schema_version, "fingerprint": report.fingerprint,
                "revision": report.revision, "algorithm": report.algorithm_version, "config": cols["config"],
                "config_version": report.config_version, "reference_version": i.golden_reference_version,
                "reference_metadata": e.reference_metadata_sha256, "reference_image": e.reference_image_sha256,
                "reference_evidence": cols["reference_evidence"], "inspection_evidence": cols["inspection_evidence"],
                "verified": bool(e.reference_metadata_digest_verified and e.reference_image_sha256 and e.inspection_image_sha256),
                "defects": sum(f.category == "defect" for f in filter(operator_finding, report.findings)),
                "incomplete": sum(f.category in ("incomplete", "review") for f in filter(operator_finding, report.findings))}
    return {"comparison_id": report.comparison_id, "inspection_id": report.inspection_id,
            "reference_id": report.golden_reference_id, "project_id": report.project_id,
            "panel_id": report.panel_id, "device_class": report.device_class, "attempt": report.attempt_number,
            "status": report.status.value, "schema": report.schema_version, "fingerprint": report.fingerprint,
            "revision": report.revision, "algorithm": report.algorithm_version, "config": report.config_digest,
            "config_version": report.config_version, "reference_version": report.reference_version,
            "reference_metadata": report.evidence.reference_metadata_sha256,
            "reference_image": report.evidence.reference_image_sha256,
            "reference_evidence": report.evidence.reference_evidence_sha256,
            "inspection_evidence": report.evidence.inspection_evidence_sha256,
            "verified": (report.evidence.reference_metadata_digest_verified and report.evidence.reference_image_verified
                         and report.evidence.inspection_image_verified),
            "defects": sum(operator_finding(f) for f in report.defects),
            "incomplete": sum(operator_finding(f) for f in [*report.review_issues, *getattr(report, "incomplete_issues", [])])}
