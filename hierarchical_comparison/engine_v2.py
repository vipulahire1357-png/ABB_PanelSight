"""Phase 5 comparison path (panelsight.hierarchical_comparison.v2). Offline; no AI requests."""
from __future__ import annotations

import hashlib
import json
import time

from .alignment import estimate_alignment
from .correspondence import Pairing, match_devices
from .evidence import validate_evidence
from .exceptions import EvidenceError
from .schemas import Finding, IdentityInfo, ProcessingMetrics, Verdict, compute_summary, expected_status
from .schemas_v2 import (ALGORITHM_VERSION_V2, HierarchicalComparisonResultV2, SignatureRef, WiringEvidence,
                         wiring_summary)
from .schemas_v4 import ALGORITHM_VERSION_V4, HierarchicalComparisonResultV4
from .wiring import WiringComparator
from .wiring_evidence import check_signature_binding, parse_absence, parse_signature

V2_CONFIG_VERSION = "panelsight.hierarchical_comparison.config.1+panelsight.wiring_comparison.config.1"


def config_sha(engine) -> str:
    return hashlib.sha256(json.dumps({"hierarchical": engine.config.sha256(), "wiring": engine.wiring_config.sha256()},
                                     sort_keys=True).encode()).hexdigest()


def error_v2(engine, code, message, created, comparison_id, t0):
    finding = Finding(finding_id=f"F-{code}", code=code, category="error", evidence="integrity",
                      reason_code=code.lower(), message=message)
    fp = hashlib.sha256(json.dumps({"algorithm": ALGORITHM_VERSION_V4, "config": config_sha(engine), "error": code,
                                    "message": message}, sort_keys=True).encode()).hexdigest()
    draft = HierarchicalComparisonResultV4.model_construct(findings=[finding], devices=[], correspondences=[],
                                                           unmatched_observations=[])
    return HierarchicalComparisonResultV4(
        comparison_id=comparison_id or f"HC-{fp[:20]}", fingerprint=fp, created_at=created,
        config_version=V2_CONFIG_VERSION, config_sha256=config_sha(engine), status=Verdict.ERROR,
        status_reason=f"ERROR: {code}: {message}", findings=[finding], summary=compute_summary(draft),
        metrics=ProcessingMetrics(total_ms=round((time.perf_counter() - t0) * 1000, 3)))


def _reason(status, findings, wsum):
    if status == Verdict.ERROR:
        e = next(f for f in findings if f.category == "error")
        return f"ERROR: {e.code}: {e.message}"
    defects = sorted({f.code for f in findings if f.category == "defect"})
    incomplete = any(f.category == "incomplete" for f in findings)
    if status == Verdict.FAIL:
        text = f"FAIL: {sum(f.category == 'defect' for f in findings)} confirmed defect(s): {', '.join(defects)}"
        return text + (". Some evidence is incomplete." if incomplete else "")
    if status == Verdict.INCOMPLETE:
        quality = next((f for f in findings if f.reason_code == "image_recapture_required"), None)
        if quality:
            return quality.message
        return "INCOMPLETE: required evidence could not be matched. Recapture or reprocess the affected crop."
    return (f"MATCH: all devices matched; {wsum.rows_match} of {wsum.rows} rows and {wsum.ferrules_matched} ferrules "
            "match the approved wiring signature within validated tolerances.")


