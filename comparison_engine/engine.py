"""Deterministic comparison engine: Golden Reference vs. submitted inspection.

AI for perception. Mathematics and programming for verification. Humans for ambiguity.

Pipeline: evidence validation -> correction audit -> reference quality gate -> device / ID
comparison -> device-relative normalization -> adaptive alignment -> monotonic spatial
correspondence per row -> label verification -> missing / extra / wrong / swapped analysis ->
uncertainty propagation -> PASS / FAIL / REVIEW / ERROR -> structured result.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from statistics import median
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from inspection_engine.issue_policy import is_technical, perception_diagnostic

from .alignment import Alignment, level1, register
from .classification import aggregate, find_relocations, status_reason
from .config import ComparisonConfig
from .corrections import audit
from .exceptions import EvidenceError
from .geometry import Frame, box_problem, inside_fraction, iou, clip_box
from .input_validation import Evidence, canonical_json_sha256, load_evidence, load_metadata, use_registered_device_name
from .labels import labels_equal, ocr_confusable
from .localization import build_items
from .matching import Element, align_row, nearest, row_scale
from .schemas import (ALGORITHM_VERSION, CATEGORY_OF, COMPARISON_SCHEMA_VERSION, AlignmentInfo, ComparisonResult,
                      ComparisonStatus, Correspondence, EvidenceInfo, FieldComparison, IssueRecord, Metrics,
                      LocalizationItem, ObservedResult, PositionResult, Reliability, RowSummary, compute_summary)
from .schemas_v2 import ALGORITHM_VERSION_V2, COMPARISON_SCHEMA_VERSION_V2
from .schemas_v3 import ALGORITHM_VERSION_V3, COMPARISON_SCHEMA_VERSION_V3
from .decision import current_result
from .uncertainty import INFO_CODES, assess_observation, spatial_flags
from inspection_engine.quality_policy import recapture_reason

ROWS = ("upper", "lower")
FINGERPRINT_NAMESPACE = uuid.UUID("6f1b2a4e-9d3c-4e55-8a77-50c0a1f4b001")
COMPLETENESS_FLAGS = {"response_truncated", "upper_missing", "lower_missing", "upper_malformed",
                      "lower_malformed", "unassigned_missing", "unassigned_malformed", "device_malformed",
                      "row_state_invalid", "devices_invalid"}


def _unrepresented_issues(perception):
    """Find scoped warnings that cannot be assessed through their observation."""
    observations = ([perception.device] if perception.device else []) + perception.observations()
    represented = {o.obs_id: set(o.issues) | set(o.extraction_flags) for o in observations}
    return [issue for issue in perception.issues
            if issue.obs_id is not None and issue.severity in ("review", "error")
            and (issue.severity == "error" or not perception_diagnostic(issue.code))
            and (issue.severity == "error" or issue.code in INFO_CODES
                 or issue.code not in represented.get(issue.obs_id, set()))]


def _structural_flags(reliability):
    # Provider hints are checked against spatial_flags, which recomputes geometry.
    return [code for code in reliability.structural if not perception_diagnostic(code)]


def _usable_geometry(reliability):
    return bool(reliability and not reliability.box_problem and not reliability.occluded
                and not _structural_flags(reliability))


class ComparisonOptions(BaseModel):
    """Per-call options (part of the comparison fingerprint)."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    alignment: Literal["auto", "device_relative", "registration"] = "auto"
    verify_reference_digest: bool = True
    array_color_space: Literal["RGB", "RGBA", "BGR", "BGRA", "GRAY"] = "RGB"
    include_diagnostics: bool = True
    revision: int = Field(1, ge=1, le=10_000)


@dataclass
class _Pos:
    key: tuple
    row: str
    index: int
    ref_obs: Any
    expected_label: str | None
    expected_box: list[int] | None
    reliable: bool
    reliability_reason: str | None
    observed_label: str | None = None


@dataclass
class _Issue:
    code: str
    evidence: str
    message: str
    kw: dict = field(default_factory=dict)


class ComparisonEngine:
    """Stateless, deterministic comparison engine. Safe to reuse across calls and threads."""

    def __init__(self, config: ComparisonConfig | None = None) -> None:
        self.config = config or ComparisonConfig()

    # ------------------------------------------------------------------------------------
    def compare(self, golden_reference: Any, inspection: Any, reference_image: Any = None,
                inspection_image: Any = None, options: ComparisonOptions | None = None, *,
                reference_metadata_sha256: str | None = None,
                registered_device_name: str | None = None) -> ComparisonResult:
        return current_result(self._compare_legacy(golden_reference, inspection, reference_image, inspection_image, options,
            reference_metadata_sha256=reference_metadata_sha256, registered_device_name=registered_device_name))

    def _compare_legacy(self, golden_reference: Any, inspection: Any, reference_image: Any = None,
                inspection_image: Any = None, options: ComparisonOptions | None = None, *,
                reference_metadata_sha256: str | None = None,
                registered_device_name: str | None = None) -> ComparisonResult:
        """Compare one inspection against its exact Golden Reference. Never raises for bad evidence."""
        options = options or ComparisonOptions()
        t0 = time.perf_counter()
        try:
            evidence = load_evidence(golden_reference, inspection, reference_image, inspection_image,
                                     reference_metadata_sha256=reference_metadata_sha256,
                                     verify_reference_digest=options.verify_reference_digest,
                                     array_color_space=options.array_color_space)
            if registered_device_name is not None:
                use_registered_device_name(evidence, registered_device_name)
        except EvidenceError as exc:
            details = dict(exc.details)
            findings = details.pop("label_findings", [])
            result = self._error(exc.code, exc.message, golden_reference, inspection, options, t0, details)
            if exc.code == "UNSUPPORTED_SCHEMA" and findings:
                result = self._label_findings(result, findings)
            return result
        try:
            return _Run(self.config, options, evidence, t0).execute()
        except EvidenceError as exc:
            return self._error(exc.code, exc.message, golden_reference, inspection, options, t0, exc.details, evidence)
        except Exception as exc:  # defensive: an internal failure must never become PASS
            return self._error("COMPARISON_INTERNAL_ERROR", "Internal comparison failure.", golden_reference,
                               inspection, options, t0, {"exception_type": type(exc).__name__}, None)

    def error_result(self, code: str, message: str, golden_reference: Any = None, inspection: Any = None,
                     options: ComparisonOptions | None = None, details: dict | None = None) -> ComparisonResult:
        """Build a deterministic ERROR result for evidence that could not even be loaded (adapter use)."""
        if CATEGORY_OF.get(code) != "error":
            raise ValueError(f"{code} is not a processing error code")
        return current_result(self._error(code, message, golden_reference, inspection, options or ComparisonOptions(), time.perf_counter(), details))

    @staticmethod
    def _label_findings(result, findings):
        """Report independently evidenced labels while full hierarchical comparison remains unsupported."""
        defects, reviews, locations = [], [], []
        for index, finding in enumerate(findings, 2):
            issue = IssueRecord(issue_id=f"issue-{index:03d}", row="device", **finding)
            (defects if issue.category == "defect" else reviews).append(issue)
            if issue.observed_box_px:
                locations.append(LocalizationItem(issue_id=issue.issue_id, code=issue.code, image_role="inspection",
                    box_px=issue.observed_box_px, geometry_source="observed", color_role=issue.category,
                    line_style="solid", obs_id=issue.observed_obs_id))
        data = result.model_dump(mode="python")
        data.update(defects=defects, review_issues=reviews, localization=locations)
        data["summary"] = compute_summary(ComparisonResult.model_construct(**data))
        return ComparisonResult.model_validate(data)

    # ------------------------------------------------------------------------------------
    def _error(self, code, message, golden_reference, inspection, options, t0, details=None, evidence=None):
        ref, insp, ref_sha, insp_sha = {}, {}, None, None
        for value, target in ((golden_reference, "ref"), (inspection, "insp")):
            try:
                loaded = load_metadata(value, role=target, error_code="X")
                if target == "ref":
                    ref, ref_sha = loaded.data, loaded.raw_sha256
                else:
                    insp, insp_sha = loaded.data, loaded.raw_sha256 or canonical_json_sha256(loaded.data)
            except Exception:
                pass
        safe_details = {k: v for k, v in (details or {}).items() if isinstance(v, (str, int, float, bool, list)) }
        issue = IssueRecord(issue_id="issue-001", code=code, category="error", evidence="integrity",
                            message=message, diagnostics=safe_details)
        info = EvidenceInfo(reference_metadata_sha256=ref_sha, inspection_metadata_sha256=insp_sha,
                            reference_image_sha256=_g(ref, "image_hashes", "canonical_sha256"),
                            inspection_image_sha256=_g(insp, "image_hashes", "canonical_sha256"))
        fp = fingerprint(_g(insp, "inspection_id"), info, self.config, options, error=(code, message))
        data = dict(
            comparison_id=str(uuid.uuid5(FINGERPRINT_NAMESPACE, fp)), fingerprint=fp, revision=options.revision,
            created_at=_now(), config_version=self.config.config_version, config_digest=self.config.digest(),
            options=options.model_dump(mode="json"), **_identity(ref, insp),
            status=ComparisonStatus.ERROR, status_reason=status_reason(ComparisonStatus.ERROR, 0, 0, 1),
            errors=[issue], evidence=info,
        )
        result = ComparisonResult.model_construct(**data)
        data["summary"] = compute_summary(result)
        data["metrics"] = Metrics(total_comparison_ms=round((time.perf_counter() - t0) * 1000, 3))
        return ComparisonResult.model_validate(data)


