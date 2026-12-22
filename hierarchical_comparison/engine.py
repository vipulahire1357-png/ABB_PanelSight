"""Public Phase 4 interface. Offline and deterministic; makes no ABBY or Gemini requests."""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from typing import Any

from inspection_engine.v2_labels import label_assessment

from .alignment import DeviceGeom, estimate_alignment
from .comparison import Comparator
from .config import HierarchicalComparisonConfig, load_config
from .correspondence import Pairing, match_devices
from .evidence import ComparisonInputs, ValidatedEvidence, validate_evidence
from .exceptions import EvidenceError
from .schemas import (
    ALGORITHM_VERSION, EvidenceDigests, Finding, HierarchicalComparisonResult, IdentityInfo, ProcessingMetrics, Verdict, compute_summary,
    expected_status,
)
from .schemas_v4 import ALGORITHM_VERSION_V4, HierarchicalComparisonResultV4


def _geoms(perception, frames: dict, model_by_obs: dict | None, role: str) -> list[DeviceGeom]:
    out = []
    partial = {d.obs_id for d in perception.partial_devices}
    for d in [*perception.devices, *perception.partial_devices]:
        frame = frames.get(d.obs_id)
        label = d.device_id
        reliable_label = label_assessment(d, partial=d.obs_id in partial) is None
        box = tuple(float(v) for v in d.device.box_px) if d.device.box_px else (0.0, 0.0, 1.0, 1.0)
        out.append(DeviceGeom(
            obs_id=d.obs_id, device_type=d.device_type, box=box,
            key=model_by_obs[d.obs_id].reference_device_key if model_by_obs and d.obs_id in model_by_obs else None,
            label_text=label.text, label_reliable=reliable_label,
            location="partial_devices" if d.obs_id in partial else "devices",
            eligible=bool(frame and frame.eligibility == "eligible"), reliable=bool(frame and frame.reliability == "reliable"),
            angle_deg=frame.transform.angle_deg if frame and frame.transform else 0.0, has_box=d.device.box_px is not None))
    return out


def _digests(ev: ValidatedEvidence) -> EvidenceDigests:
    r, i = ev.reference, ev.inspection
    return EvidenceDigests(
        reference_metadata_sha256=ev.reference_digest, reference_metadata_digest_verified=ev.reference_digest_verified,
        inspection_metadata_sha256=ev.inspection_digest, reference_image_sha256=r.canonical_sha256,
        inspection_image_sha256=i.canonical_sha256, reference_perception_sha256=r.spatial.source.perception_sha256,
        inspection_perception_sha256=i.spatial.source.perception_sha256, reference_spatial_sha256=r.spatial.spatial_sha256,
        inspection_spatial_sha256=i.spatial.spatial_sha256, reference_spatial_bound_to=r.spatial_bound_to,
        inspection_spatial_bound_to=i.spatial_bound_to, slot_model_sha256=ev.slot_model.model_sha256,
        slot_model_quality=ev.slot_model.quality.status, spatial_config_sha256=ev.spatial_config.sha256(),
        reference_verification_sha256=r.verification.evidence_sha256 if r.verification else None,
        inspection_verification_sha256=i.verification.evidence_sha256 if i.verification else None,
        attestation_sha256=sorted(a.attestation_sha256 for a in ev.attestations.values()),
        reference_corrections=len(r.metadata.get("corrections", [])),
        inspection_corrections=len(i.metadata.get("corrections", [])))


def _reason(status: Verdict, findings: list[Finding]) -> str:
    if status == Verdict.ERROR:
        e = next(f for f in findings if f.category == "error")
        return f"ERROR: {e.code}: {e.message}"
    defects = sorted({f.code for f in findings if f.category == "defect"})
    incomplete = [f for f in findings if f.category == "incomplete"]
    if status == Verdict.FAIL:
        text = f"FAIL: {sum(f.category == 'defect' for f in findings)} confirmed defect(s): {', '.join(defects)}"
        return text + (". Some evidence is incomplete." if incomplete else "")
    if status == Verdict.INCOMPLETE:
        return "INCOMPLETE: required evidence could not be matched. Recapture or reprocess the affected crop."
    return "MATCH: every required device, label and terminal matched."