def compare_v2(engine, inputs, *, comparison_id, created_at, t0):
    from .engine import _digests, _geoms
    try:
        sig = parse_signature(inputs.wiring_signature)
        ev = validate_evidence(inputs, extra_attestation_targets=frozenset(sig.position_ids()))
        check_signature_binding(sig, ev)
        absence = parse_absence(inputs.absence_verification, sig, ev)
    except EvidenceError as exc:
        return error_v2(engine, exc.code, exc.message, created_at, comparison_id, t0)
    except Exception as exc:
        return error_v2(engine, "COMPARISON_INTERNAL_ERROR", f"Evidence validation failed ({type(exc).__name__}).",
                        created_at, comparison_id, t0)
    t1 = time.perf_counter()
    try:
        cfg = engine.config
        model_by_obs = {d.reference_device_obs_id: d for d in ev.slot_model.devices}
        ref = _geoms(ev.reference.perception, {f.device_obs_id: f for f in ev.reference.spatial.frames}, model_by_obs, "reference")
        insp = _geoms(ev.inspection.perception, {f.device_obs_id: f for f in ev.inspection.spatial.frames}, None, "inspection")
        ref_box, insp_box = [g for g in ref if g.has_box], [g for g in insp if g.has_box]
        sim, alignment = estimate_alignment(ref_box, insp_box, cfg.alignment)
        pairings = match_devices(ref_box, insp_box, sim, alignment, cfg.correspondence)
        pairings += [Pairing(g, None, "unmatched_reference", False, reasons=["device_box_invalid"]) for g in ref if not g.has_box]
        pairings += [Pairing(None, g, "unmatched_inspection", False, reasons=["device_box_invalid"]) for g in insp if not g.has_box]
        t2 = time.perf_counter()
        comparator = WiringComparator(ev, cfg, sim, alignment, pairings, sig, engine.wiring_config, absence)
        devices, correspondences, unmatched, findings, wiring, diagnostics = comparator.run()
        t3 = time.perf_counter()
        digests = _digests(ev)
        csha = config_sha(engine)
        wevidence = WiringEvidence(wiring_config_sha256=engine.wiring_config.sha256(),
                                   hierarchical_config_sha256=cfg.sha256(),
                                   absence_verification_sha256=absence.evidence_sha256 if absence else None,
                                   absence_decisions_used=comparator.absence_used)
        sref = SignatureRef(signature_sha256=sig.signature_sha256, approved_by=sig.approval.approved_by,
                            approved_at=sig.approval.approved_at, tolerance_config_sha256=sig.tolerance_config_sha256,
                            calibration_sha256=sig.calibration_sha256, devices=len(sig.devices))
        fingerprint = hashlib.sha256(json.dumps({"algorithm": ALGORITHM_VERSION_V4, "config": csha,
                                                 "evidence": digests.model_dump(mode="json"),
                                                 "signature": sig.signature_sha256,
                                                 "absence": wevidence.absence_verification_sha256},
                                                sort_keys=True).encode()).hexdigest()
        draft = HierarchicalComparisonResultV4.model_construct(findings=findings, devices=devices,
                                                               correspondences=correspondences,
                                                               unmatched_observations=unmatched)
        status = expected_status(draft)
        wsum = wiring_summary(wiring, modern=True)
        return HierarchicalComparisonResultV4(
            comparison_id=comparison_id or f"HC-{fingerprint[:20]}", fingerprint=fingerprint, created_at=created_at,
            config_version=V2_CONFIG_VERSION, config_sha256=csha, status=status,
            status_reason=_reason(status, findings, wsum), identity=IdentityInfo(**ev.identity), evidence=digests,
            alignment=alignment, correspondences=correspondences, devices=devices, unmatched_observations=unmatched,
            findings=findings, summary=compute_summary(draft), signature=sref, wiring_evidence=wevidence,
            wiring=wiring, diagnostics=diagnostics, wiring_summary=wsum,
            metrics=ProcessingMetrics(total_ms=round((time.perf_counter() - t0) * 1000, 3),
                                      validation_ms=round((t1 - t0) * 1000, 3),
                                      correspondence_ms=round((t2 - t1) * 1000, 3),
                                      matching_ms=round((t3 - t2) * 1000, 3),
                                      decision_ms=round((time.perf_counter() - t3) * 1000, 3)))
    except Exception as exc:
        return error_v2(engine, "COMPARISON_INTERNAL_ERROR", f"Hierarchical comparison failed ({type(exc).__name__}).",
                        created_at, comparison_id, t0)