def _g(d, *keys):
    cur = d
    for k in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    return cur


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _identity(ref: dict, insp: dict) -> dict:
    version = _g(ref, "version")
    attempt = _g(insp, "attempt")
    return dict(
        inspection_id=_str(_g(insp, "inspection_id")), golden_reference_id=_str(_g(ref, "golden_reference_id") or _g(insp, "golden_reference", "id")),
        reference_version=version if isinstance(version, int) and not isinstance(version, bool) else None,
        project_id=_str(_g(ref, "project", "id") or _g(insp, "project", "id")),
        project_name=_str(_g(ref, "project", "name") or _g(insp, "project", "name")),
        panel_id=_str(_g(insp, "panel_id")), device_class=_str(_g(ref, "device_class", "name") or _g(insp, "device_class", "name")),
        attempt_number=attempt if isinstance(attempt, int) and not isinstance(attempt, bool) else None,
    )


def _str(v):
    return v[:500] if isinstance(v, str) else None


def fingerprint(inspection_id, info: EvidenceInfo, config: ComparisonConfig, options: ComparisonOptions, *, error=None) -> str:
    payload = {
        "schema": COMPARISON_SCHEMA_VERSION_V3, "algorithm": ALGORITHM_VERSION_V3, "config_digest": config.digest(),
        "options": options.model_dump(mode="json"), "inspection_id": inspection_id,
        "reference_metadata_sha256": info.reference_metadata_sha256, "reference_image_sha256": info.reference_image_sha256,
        "inspection_metadata_sha256": info.inspection_metadata_sha256, "inspection_image_sha256": info.inspection_image_sha256,
        "error": list(error) if error else None,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


# ========================================================================================
class _Run:
    def __init__(self, config: ComparisonConfig, options: ComparisonOptions, ev: Evidence, t0: float) -> None:
        self.cfg, self.opt, self.ev, self.t0 = config, options, ev, t0
        self.issues: list[_Issue] = []
        self.W, self.H = ev.insp_image.width, ev.insp_image.height
        self.RW, self.RH = ev.ref_image.width, ev.ref_image.height
        self.ref, self.insp = ev.ref_perception, ev.insp_perception
        self.timings = {"validation_ms": round((time.perf_counter() - t0) * 1000, 3)}

    def add(self, code: str, evidence: str, message: str, **kw) -> _Issue:
        issue = _Issue(code, evidence, message, kw)
        self.issues.append(issue)
        return issue

    # ------------------------------------------------------------------------------------
    def execute(self) -> ComparisonResult:
        ev = self.ev
        for code, message in ev.review_notes:
            self.add(code, "unavailable", message)
        if not (ev.reference_digest_verified and ev.ref_image_verified and ev.insp_image_verified):
            self.add("INTEGRITY_FAILURE", "integrity",
                     "Provide the original reference metadata and canonical image files to verify evidence hashes.")
        self.ref_audit = audit(ev.ref_original, ev.ref_perception, ev.reference.get("corrections"), "reference",
                               structural_error_code="INVALID_REFERENCE_METADATA")
        self.insp_audit = audit(ev.insp_original, ev.insp_perception, ev.inspection.get("corrections"), "inspection",
                                structural_error_code="INVALID_INSPECTION_METADATA")
        obs_level = {f"{k}:" for k in self.insp_audit.observations}
        for problem in self.insp_audit.problems:
            if not any(problem.startswith(prefix) for prefix in obs_level):
                self.add("UNRESOLVED_MANUAL_CORRECTION", "uncertain",
                         "Inspection correction audit contains an entry that cannot be validated.",
                         diagnostics={"problem": problem})
        self._reference_gate()
        self._inspection_globals()
        if not self.quality_ok:
            return self._recapture_result()
        self.device = self._device()
        self.device_id = self._device_id()
        ta = time.perf_counter()
        self._choose_alignment()
        self.timings["alignment_ms"] = round((time.perf_counter() - ta) * 1000, 3)
        tm = time.perf_counter()
        self._match_rows()
        self._relocations()
        self._unassigned()
        self.timings["matching_ms"] = round((time.perf_counter() - tm) * 1000, 3)
        return self._finalize()

    def _recapture_result(self):
        """Retain evidence bindings without comparing an unusable image."""
        ev, cfg = self.ev, self.cfg
        info = EvidenceInfo(
            reference_metadata_sha256=ev.reference_digest, reference_metadata_digest_verified=ev.reference_digest_verified,
            reference_image_sha256=ev.ref_image_sha, reference_image_verified=ev.ref_image_verified,
            inspection_metadata_sha256=ev.inspection_digest, inspection_image_sha256=ev.insp_image_sha,
            inspection_image_verified=ev.insp_image_verified,
            reference_evidence_sha256=hashlib.sha256(f"{ev.reference_digest}:{ev.ref_image_sha}".encode()).hexdigest(),
            inspection_evidence_sha256=hashlib.sha256(f"{ev.inspection_digest}:{ev.insp_image_sha}".encode()).hexdigest())
        fp = fingerprint(_g(ev.inspection, "inspection_id"), info, cfg, self.opt)
        errors = [IssueRecord(issue_id=f"error-{n:03d}", code=i.code, category="error",
                              evidence="integrity", message=i.message)
                  for n, i in enumerate(self.issues) if CATEGORY_OF.get(i.code) == "error"]
        reason = recapture_reason(self.insp.image_quality)
        incomplete = [IssueRecord(issue_id="recapture-required", code="INSPECTION_INCOMPLETE",
                                  category="incomplete", evidence="uncertain", message=reason)]
        status = ComparisonStatus.ERROR if errors else ComparisonStatus.INCOMPLETE
        data = dict(comparison_id=str(uuid.uuid5(FINGERPRINT_NAMESPACE, fp)), fingerprint=fp,
                    revision=self.opt.revision, created_at=_now(), config_version=cfg.config_version,
                    config_digest=cfg.digest(), options=self.opt.model_dump(mode="json"),
                    **_identity(ev.reference, ev.inspection), status=status, status_reason=reason,
                    incomplete_issues=incomplete, errors=errors, evidence=info,
                    corrections={"reference": self.ref_audit.to_dict(), "inspection": self.insp_audit.to_dict()})
        from .schemas_v3 import ComparisonResultV3
        data["summary"] = compute_summary(ComparisonResultV3.model_construct(**data))
        data["metrics"] = Metrics(total_comparison_ms=round((time.perf_counter() - self.t0) * 1000, 3))
        return ComparisonResultV3.model_validate(data)

    # ---------------------------------------------------------------- reference quality gate
    def _reference_gate(self) -> None:
        p, a = self.ref, self.ref_audit
        self.ref_spatial = spatial_flags(p, self.RW, self.RH, self.cfg)
        problems: list[dict] = []

        def flag(scope, message, obs_id=None):
            problems.append({"scope": scope, "message": message, "obs_id": obs_id})

        dev = p.device
        self.ref_device_ok = bool(dev and box_problem(dev.box_px, self.RW, self.RH) is None and dev.box_valid
                                  and dev.status != "occluded")
        dev_rel = assess_observation(dev, a.obs("DEVICE"), self.RW, self.RH, self.cfg, text_attr="name") if dev else None
        self.ref_device_name_ok = bool(dev_rel and _usable_geometry(dev_rel))
        if dev is None:
            flag("device", "Golden Reference has no device observation.")
        else:
            if not self.ref_device_ok:
                flag("device", "Golden Reference device box is missing, invalid or occluded.", "DEVICE")
            if not self.ref_device_name_ok:
                flag("device", "Golden Reference device geometry is not resolved.", "DEVICE")
        if p.devices_reported != 1:
            flag("device", "Golden Reference does not identify exactly one target device.")
        did = p.device_id
        did_rel = assess_observation(did, a.obs("DEVICE_ID"), self.RW, self.RH, self.cfg) if did else None
        self.ref_device_id_ok = bool(did_rel and did_rel.ocr == "reliable" and _usable_geometry(did_rel)
                                     and not self.ref_spatial.get(did.obs_id))
        if not self.ref_device_id_ok:
            flag("device_id", "Golden Reference device ID is not resolved.", "DEVICE_ID")
        if any(i.severity == "error" for i in p.issues):
            flag("global", "Golden Reference perception contains blocking validation errors.")
        if set(p.response_flags) & COMPLETENESS_FLAGS:
            flag("global", "Golden Reference extraction may be incomplete.")
        for issue in p.issues:
            if issue.severity == "review" and (code := perception_diagnostic(issue.code)):
                self.add(code, "uncertain", issue.message, diagnostics={"perception_issue_code": issue.code})
        for problem in a.problems:
            flag("global", f"Golden Reference correction audit problem: {problem}.")
        self.ref_rows: dict[str, dict] = {}
        for row in ROWS:
            items = getattr(p, row)
            state = getattr(p.rows, row)
            complete = True
            if items and state in ("partial", "not_visible", "empty"):
                complete = False
                flag(row, f"Reference {row} row is marked {state} although it contains ferrules; expected configuration is incomplete.")
            if not items and state != "empty":
                complete = False
                flag(row, f"Reference {row} row has no ferrules and is not confirmed empty (state: {state}).")
            positions = []
            for index, obs in enumerate(self._unique_observations(items, a, self.RW, self.RH), start=1):
                reason = None
                rel = assess_observation(obs, a.obs(obs.obs_id), self.RW, self.RH, self.cfg)
                if box_problem(obs.box_px, self.RW, self.RH) is not None or not obs.box_valid:
                    reason = "reference box invalid"
                elif rel.ocr != "reliable":
                    reason = "reference label unresolved"
                elif not _usable_geometry(rel) or set(self.ref_spatial.get(obs.obs_id, [])) - {"duplicate_detection"}:
                    reason = "reference observation has unresolved structural flags"
                elif a.obs(obs.obs_id).problems:
                    reason = "reference correction audit is inconsistent"
                if reason:
                    complete = False
                    flag(row, f"Reference {obs.obs_id}: {reason}.", obs.obs_id)
                positions.append(_Pos(key=(row, index), row=row, index=index, ref_obs=obs, expected_label=obs.text,
                                      expected_box=obs.box_px, reliable=reason is None, reliability_reason=reason))
            boxes = [q for q in positions if q.reliable]
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    if iou(boxes[i].expected_box, boxes[j].expected_box) >= self.cfg.duplicate_iou:
                        complete = False
                        flag(row, f"Reference {boxes[i].ref_obs.obs_id} and {boxes[j].ref_obs.obs_id} overlap heavily.")
            self.ref_rows[row] = {"complete": complete, "state": state, "positions": positions}
        if p.unassigned:
            for row in ROWS:
                self.ref_rows[row]["complete"] = False
            flag("global", f"Golden Reference contains {len(p.unassigned)} unassigned ferrule observation(s); expected rows cannot be fully established.")
        self.reference_quality = {"usable_for_pass": not problems, "problems": problems,
                                  "rows": {r: {"complete": v["complete"], "state": v["state"], "expected": len(v["positions"])}
                                           for r, v in self.ref_rows.items()}}
        for prob in problems:
            self.add("REFERENCE_INCOMPLETE", "uncertain", prob["message"],
                     row=prob["scope"] if prob["scope"] in ("upper", "lower", "device", "device_id") else "global",
                     expected_obs_id=prob["obs_id"])

    def _unique_observations(self, observations, audit_state, width, height):
        """Collapse identical overlapping detections while preserving conflicting readings."""
        kept = []
        for obs in sorted(observations, key=lambda o: (o.box_px[0] if o.box_px else float("inf"), o.obs_id)):
            rel = assess_observation(obs, audit_state.obs(obs.obs_id), width, height, self.cfg)
            duplicate = next((other for other in kept if rel.ocr == "reliable" and not rel.box_problem and
                other.box_valid and other.status == "ok" and labels_equal(other.text, obs.text, self.cfg.ferrule_label_case_sensitive) and
                iou(other.box_px, obs.box_px) >= self.cfg.duplicate_iou), None)
            if duplicate:
                logging.getLogger(__name__).debug("Duplicate observation %s of %s", obs.obs_id, duplicate.obs_id)
            else:
                kept.append(obs)
        return kept

    # ---------------------------------------------------------------- inspection globals
    def _inspection_globals(self) -> None:
        p = self.insp
        self.insp_spatial = spatial_flags(p, self.W, self.H, self.cfg)
        self.multiple_devices = (p.devices_reported is not None and p.devices_reported > 1) or any(
            i.code == "multiple_devices" for i in p.issues)
        self.target_uncertain = self.multiple_devices or p.devices_reported != 1
        if p.devices_reported is None or p.devices_reported < 1:
            self.add("PERCEPTION_WARNING", "uncertain", "The inspection did not establish exactly one target device.")
        model_warnings = [i for i in p.model_issues if not perception_diagnostic(i)]
        for note in p.model_issues:
            if code := perception_diagnostic(note):
                self.add(code, "uncertain", "Model diagnostic.", diagnostics={"perception_issue_code": note})
        if model_warnings:
            self.add("PERCEPTION_WARNING", "uncertain", "The inspection contains unresolved model reported issues.",
                     diagnostics={"model_issues": model_warnings})
        if self.multiple_devices:
            self.add("MULTIPLE_CANDIDATE_DEVICES", "uncertain",
                     "More than one device may be visible; the target device is not uniquely identified.",
                     diagnostics={"devices_reported": p.devices_reported})
        reason = recapture_reason(p.image_quality)
        self.quality_ok = reason is None
        if reason:
            self.add("COMPARISON_INCONCLUSIVE", "uncertain", reason,
                     diagnostics={"warnings": list(p.image_quality.warnings), "thresholds_provisional": p.image_quality.thresholds_provisional})
        self.complete_ok = not (set(p.response_flags) & COMPLETENESS_FLAGS)
        if not self.complete_ok:
            self.add("INCOMPLETE_INSPECTION_COVERAGE", "uncertain", "The inspection response may be incomplete.",
                     diagnostics={"response_flags": list(p.response_flags)})
            self.add("COMPARISON_INCONCLUSIVE", "uncertain",
                     "The inspection extraction may omit required devices or ferrules. Reprocess the crop.",
                     diagnostics={"response_flags": list(p.response_flags)})
        if any(i.severity == "error" for i in p.issues):
            self.add("COMPARISON_INCONCLUSIVE", "uncertain", "Inspection perception contains validation errors.")
        seen = set()
        for issue in p.issues:
            if issue.severity == "review" and (code := perception_diagnostic(issue.code)):
                self.add(code, "uncertain", issue.message, diagnostics={"perception_issue_code": issue.code})
                continue
            if issue.obs_id is None and issue.severity in ("review", "error") and issue.code not in seen:
                seen.add(issue.code)
                self.add("PERCEPTION_WARNING", "uncertain", f"Inspection perception warning: {issue.message}",
                         diagnostics={"perception_issue_code": issue.code})
        for issue in _unrepresented_issues(p):
            self.add("PERCEPTION_WARNING", "uncertain", f"Inspection observation warning: {issue.message}",
                     diagnostics={"perception_issue_code": issue.code, "obs_id": issue.obs_id})
        self.insp_rows_visibility: dict[str, str] = {}
        for row in ROWS:
            items, state = getattr(p, row), getattr(p.rows, row)
            visibility = "reliable"
            if state in ("partial", "not_visible"):
                visibility = "uncertain"
                self.add("PARTIAL_VISIBILITY", "uncertain", f"Inspection {row} row is marked {state.replace('_', ' ')}; absence and completeness cannot be confirmed.", row=row)
            elif not items and state is None:
                visibility = "uncertain"
                self.add("PARTIAL_VISIBILITY", "uncertain", f"Inspection {row} row has no detections and its visibility was not established.", row=row)
            elif items and state == "empty":
                visibility = "uncertain"
                self.add("PERCEPTION_WARNING", "uncertain", f"Inspection {row} row is marked empty but contains detections.", row=row)
            elif not items and state == "present":
                visibility = "uncertain"
                self.add("PERCEPTION_WARNING", "uncertain", f"Inspection {row} row is marked present but has no detections.", row=row)
            self.insp_rows_visibility[row] = visibility

    # ---------------------------------------------------------------- device and device ID
    def _device(self) -> FieldComparison:
        ref_dev, dev = self.ref.device, self.insp.device
        expected = ref_dev.name if ref_dev else None
        fc = dict(expected=expected, observed=dev.name if dev else None, expected_obs_id="DEVICE" if ref_dev else None,
                  observed_obs_id="DEVICE" if dev else None, expected_box_px=ref_dev.box_px if ref_dev else None,
                  observed_box_px=dev.box_px if dev and dev.box_valid else None)
        if not self.ref_device_name_ok:
            return self._field("REFERENCE_INCOMPLETE", "uncertain", "Expected device type is not resolved in the Golden Reference.", "device", fc)
        if dev is None:
            return self._field("DEVICE_NOT_DETECTED", "unavailable", "No device was detected in the inspection image.", "device", fc)
        rel = assess_observation(dev, self.insp_audit.obs("DEVICE"), self.W, self.H, self.cfg, text_attr="name")
        fc["human_corrected"] = rel.human_corrected
        if self.target_uncertain:
            return self._field("AMBIGUOUS_DEVICE_TYPE", "uncertain", "The target device is not uniquely established.", "device", fc)
        if not _usable_geometry(rel):
            return self._field("AMBIGUOUS_DEVICE_TYPE", "uncertain", "Device type has unreliable spatial evidence.", "device", fc)
        if rel.unaudited_change:
            return self._field("UNRESOLVED_MANUAL_CORRECTION", "uncertain", "Observed device type was changed without a valid correction audit.", "device", fc)
        return FieldComparison(status="MATCH", explanation="Device region established. The device ID is compared separately.", **fc)

    def _device_id(self) -> FieldComparison:
        ref_id, did = self.ref.device_id, self.insp.device_id
        expected = ref_id.text if ref_id else None
        fc = dict(expected=expected, observed=did.text if did else None, expected_obs_id="DEVICE_ID" if ref_id else None,
                  observed_obs_id="DEVICE_ID" if did else None, expected_box_px=ref_id.box_px if ref_id else None,
                  observed_box_px=did.box_px if did and did.box_valid and box_problem(did.box_px, self.W, self.H) is None else None)
        if not self.ref_device_id_ok:
            return self._field("REFERENCE_INCOMPLETE", "uncertain", "Expected device ID is not resolved in the Golden Reference.", "device_id", fc)
        if did is None:
            return self._field("UNREADABLE_DEVICE_ID", "unavailable", "No device ID label was detected in the inspection image.", "device_id", fc)
        rel = assess_observation(did, self.insp_audit.obs("DEVICE_ID"), self.W, self.H, self.cfg)
        fc["human_corrected"] = rel.human_corrected
        if self.target_uncertain or self.insp_spatial.get(did.obs_id):
            return self._field("AMBIGUOUS_DEVICE_ID", "uncertain", "The target device ID has ambiguous spatial evidence.", "device_id", fc)
        if not _usable_geometry(rel):
            return self._field("AMBIGUOUS_DEVICE_ID", "uncertain", "Device ID has unreliable spatial evidence.", "device_id", fc)
        if rel.unaudited_change:
            return self._field("UNRESOLVED_MANUAL_CORRECTION", "uncertain", "Observed device ID was changed without a valid correction audit.", "device_id", fc)
        if rel.ocr == "unavailable" or (rel.ocr != "reliable" and did.status in ("unreadable", "occluded")):
            return self._field("UNREADABLE_DEVICE_ID", "unavailable", f"Observed device ID is not readable ({rel.ocr_reason}).", "device_id", fc)
        if rel.ocr != "reliable":
            return self._field("AMBIGUOUS_DEVICE_ID", "uncertain", f"Observed device ID is ambiguous ({rel.ocr_reason}).", "device_id", fc)
        cs = self.cfg.device_id_case_sensitive
        if labels_equal(expected, did.text, cs):
            return FieldComparison(status="MATCH", explanation="Device ID matches exactly.", **fc)
        if ocr_confusable(expected, did.text, self.cfg.ocr_confusable_pairs) and not rel.human_corrected:
            return self._field("AMBIGUOUS_DEVICE_ID", "suspected",
                               f"Observed device ID {did.text!r} differs from {expected!r} only by OCR-confusable characters. The reading remains unconfirmed.", "device_id", fc)
        return self._field("WRONG_DEVICE_ID", "confirmed", f"Expected device ID {expected!r} but observed {did.text!r}.", "device_id", fc)

    def _field(self, code, evidence, message, row, fc) -> FieldComparison:
        issue = self.add(code, evidence, message, row=row, expected_obs_id=fc.get("expected_obs_id"),
                         observed_obs_id=fc.get("observed_obs_id"), expected_label=fc.get("expected"),
                         observed_label=fc.get("observed"), expected_box_px=fc.get("expected_box_px"),
                         observed_box_px=fc.get("observed_box_px"))
        status = code if code in FieldComparison.model_fields["status"].annotation.__args__ else "REFERENCE_INCOMPLETE"
        out = FieldComparison(status=status, explanation=message, **fc)
        issue.kw["_field"] = out
        return out

    # ---------------------------------------------------------------- alignment
    def _choose_alignment(self) -> None:
        cfg, mode = self.cfg, self.opt.alignment
        dev = self.insp.device
        self.insp_device_ok = bool(dev and dev.box_valid and box_problem(dev.box_px, self.W, self.H) is None and dev.status != "occluded")
        attempts: list[dict] = []
        alignment = None
        if mode in ("auto", "device_relative"):
            alignment = level1(self.ref.device.box_px if self.ref.device else None, dev.box_px if dev else None,
                               self.ref_device_ok, self.insp_device_ok, cfg)
            attempts += alignment.attempts
        self.registration_attempted = False
        if mode == "registration" or (mode == "auto" and not alignment.accepted and cfg.registration_enabled):
            alignment = self._register(attempts)
        self.alignment = alignment
        self.alignment.attempts = attempts
        if not alignment.accepted:
            self._provisional_frames()

    def _register(self, attempts: list[dict]) -> Alignment:
        self.registration_attempted = True
        ref_dev = self.ref.device.box_px if self.ref.device and self.ref_device_ok else None
        excludes = [o.box_px for o in self.ref.observations() if o.box_px and box_problem(o.box_px, self.RW, self.RH) is None]
        search = self.insp.device.box_px if self.insp_device_ok else None
        reg = register(self.ev.ref_image.rgb, self.ev.insp_image.rgb, ref_dev, excludes, search, self.cfg)
        attempts += reg.attempts
        reg.attempts = attempts
        return reg

    def _provisional_frames(self) -> None:
        """Frames used only for diagnostic, non-authoritative matching when alignment failed."""
        ref_dev = self.ref.device.box_px if self.ref_device_ok else [0, 0, self.RW, self.RH]
        insp_dev = self.insp.device.box_px if self.insp_device_ok else [0, 0, self.W, self.H]
        self.alignment.ref_frame, self.alignment.insp_frame = Frame.from_box(ref_dev), Frame.from_box(insp_dev)
        self.alignment.H = None
        self.alignment.reliable = False

    def _consistency(self, row_results) -> tuple[bool, dict]:
        pairs = [p for ra in row_results.values() for p in ra.pairs]
        diag: dict = {"pairs": len(pairs)}
        ok = True
        if pairs:
            med = median(p.du_pitch for p in pairs)
            diag["median_du_pitch"] = round(med, 4)
            if abs(med) > self.cfg.max_systematic_shift_pitch_fraction:
                ok = False; diag["reason"] = "systematic horizontal shift of matched ferrules"
            us = [(p.expected.u, p.observed.u) for p in pairs]
            spread = max(u for u, _ in us) - min(u for u, _ in us)
            if len(us) >= 3 and spread >= 0.3:
                mx = sum(u for u, _ in us) / len(us); my = sum(v for _, v in us) / len(us)
                sxx = sum((u - mx) ** 2 for u, _ in us)
                a = sum((u - mx) * (v - my) for u, v in us) / sxx if sxx > 0 else 1.0
                diag["fitted_u_scale"] = round(a, 4)
                if abs(a - 1.0) > self.cfg.max_systematic_scale_deviation:
                    ok = False; diag["reason"] = "systematic horizontal scale error of matched ferrules"
        both_nonempty = any(ra_exp and ra_obs for ra_exp, ra_obs in getattr(self, "_row_counts", {}).values())
        if not pairs and both_nonempty:
            ok = False; diag["reason"] = "no admissible correspondence although both images contain ferrules"
        return ok, diag

    # ---------------------------------------------------------------- rows
    def _elements(self, row: str):
        al = self.alignment
        exp, ref_pos = [], {}
        for pos in self.ref_rows[row]["positions"]:
            if pos.expected_box and box_problem(pos.expected_box, self.RW, self.RH) is None:
                u, v, wn, hn = (al.ref_rel(pos.expected_box) if al.accepted else al.ref_frame.to_rel(pos.expected_box))
                exp.append(Element(pos.ref_obs.obs_id, u, v, wn, hn, pos.expected_label))
            ref_pos[pos.ref_obs.obs_id] = pos
        obs_elems, invalid = [], []
        for obs in self._unique_observations(getattr(self.insp, row), self.insp_audit, self.W, self.H):
            if obs.box_valid and box_problem(obs.box_px, self.W, self.H) is None:
                u, v, wn, hn = al.insp_rel(obs.box_px) if al.accepted else al.insp_frame.to_rel(obs.box_px)
                obs_elems.append(Element(obs.obs_id, u, v, wn, hn, obs.text))
            else:
                invalid.append(obs)
        return exp, ref_pos, obs_elems, invalid

    def _run_matching(self):
        results, self._row_counts, prepared = {}, {}, {}
        for row in ROWS:
            exp, ref_pos, obs_elems, invalid = self._elements(row)
            other = [e for r in ROWS if r != row for e in self._elements(r)[0]]
            pitch, height, how = row_scale(exp, obs_elems or other, self.cfg)
            ra = align_row(exp, obs_elems, pitch, height, self.cfg)
            ra.diagnostics["pitch_source"] = how
            results[row] = ra
            prepared[row] = (exp, ref_pos, obs_elems, invalid)
            self._row_counts[row] = (len(exp), len(obs_elems))
        return results, prepared

    def _match_rows(self) -> None:
        results, prepared = self._run_matching()
        if self.alignment.accepted and self.alignment.level == 1:
            ok, diag = self._consistency(results)
            self.alignment.quality["post_match_consistency"] = diag
            if not ok:
                self.alignment.reasons.append("device-relative frame inconsistent with matched ferrule geometry: " + diag.get("reason", ""))
                for attempt in self.alignment.attempts:
                    if attempt.get("method") == "device_relative":
                        attempt.update(post_match_consistent=False, post_match_diagnostics=diag)
                level1_alignment = self.alignment
                if self.opt.alignment == "auto" and self.cfg.registration_enabled:
                    reg = self._register(list(level1_alignment.attempts))
                    if reg.accepted:
                        reg.reasons = list(level1_alignment.reasons) + list(reg.reasons)
                        self.alignment = reg
                        results, prepared = self._run_matching()
                    else:
                        level1_alignment.attempts = reg.attempts
                        level1_alignment.reliable = False
                else:
                    level1_alignment.reliable = False
        if not self.alignment.reliable:
            self.add("UNRELIABLE_ALIGNMENT", "uncertain",
                     "Reliable spatial correspondence between reference and inspection could not be established; position results are provisional.",
                     diagnostics={"reasons": list(self.alignment.reasons) or [a.get("reason") for a in self.alignment.attempts]})
            self.add("COMPARISON_INCONCLUSIVE", "uncertain",
                     "The required physical positions could not be established. Check the crop and device geometry.")
        self.positions: dict[str, list[PositionResult]] = {r: [] for r in ROWS}
        self.unmatched_obs: list[ObservedResult] = []
        self.row_summaries: list[RowSummary] = []
        self.pos_index: dict[tuple, _Pos] = {}
        self.pos_result: dict[tuple, PositionResult] = {}
        self.pos_issue: dict[tuple, _Issue] = {}
        all_insp = [o for o in self.insp.ferrules() if o.box_px and box_problem(o.box_px, self.W, self.H) is None]
        for row in ROWS:
            ra = results[row]
            exp, ref_pos, obs_elems, invalid = prepared[row]
            obs_by_id = {o.obs_id: o for o in getattr(self.insp, row)}
            matched_exp = {p.expected.obs_id: p for p in ra.pairs}
            exp_by_id = {e.obs_id: e for e in exp}
            for pos in self.ref_rows[row]["positions"]:
                self.pos_index[pos.key] = pos
                pair = matched_exp.get(pos.ref_obs.obs_id)
                if pair is not None:
                    result = self._classify_pair(row, pos, pair, obs_by_id[pair.observed.obs_id], ra)
                else:
                    result = self._classify_missing(row, pos, exp_by_id.get(pos.ref_obs.obs_id), ra, obs_elems, invalid)
                self.positions[row].append(result)
                self.pos_result[pos.key] = result
            for elem in ra.unmatched_observed:
                self.unmatched_obs.append(self._classify_extra(row, obs_by_id[elem.obs_id], elem, ra, exp, all_insp))
            for obs in invalid:
                rel = assess_observation(obs, self.insp_audit.obs(obs.obs_id), self.W, self.H, self.cfg)
                issue = self.add("INVALID_BOUNDING_BOX", "unavailable", f"Inspection {obs.obs_id} has no valid bounding box ({rel.box_problem}); it cannot be placed.",
                                 row=row, observed_obs_id=obs.obs_id, observed_label=obs.text)
                self.unmatched_obs.append(ObservedResult(row=row, observed_obs_id=obs.obs_id, observed_label=obs.text, observed_box_px=None,
                                                         status="INVALID_BOUNDING_BOX", reliability=self._rel(rel, "unavailable", row),
                                                         explanation=issue.message, issue_ids=[], diagnostics={"_issue": id(issue)}))
                issue.kw["_observed"] = self.unmatched_obs[-1]
            self.row_summaries.append(RowSummary(
                row=row, reference_state=self.ref_rows[row]["state"], inspection_state=getattr(self.insp.rows, row),
                reference_reliable=self.ref_rows[row]["complete"], expected_count=len(self.ref_rows[row]["positions"]),
                observed_count=len(getattr(self.insp, row)), pitch=round(ra.pitch, 6), ferrule_height=round(ra.height, 6),
                matching_method="monotonic_dp_alignment", gap_penalty=self.cfg.gap_penalty, total_cost=ra.total_cost,
                diagnostics=ra.diagnostics if self.opt.include_diagnostics else {}))

    def _rel(self, rel, correspondence: str, row: str) -> Reliability:
        return Reliability(presence=rel.presence, localization=rel.localization, ocr=rel.ocr, correspondence=correspondence,
                           visibility=self.insp_rows_visibility.get(row, "not_applicable"), reasons=list(rel.reasons))

    def _corr(self, pair, accepted, reason) -> Correspondence:
        return Correspondence(method=f"monotonic_dp/{self.alignment.method}", accepted=accepted, du_pitch=pair.du_pitch,
                              dv_height=pair.dv_height, size_log_ratio=pair.size_log, cost=pair.cost, margin=pair.margin,
                              alternatives=pair.alternatives if self.opt.include_diagnostics else [], reason=reason)

    def _classify_pair(self, row, pos: _Pos, pair, obs, ra) -> PositionResult:
        rel = assess_observation(obs, self.insp_audit.obs(obs.obs_id), self.W, self.H, self.cfg)
        corr_level = "reliable"
        base = dict(row=row, position_index=pos.index, expected_obs_id=pos.ref_obs.obs_id, expected_label=pos.expected_label,
                    expected_box_px=pos.expected_box, observed_obs_id=obs.obs_id, observed_label=obs.text,
                    observed_box_px=obs.box_px, human_corrected=rel.human_corrected)
        pos.observed_label = obs.text
        cs = self.cfg.ferrule_label_case_sensitive
        equal = labels_equal(pos.expected_label, obs.text, cs)
        confusable = ocr_confusable(pos.expected_label, obs.text, self.cfg.ocr_confusable_pairs)
        label_cmp = "match" if equal else ("ocr_confusable" if confusable else ("mismatch" if obs.text else "not_compared"))
        status, code, evidence, msg = None, None, "uncertain", ""
        suspected_wrong = bool(obs.text) and not equal
        overlapping_conflict = any(o.obs_id != obs.obs_id and o.box_valid and obs.box_valid and
            o.status == "ok" and o.text and obs.text and not labels_equal(o.text, obs.text, cs) and
            iou(o.box_px, obs.box_px) >= self.cfg.duplicate_iou for o in self.insp.ferrules())
        if not pos.reliable:
            status = code = "REFERENCE_INCOMPLETE"
            msg = f"Expected {pos.ref_obs.obs_id} is not reliable in the Golden Reference ({pos.reliability_reason})."
        elif not self.alignment.reliable or self.target_uncertain:
            corr_level = "uncertain"
            if equal and rel.ocr == "reliable":
                status = "MATCH"
                msg = "Label matches, but the spatial alignment is not reliable (provisional correspondence)."
            else:
                status = code = "AMBIGUOUS_CORRESPONDENCE"
                msg = "Provisional correspondence only (alignment unreliable); label comparison cannot be confirmed."
        elif pair.ambiguous or pair.size_inconsistent:
            corr_level = "uncertain"
            status = code = "AMBIGUOUS_CORRESPONDENCE"
            msg = ("Competing admissible candidate within the ambiguity margin." if pair.ambiguous
                   else "Matched box size differs strongly from the reference.")
        elif overlapping_conflict:
            status = code = "AMBIGUOUS_CORRESPONDENCE"
            msg = "Overlapping observations disagree about the required ferrule identity."
        elif (rel.duplicate or "duplicate_detection" in self.insp_spatial.get(obs.obs_id, [])) and not (
                equal and rel.ocr == "reliable" and not rel.occluded and not rel.box_problem and not pair.ambiguous):
            status = code = "DUPLICATE_DETECTION"
            msg = f"{obs.obs_id} may be a duplicate detection."
        elif rel.occluded:
            status = code = "OCCLUDED_OBSERVATION"
            msg = f"{obs.obs_id} is occluded; label and position cannot be confirmed."
        elif _structural_flags(rel) or set(self.insp_spatial.get(obs.obs_id, [])) - {"duplicate_detection"}:
            corr_level = "uncertain"
            status = code = "AMBIGUOUS_CORRESPONDENCE"
            msg = f"{obs.obs_id} has structural flags ({', '.join(sorted(set(rel.structural) | set(self.insp_spatial.get(obs.obs_id, []))))})."
        elif rel.unaudited_change:
            status = code = "UNRESOLVED_MANUAL_CORRECTION"
            msg = f"Reviewed label of {obs.obs_id} is not explained by a valid correction audit."
        elif rel.box_problem:
            status = code = "AMBIGUOUS_CORRESPONDENCE"
            corr_level = "uncertain"
            msg = f"{obs.obs_id} has unreliable localization ({rel.box_problem})."
        elif rel.ocr == "unavailable" or (rel.ocr != "reliable" and obs.status == "unreadable"):
            status = code = "UNREADABLE_FERRULE_ID"
            evidence = "unavailable"
            msg = f"Ferrule is present at the expected position but its label is unreadable (expected {pos.expected_label!r})."
            suspected_wrong = False
        elif rel.ocr != "reliable":
            status = code = "AMBIGUOUS_FERRULE_ID"
            msg = f"Ferrule label is ambiguous ({rel.ocr_reason}); expected {pos.expected_label!r}, read {obs.text!r}."
        elif equal:
            status = "MATCH"
            msg = "Label matches at the expected physical position."
            if rel.human_corrected:
                msg += " Observed label was set by an audited human correction."
        elif confusable and not rel.human_corrected:
            status = code = "AMBIGUOUS_FERRULE_ID"
            evidence = "suspected"
            msg = f"Read {obs.text!r} differs from expected {pos.expected_label!r} only by OCR-confusable characters. The reading remains unconfirmed."
        else:
            status = "WRONG_FERRULE_ID"
            code, evidence = "WRONG_FERRULE_ID", "confirmed"
            msg = f"Expected {pos.expected_label!r} at {row} position {pos.index}, observed {obs.text!r}."
        reliability = self._rel(rel, corr_level, row)
        result = PositionResult(status=status, label_comparison=label_cmp, reliability=reliability,
                                correspondence=self._corr(pair, corr_level == "reliable", "admissible minimum-cost monotonic match"),
                                explanation=msg, **base)
        if code:
            diag = {"correspondence": result.correspondence.model_dump(mode="json")}
            if suspected_wrong and code not in ("WRONG_FERRULE_ID",):
                diag["suspected_wrong_label"] = True
            issue = self.add(code, evidence, msg, row=row, position_index=pos.index, expected_obs_id=pos.ref_obs.obs_id,
                             observed_obs_id=obs.obs_id, expected_label=pos.expected_label, observed_label=obs.text,
                             expected_box_px=pos.expected_box, observed_box_px=obs.box_px, diagnostics=diag)
            issue.kw["_position"] = pos.key
            self.pos_issue[pos.key] = issue
        return result

    def _projected(self, pos: _Pos):
        if not (self.alignment.accepted and self.alignment.reliable) or not pos.expected_box:
            return None, 0.0, "spatial alignment is not reliable; no expected position is projected"
        try:
            box = self.alignment.ref_box_to_inspection(pos.expected_box)
        except ValueError:
            return None, 0.0, "projection is degenerate"
        frac = inside_fraction(box, self.W, self.H)
        clipped, _ = clip_box(box, self.W, self.H)
        if clipped is None:
            return None, frac, "expected position lies outside the inspection image"
        return clipped, frac, None

    def _classify_missing(self, row, pos: _Pos, elem, ra, obs_elems, invalid) -> PositionResult:
        base = dict(row=row, position_index=pos.index, expected_obs_id=pos.ref_obs.obs_id, expected_label=pos.expected_label,
                    expected_box_px=pos.expected_box)
        if not pos.reliable or elem is None:
            msg = f"Expected {pos.ref_obs.obs_id} cannot be evaluated: {pos.reliability_reason or 'reference box invalid'}."
            issue = self.add("REFERENCE_INCOMPLETE", "uncertain", msg, row=row, position_index=pos.index,
                             expected_obs_id=pos.ref_obs.obs_id, expected_label=pos.expected_label, expected_box_px=pos.expected_box)
            issue.kw["_position"] = pos.key
            self.pos_issue[pos.key] = issue
            return PositionResult(status="REFERENCE_INCOMPLETE", explanation=msg, **base)
        projected, inside, loc_reason = self._projected(pos)
        reasons, code = [], None
        if not self.alignment.reliable:
            reasons.append("alignment unreliable")
        if self.insp_rows_visibility[row] != "reliable":
            reasons.append(f"inspection {row} row visibility not established ({getattr(self.insp.rows, row)})")
            code = "PARTIAL_VISIBILITY"
        if self.alignment.reliable and inside < self.cfg.min_inside_fraction_for_absence:
            reasons.append("expected position is not fully inside the inspection image")
            code = "PARTIAL_VISIBILITY"
        near, dist = nearest(elem, ra.unmatched_observed, ra.pitch)
        if near is not None and dist <= self.cfg.near_miss_pitch_fraction:
            reasons.append(f"unmatched observation {near.obs_id} lies {dist:.2f} pitch away (ambiguous)")
            code = code or "AMBIGUOUS_CORRESPONDENCE"
        if invalid:
            reasons.append("row contains observations without valid boxes")
        occluded = [o.obs_id for o in getattr(self.insp, row) if o.status == "occluded"]
        if occluded:
            reasons.append("row contains occluded observations: " + ", ".join(occluded))
        for un in self.insp.unassigned:
            if not un.box_valid or box_problem(un.box_px, self.W, self.H) is not None:
                reasons.append(f"unassigned {un.obs_id} without a valid box may be this ferrule")
            elif self.alignment.accepted:
                u = self.alignment.insp_rel(un.box_px)[0]
                if abs(u - elem.u) / ra.pitch <= self.cfg.near_miss_pitch_fraction:
                    reasons.append(f"unassigned {un.obs_id} lies near the expected position")
        if not self.quality_ok:
            reasons.append("image quality warnings")
        if not self.complete_ok:
            reasons.append("perception response may be incomplete")
        if self.multiple_devices:
            reasons.append("multiple candidate devices")
        anchors = [p for p in ra.pairs if not p.ambiguous]
        if self.cfg.require_row_anchor_for_missing and not anchors and getattr(self.insp.rows, row) != "empty":
            reasons.append("no reliably matched neighbouring ferrule anchors this row")
        if not self.alignment.reliable and code == "AMBIGUOUS_CORRESPONDENCE":
            code = None  # provisional geometry: proximity is not meaningful evidence
        # The perception contract contains detections and row visibility, but no independent
        # physical absence evidence. A detector omission can never establish a missing wire.
        reasons.append("no independent physical evidence of absence")
        status = code or "SUSPECTED_MISSING_FERRULE"
        evidence = "suspected"
        msg = f"Expected {pos.expected_label!r} at {row} position {pos.index} was not observed, but absence is not confirmed: " + "; ".join(reasons) + "."
        rel = Reliability(presence="unavailable", localization="reliable" if projected else "unavailable", ocr="not_applicable",
                          correspondence="reliable" if self.alignment.reliable else "uncertain",
                          visibility=self.insp_rows_visibility[row], reasons=reasons)
        result = PositionResult(status=status, projected_expected_box_px=projected, reliability=rel, explanation=msg, **base)
        issue = self.add(status, evidence, msg, row=row, position_index=pos.index, expected_obs_id=pos.ref_obs.obs_id,
                         expected_label=pos.expected_label, expected_box_px=pos.expected_box, projected_expected_box_px=projected,
                         localization_unavailable_reason=loc_reason, diagnostics={"absence_evidence_gaps": reasons, "expected_u": round(elem.u, 4)})
        issue.kw["_position"] = pos.key
        self.pos_issue[pos.key] = issue
        return result

    def _classify_extra(self, row, obs, elem, ra, exp, all_insp) -> ObservedResult:
        rel = assess_observation(obs, self.insp_audit.obs(obs.obs_id), self.W, self.H, self.cfg)
        reasons, code = [], None
        dup_with = [o.obs_id for o in all_insp if o.obs_id != obs.obs_id and iou(o.box_px, obs.box_px) >= self.cfg.duplicate_iou]
        if rel.duplicate or dup_with:
            code = "DUPLICATE_DETECTION"
            reasons.append("overlaps another detection" + (f" ({', '.join(sorted(dup_with))})" if dup_with else ""))
        if self.insp_spatial.get(obs.obs_id):
            reasons.append("spatial flags: " + ", ".join(self.insp_spatial[obs.obs_id]))
        matched_ids = {p.expected.obs_id for p in ra.pairs}
        near, dist = nearest(elem, exp, ra.pitch)
        close = sorted(((abs(e.u - elem.u) / ra.pitch, e.obs_id) for e in exp
                        if abs(e.u - elem.u) / ra.pitch <= self.cfg.near_miss_pitch_fraction))
        for d, eid in close:
            if eid not in matched_ids:
                code = code or "AMBIGUOUS_CORRESPONDENCE"
                reasons.append(f"lies {d:.2f} pitch from unmatched expected {eid}")
            elif any(iou(o.box_px, obs.box_px) > 0.05 for o in all_insp if o.obs_id != obs.obs_id):
                reasons.append(f"overlaps another observation near expected {eid}")
        if not self.alignment.reliable:
            reasons.append("alignment unreliable")
        if rel.occluded or _structural_flags(rel) or rel.ocr != "reliable":
            reasons.append("observation reliability flags: " + ", ".join(rel.reasons or [obs.status]))
        if not (-self.cfg.extra_device_margin <= elem.u <= 1 + self.cfg.extra_device_margin):
            reasons.append("outside the device extent; may belong to another device")
        if not self.ref_rows[row]["complete"]:
            reasons.append("reference row is incomplete")
        if self.target_uncertain:
            reasons.append("target device not uniquely established")
        if not self.alignment.reliable and code == "AMBIGUOUS_CORRESPONDENCE":
            code = None  # provisional geometry: proximity is not meaningful evidence
        if not reasons:
            status, evidence = "EXTRA_FERRULE", "confirmed"
            msg = f"Unexpected ferrule {obs.obs_id} ({obs.text!r}) in the {row} row at a position the reference leaves empty."
        else:
            status = code or "SUSPECTED_EXTRA_FERRULE"
            evidence = "suspected"
            msg = f"Observation {obs.obs_id} ({obs.text!r}) has no expected counterpart, but it is not confirmed as an extra ferrule: " + "; ".join(reasons) + "."
        issue = self.add(status, evidence, msg, row=row, observed_obs_id=obs.obs_id, observed_label=obs.text,
                         observed_box_px=obs.box_px, diagnostics={"u": round(elem.u, 4), "nearest_expected": near.obs_id if near else None,
                                                                  "nearest_expected_distance_pitch": None if near is None else round(dist, 4),
                                                                  "reasons": reasons})
        result = ObservedResult(row=row, observed_obs_id=obs.obs_id, observed_label=obs.text, observed_box_px=obs.box_px,
                                status=status, reliability=self._rel(rel, "unavailable", row), explanation=msg,
                                diagnostics={"u": round(elem.u, 4)})
        issue.kw["_observed"] = result
        return result

    # ---------------------------------------------------------------- swaps / misplacement
    def _relocations(self) -> None:
        wrong = []
        for key, result in self.pos_result.items():
            if result.status == "WRONG_FERRULE_ID":
                pos = self.pos_index[key]
                pos.observed_label = result.observed_label
                wrong.append(pos)
        if not wrong:
            return
        cs = self.cfg.ferrule_label_case_sensitive
        index: dict[str, list] = {}
        for key, pos in sorted(self.pos_index.items()):
            if pos.reliable and pos.expected_label:
                index.setdefault(pos.expected_label if cs else pos.expected_label.casefold(), []).append(key)
        for pos in wrong:
            pos.observed_label = pos.observed_label if cs else (pos.observed_label or "").casefold()
        status_map = {k: r.status for k, r in self.pos_result.items()}
        cycles, notes = find_relocations(wrong, index, status_map)
        where = lambda k: {"row": k[0], "position_index": k[1], "expected_label": self.pos_index[k].expected_label}
        for note in notes.values():
            if "target" in note:
                note["target"] = where(note["target"])
            if "candidates" in note:
                note["candidates"] = [where(k) for k in note["candidates"]]
        for cycle in cycles:
            members = []
            for key in cycle:
                result, issue = self.pos_result[key], self.pos_issue.pop(key)
                self.issues = [i for i in self.issues if i is not issue]
                members.append({"row": result.row, "position_index": result.position_index,
                                "expected_obs_id": result.expected_obs_id, "observed_obs_id": result.observed_obs_id,
                                "expected_label": result.expected_label, "observed_label": result.observed_label,
                                "expected_box_px": result.expected_box_px, "observed_box_px": result.observed_box_px})
            cross = len({m["row"] for m in members}) > 1
            kind = "swap" if len(cycle) == 2 else "permutation"
            desc = ", ".join(f"{m['row']} {m['position_index']} holds {m['observed_label']!r} (expects {m['expected_label']!r})" for m in members)
            group = self.add("SWAPPED_FERRULES", "confirmed",
                             f"{'Cross-row ' if cross else ''}{kind} of {len(cycle)} ferrules: {desc}.",
                             row=members[0]["row"] if not cross else "global",
                             related_obs_ids=[m["observed_obs_id"] for m in members],
                             diagnostics={"relationship": kind, "cycle_length": len(cycle), "cross_row": cross, "members": members})
            group.kw["_group"] = list(cycle)
            for key in cycle:
                result = self.pos_result[key]
                self.pos_result[key] = result.model_copy(update={
                    "status": "WRONG_FERRULE_POSITION",
                    "explanation": f"Label {result.observed_label!r} belongs to another position; part of a {kind} group."})
                self.pos_issue[key] = group
        for key, note in notes.items():
            if note["relation"] == "label_belongs_to_other_position":
                result, issue = self.pos_result[key], self.pos_issue[key]
                issue.code = "WRONG_FERRULE_POSITION"
                target = note["target"]
                issue.message = (f"Label {result.observed_label!r} at {result.row} position {result.position_index} belongs at "
                                 f"{target['row']} position {target['position_index']}; {result.expected_label!r} is expected here.")
                issue.kw.setdefault("diagnostics", {})["relocation"] = note
                self.pos_result[key] = result.model_copy(update={"status": "WRONG_FERRULE_POSITION", "explanation": issue.message})
            else:
                self.pos_issue[key].kw.setdefault("diagnostics", {})["relocation"] = note
        for row in ROWS:
            self.positions[row] = [self.pos_result[(row, r.position_index)] for r in self.positions[row]]

    # ---------------------------------------------------------------- unassigned
    def _unassigned(self) -> None:
        self.unassigned_results: list[ObservedResult] = []
        for obs in sorted(self.insp.unassigned, key=lambda o: o.obs_id):
            rel = assess_observation(obs, self.insp_audit.obs(obs.obs_id), self.W, self.H, self.cfg)
            diag = {}
            if self.alignment.accepted and rel.box_problem is None:
                u, v, _, _ = self.alignment.insp_rel(obs.box_px)
                diag = {"u": round(u, 4), "v": round(v, 4)}
            msg = f"Ferrule {obs.obs_id} ({obs.text!r}) could not be assigned to the upper or lower row."
            issue = self.add("UNASSIGNED_FERRULE", "uncertain", msg, row="unassigned", observed_obs_id=obs.obs_id,
                             observed_label=obs.text, observed_box_px=obs.box_px if rel.box_problem is None else None,
                             diagnostics=diag)
            result = ObservedResult(row="unassigned", observed_obs_id=obs.obs_id, observed_label=obs.text,
                                    observed_box_px=obs.box_px if rel.box_problem is None else None, status="UNASSIGNED_FERRULE",
                                    reliability=self._rel(rel, "unavailable", "unassigned"), explanation=msg, diagnostics=diag)
            issue.kw["_observed"] = result
            self.unassigned_results.append(result)

    # ---------------------------------------------------------------- finalize
    def _finalize(self) -> ComparisonResult:
        ev, cfg = self.ev, self.cfg
        # Retain technical diagnostics in the log. Required fields and positions
        # without positive evidence receive an actionable inconclusive finding.
        active = []
        for issue in self.issues:
            if not is_technical(issue.code):
                active.append(issue)
                continue
            logging.getLogger(__name__).debug("Comparison diagnostic %s: %s %s", issue.code, issue.message, issue.kw)
            if "_position" in issue.kw or "_field" in issue.kw or (
                    issue.code == "REFERENCE_INCOMPLETE" and any(not r["complete"] for r in self.ref_rows.values())):
                issue.kw.setdefault("diagnostics", {})["technical_code"] = issue.code
                issue.code = "COMPARISON_INCONCLUSIVE"
                active.append(issue)
        self.issues = active
        records: list[IssueRecord] = []
        attach: dict[int, list[str]] = {}
        position_issue_ids: dict[tuple, str] = {}
        for n, issue in enumerate(self.issues, start=1):
            issue_id = f"issue-{n:03d}"
            kw = {k: v for k, v in issue.kw.items() if not k.startswith("_")}
            records.append(IssueRecord(issue_id=issue_id, code=issue.code, category=CATEGORY_OF[issue.code],
                                       evidence=issue.evidence, message=issue.message, **kw))
            if "_position" in issue.kw:
                position_issue_ids[issue.kw["_position"]] = issue_id
            for key in issue.kw.get("_group", []):
                position_issue_ids[key] = issue_id
            if "_observed" in issue.kw:
                attach[id(issue.kw["_observed"])] = [issue_id]
            if "_field" in issue.kw:
                attach[id(issue.kw["_field"])] = [issue_id]
        for row in ROWS:
            self.positions[row] = [p.model_copy(update={"issue_ids": [position_issue_ids[(row, p.position_index)]],
                                   **({"status": "COMPARISON_INCONCLUSIVE"} if
                                      self.pos_issue[(row, p.position_index)].code == "COMPARISON_INCONCLUSIVE" else {})})
                                   if (row, p.position_index) in position_issue_ids else p for p in self.positions[row]]
        unmatched = [o.model_copy(update={"issue_ids": attach.get(id(o), []), "diagnostics": {k: v for k, v in o.diagnostics.items() if k != "_issue"}})
                     for o in self.unmatched_obs if attach.get(id(o)) or not is_technical(o.status)]
        unmatched.sort(key=lambda o: (o.row, o.observed_obs_id))
        unassigned = [o.model_copy(update={"issue_ids": attach.get(id(o), [])}) for o in self.unassigned_results]
        def field_result(value):
            issue = next((i for i in self.issues if i.kw.get("_field") is value), None)
            return value.model_copy(update={"issue_ids": attach.get(id(value), []), **(
                {"status": "COMPARISON_INCONCLUSIVE"} if issue and issue.code == "COMPARISON_INCONCLUSIVE" else {})})
        device, device_id = field_result(self.device), field_result(self.device_id)
        defects = [r for r in records if r.category == "defect"]
        reviews = [r for r in records if r.category == "review"]
        errors = [r for r in records if r.category == "error"]
        status = aggregate(len(errors), len(defects), len(reviews))
        al = self.alignment
        alignment = AlignmentInfo(
            method=al.method if al.accepted else "none", level=al.level if al.accepted and al.reliable else 3,
            accepted=al.accepted, reliable=al.reliable,
            transform_ref_to_inspection=None if al.H is None else [[round(float(x), 9) for x in r] for r in al.H],
            geometric_quality=al.quality, attempts=al.attempts if self.opt.include_diagnostics else [],
            reasons=list(al.reasons))
        info = EvidenceInfo(
            reference_metadata_sha256=ev.reference_digest, reference_metadata_digest_verified=ev.reference_digest_verified,
            reference_image_sha256=ev.ref_image_sha, reference_image_verified=ev.ref_image_verified,
            inspection_metadata_sha256=ev.inspection_digest, inspection_image_sha256=ev.insp_image_sha,
            inspection_image_verified=ev.insp_image_verified,
            reference_evidence_sha256=hashlib.sha256(f"{ev.reference_digest}:{ev.ref_image_sha}".encode()).hexdigest(),
            inspection_evidence_sha256=hashlib.sha256(f"{ev.inspection_digest}:{ev.insp_image_sha}".encode()).hexdigest())
        fp = fingerprint(_g(ev.inspection, "inspection_id"), info, cfg, self.opt)
        localization = build_items([*defects, *reviews], self.W, self.H, self.RW, self.RH)
        data = dict(
            comparison_id=str(uuid.uuid5(FINGERPRINT_NAMESPACE, fp)), fingerprint=fp, revision=self.opt.revision,
            created_at=_now(), config_version=cfg.config_version, config_digest=cfg.digest(),
            options=self.opt.model_dump(mode="json"), **_identity(ev.reference, ev.inspection),
            status=status, status_reason=status_reason(status, len(defects), len(reviews), len(errors)),
            device=device, device_id=device_id, upper=self.positions["upper"], lower=self.positions["lower"],
            unmatched_observations=unmatched, unassigned=unassigned, rows=self.row_summaries,
            defects=defects, review_issues=reviews, errors=errors, localization=localization, alignment=alignment,
            reference_quality=self.reference_quality,
            corrections={"reference": self.ref_audit.to_dict(), "inspection": self.insp_audit.to_dict()},
            evidence=info,
        )
        result = ComparisonResult.model_construct(**data)
        data["summary"] = compute_summary(result)
        data["metrics"] = Metrics(total_comparison_ms=round((time.perf_counter() - self.t0) * 1000, 3),
                                  validation_ms=self.timings.get("validation_ms", 0.0), alignment_ms=self.timings.get("alignment_ms", 0.0),
                                  matching_ms=self.timings.get("matching_ms", 0.0), registration_attempted=self.registration_attempted)
        return ComparisonResult.model_validate(data)


def compare(golden_reference, inspection, reference_image=None, inspection_image=None, options=None,
            config: ComparisonConfig | None = None, **kw) -> ComparisonResult:
    """Functional convenience wrapper around ComparisonEngine.compare."""
    return ComparisonEngine(config).compare(golden_reference, inspection, reference_image, inspection_image, options, **kw)