class HierarchicalComparisonEngine:
    """Deterministic hierarchical comparison of one inspection crop against one Golden Reference version.

    Without a wiring signature the Phase 4 (v1) behaviour is unchanged. With an approved
    signature the Phase 5 wiring comparator produces panelsight.hierarchical_comparison.v2.
    """

    def __init__(self, config: HierarchicalComparisonConfig | dict | str | None = None,
                 wiring_config=None) -> None:
        from .wiring_config import load_wiring_config
        self.config = load_config(config)
        self.wiring_config = load_wiring_config(wiring_config)

    def error_result(self, code: str, message: str) -> HierarchicalComparisonResult:
        from .schemas import ERROR_CODES
        if code not in ERROR_CODES:
            raise ValueError("Unsupported comparison error code")
        return self._error(code, message, datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                           None, time.perf_counter())

    def compare(self, inputs: ComparisonInputs, *, comparison_id: str | None = None,
                created_at: str | None = None) -> HierarchicalComparisonResult:
        t0 = time.perf_counter()
        created = created_at or datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        cfg = self.config
        if inputs.wiring_signature is not None:
            from .engine_v2 import compare_v2
            return compare_v2(self, inputs, comparison_id=comparison_id, created_at=created, t0=t0)
        try:
            ev = validate_evidence(inputs)
        except EvidenceError as exc:
            return self._error(exc.code, exc.message, created, comparison_id, t0)
        except Exception as exc:  # never leak internals or produce PASS on failure
            return self._error("COMPARISON_INTERNAL_ERROR", f"Evidence validation failed ({type(exc).__name__}).",
                               created, comparison_id, t0)
        t1 = time.perf_counter()
        try:
            model_by_obs = {d.reference_device_obs_id: d for d in ev.slot_model.devices}
            ref = _geoms(ev.reference.perception, {f.device_obs_id: f for f in ev.reference.spatial.frames}, model_by_obs, "reference")
            insp = _geoms(ev.inspection.perception, {f.device_obs_id: f for f in ev.inspection.spatial.frames}, None, "inspection")
            ref_box, insp_box = [g for g in ref if g.has_box], [g for g in insp if g.has_box]
            sim, alignment = estimate_alignment(ref_box, insp_box, cfg.alignment)
            pairings = match_devices(ref_box, insp_box, sim, alignment, cfg.correspondence)
            pairings += [Pairing(g, None, "unmatched_reference", False, reasons=["device_box_invalid"]) for g in ref if not g.has_box]
            pairings += [Pairing(None, g, "unmatched_inspection", False, reasons=["device_box_invalid"]) for g in insp if not g.has_box]
            t2 = time.perf_counter()
            devices, correspondences, unmatched, findings = Comparator(ev, cfg, sim, alignment, pairings).run()
            t3 = time.perf_counter()
            digests = _digests(ev)
            fingerprint = hashlib.sha256(json.dumps(
                {"algorithm": ALGORITHM_VERSION_V4, "config": cfg.sha256(), "evidence": digests.model_dump(mode="json")}, sort_keys=True).encode()).hexdigest()
            draft = HierarchicalComparisonResultV4.model_construct(
                findings=findings, devices=devices, correspondences=correspondences, unmatched_observations=unmatched)
            status = expected_status(draft)
            result = HierarchicalComparisonResultV4(
                comparison_id=comparison_id or f"HC-{fingerprint[:20]}", fingerprint=fingerprint, created_at=created,
                config_version=cfg.config_version, config_sha256=cfg.sha256(), status=status,
                status_reason=_reason(status, findings), identity=IdentityInfo(**ev.identity), evidence=digests,
                alignment=alignment, correspondences=correspondences, devices=devices, unmatched_observations=unmatched,
                findings=findings, summary=compute_summary(draft),
                metrics=ProcessingMetrics(total_ms=round((time.perf_counter() - t0) * 1000, 3),
                                          validation_ms=round((t1 - t0) * 1000, 3),
                                          correspondence_ms=round((t2 - t1) * 1000, 3),
                                          matching_ms=round((t3 - t2) * 1000, 3),
                                          decision_ms=round((time.perf_counter() - t3) * 1000, 3)))
            return result
        except Exception as exc:
            return self._error("COMPARISON_INTERNAL_ERROR", f"Hierarchical comparison failed ({type(exc).__name__}).",
                               created, comparison_id, t0)

    def _error(self, code: str, message: str, created: str, comparison_id: str | None, t0: float):
        finding = Finding(finding_id=f"F-{code}", code=code, category="error", evidence="integrity",
                          reason_code=code.lower(), message=message)
        fingerprint = hashlib.sha256(json.dumps({"algorithm": ALGORITHM_VERSION_V4, "config": self.config.sha256(), "error": code, "message": message},
                                                sort_keys=True).encode()).hexdigest()
        draft = HierarchicalComparisonResultV4.model_construct(findings=[finding], devices=[], correspondences=[],
                                                             unmatched_observations=[])
        return HierarchicalComparisonResultV4(
            comparison_id=comparison_id or f"HC-{fingerprint[:20]}", fingerprint=fingerprint, created_at=created,
            config_version=self.config.config_version, config_sha256=self.config.sha256(), status=Verdict.ERROR,
            status_reason=f"ERROR: {code}: {message}", findings=[finding], summary=compute_summary(draft),
            metrics=ProcessingMetrics(total_ms=round((time.perf_counter() - t0) * 1000, 3)))


def compare_hierarchical(golden_reference: Any, inspection: Any, reference_image: Any, inspection_image: Any, *,
                         reference_spatial: Any, inspection_spatial: Any, slot_model: Any,
                         reference_verification: Any = None, inspection_verification: Any = None,
                         absence_attestations=(), reference_metadata_sha256: str | None = None,
                         spatial_config: Any = None, config: Any = None, comparison_id: str | None = None,
                         created_at: str | None = None, wiring_signature: Any = None,
                         absence_verification: Any = None, wiring_config: Any = None) -> HierarchicalComparisonResult:
    """Convenience wrapper around HierarchicalComparisonEngine.compare."""
    inputs = ComparisonInputs(golden_reference, inspection, reference_image, inspection_image, reference_spatial,
                              inspection_spatial, slot_model, reference_verification, inspection_verification,
                              absence_attestations, reference_metadata_sha256, spatial_config, wiring_signature,
                              absence_verification)
    return HierarchicalComparisonEngine(config, wiring_config).compare(inputs, comparison_id=comparison_id,
                                                                        created_at=created_at)
