"""Offline end-to-end inspections with synthetic images and the SIMULATED mock provider."""
import pytest

from panelsight.config import ConfigError
from panelsight.domain.models import Verdict
from panelsight.imaging.preprocessing import load_image
from panelsight.inspection.pipeline import InspectionPipeline, PipelineOptions
from panelsight.storage.db import Database, DuplicateInspectionError
from tests.conftest import REF_PATH, SAMPLES, make_settings


def inspect(tmp_path, image, scenario="truth", rois=None, options=None, export=False, **over):
    s = make_settings(tmp_path, mock_scenario=scenario, max_retries=1, **over)
    pl = InspectionPipeline(s)
    prep = pl.prepare([SAMPLES / image], REF_PATH, "op", "PRJ", "PNL", None, rois, options)
    return pl.run(prep, export=export), prep


def test_reference_free_extraction_returns_canonical_observation(tmp_path):
    s = make_settings(tmp_path)
    pl = InspectionPipeline(s)
    image = SAMPLES / "panel_pass.png"
    from PIL import Image
    with Image.open(image) as source:
        roi = [0, 0, source.width, source.height]
    result = pl.extract(image, roi, device_hint="VMR", project_id="PRJ", panel_id="PNL",
                        extraction_id="reference-draft-test")
    assert result["observation"].schema_version == "panelsight.observation.v1"
    assert result["observation"].objects
    assert result["observation"].coverage == "UNKNOWN"
    assert result["cropped_image"] and result["annotated_image"]


@pytest.mark.parametrize("image,scenario,expected", [
    ("panel_pass.png", "truth", "PASS"),
    ("panel_mismatch.png", "truth", "FAIL"),
    ("panel_glare.png", "truth", "REVIEW"),
    ("panel_missing_ferrule.png", "truth", "REVIEW"),
    ("panel_wrong_device_id.png", "truth", "FAIL"),
    ("panel_pass.png", "invalid_response", "ERROR"),
    ("panel_pass.png", "server_error", "ERROR"),
    ("panel_pass.png", "timeout", "ERROR"),
    ("panel_pass.png", "auth_error", "ERROR"),
    ("panel_pass.png", "missing_mark", "ERROR"),
    ("panel_pass.png", "duplicate_mark", "ERROR"),
    ("panel_pass.png", "all_unreadable", "REVIEW"),
    ("panel_pass.png", "rate_limit_then_ok", "PASS"),
])
def test_scenarios(tmp_path, image, scenario, expected):
    res, _ = inspect(tmp_path, image, scenario)
    assert res.verdict.value == expected
    assert res.simulated and not res.release_authorized
    if expected != "PASS":
        assert res.verdict_reasons


def test_missing_required_roi_is_review(tmp_path):
    s = make_settings(tmp_path)
    props = InspectionPipeline(s).auto_rois(load_image(SAMPLES / "panel_pass.png", "x"))
    rois = [{"image_index": 0, "roi_type": r.roi_type.value, "bbox": r.bbox_xyxy_px} for r in props
            if r.roi_type.value != "device_id"]
    res, _ = inspect(tmp_path, "panel_pass.png", rois=rois)
    assert res.verdict == Verdict.REVIEW
    assert any(i.code.value == "INCOMPLETE_COVERAGE" for i in res.issues)


def test_manual_ferrule_rois_become_candidates(tmp_path):
    import json
    truth = json.loads((SAMPLES / "panel_pass.truth.json").read_text())
    rois = [{"image_index": 0, "roi_type": "lower_terminal_row", "bbox": [380, 710, 1220, 870]}]
    rois += [{"image_index": 0, "roi_type": "ferrule", "bbox": t["bbox"]} for t in truth["items"]
             if t["kind"] == "ferrule" and t["row"] == "lower"]
    res, prep = inspect(tmp_path, "panel_pass.png", rois=rois)
    lower_cands = [c for c in prep.candidates if c.roi_id == "roi_001"]
    assert len(lower_cands) == 4 and all(c.source == "manual" for c in lower_cands)
    assert len(prep.crops) == 1  # ferrule ROIs consumed by the row crop
    lower_checks = [c for c in res.checks if c.row_id == "lower" and c.check_type == "ferrule_label"]
    assert all(c.result == "MATCH" for c in lower_checks)
    assert res.verdict == Verdict.REVIEW  # other required coverage missing


def test_marker_mapping_traceable(tmp_path):
    res, prep = inspect(tmp_path, "panel_pass.png")
    upper = next(c for c in res.crops if c.roi_type == "upper_terminal_row")
    # right_to_left: mark 1 must be the rightmost candidate
    xs = [m.bbox_xyxy_px[0] for m in upper.marks]
    assert xs == sorted(xs, reverse=True)
    for m in upper.marks:
        x0, y0 = upper.bbox_xyxy_px[:2]
        assert m.bbox_crop_px[0] == m.bbox_xyxy_px[0] - x0 and m.bbox_crop_px[1] == m.bbox_xyxy_px[1] - y0
    assert {o.candidate_id for o in res.observations} == {c.candidate_id for c in res.candidates}


@pytest.mark.parametrize("opts", [PipelineOptions("full_image", "coordinates", False, False),
                                  PipelineOptions("tight", "coordinates", True, False),
                                  PipelineOptions("tight", "visual", False, False)])
def test_variant_pipelines_work(tmp_path, opts):
    res, prep = inspect(tmp_path, "panel_mismatch.png", options=opts)
    assert res.verdict == Verdict.FAIL
    if opts.mark_mode == "coordinates":
        assert all(pc.marked_rgb is None and pc.mark_coords for pc in prep.crops)
    if opts.crop_mode == "full_image":
        assert len(prep.crops) == 1


def test_coordinates_prompt_lists_marks(tmp_path):
    s = make_settings(tmp_path)
    pl = InspectionPipeline(s)
    prep = pl.prepare([SAMPLES / "panel_pass.png"], REF_PATH, "op", "P", "Q", None, None,
                      PipelineOptions("tight", "coordinates", True, False))
    reqs = pl._requests(prep)
    assert "0-1000" in reqs[0].prompt.dynamic_text and "[1] [" in reqs[0].prompt.dynamic_text
    # prompts never reveal expected labels (blind transcription)
    for r in reqs:
        full = r.prompt.system_text + r.prompt.dynamic_text
        assert "-BAR1-L1" not in full and "-BAR1-15" not in full


def test_stable_prompt_prefix_across_crops(tmp_path):
    s = make_settings(tmp_path)
    pl = InspectionPipeline(s)
    prep = pl.prepare([SAMPLES / "panel_pass.png"], REF_PATH, "op", "P", "Q")
    hashes = {r.prompt.prefix_hash for r in pl._requests(prep)}
    assert len(hashes) == 1


def test_vision_first_pass_proposals(tmp_path, monkeypatch):
    import panelsight.inspection.pipeline as pmod
    monkeypatch.setattr(pmod, "propose_label_boxes", lambda *a, **k: [])
    res, prep = inspect(tmp_path, "panel_pass.png", options=PipelineOptions(vision_proposals=True))
    assert any(c.source == "vision" for c in res.candidates)
    assert res.verdict == Verdict.PASS


def test_idempotent_job_ids(tmp_path):
    s = make_settings(tmp_path)
    db = Database(s.resolve(s.db_path))
    pl = InspectionPipeline(s, db=db)
    prep = pl.prepare([SAMPLES / "panel_pass.png"], REF_PATH, "op", "P", "Q", "INS-IDEM-1")
    r1 = pl.run(prep, export=False)
    prep2 = pl.prepare([SAMPLES / "panel_pass.png"], REF_PATH, "op", "P", "Q", "INS-IDEM-1")
    r2 = pl.run(prep2, export=False)
    assert r2.job_fingerprint == r1.job_fingerprint and r2.completed_at == r1.completed_at
    prep3 = pl.prepare([SAMPLES / "panel_glare.png"], REF_PATH, "op", "P", "Q", "INS-IDEM-1")
    with pytest.raises(DuplicateInspectionError):
        pl.run(prep3, export=False)


def test_multi_image_inspection(tmp_path):
    s = make_settings(tmp_path)
    pl = InspectionPipeline(s)
    prep = pl.prepare([SAMPLES / "panel_pass.png", SAMPLES / "panel_glare.png"], REF_PATH, "op", "P", "Q")
    res = pl.run(prep, export=True)
    assert len(res.images) == 2 and res.verdict == Verdict.PASS   # glare position fused from the clear image
    assert len(list((tmp_path / "out").glob("inspection_*/annotated_images/*"))) == 2


def test_duplicate_image_content_skipped(tmp_path):
    s = make_settings(tmp_path)
    pl = InspectionPipeline(s)
    prep = pl.prepare([SAMPLES / "panel_pass.png", SAMPLES / "panel_pass.png"], REF_PATH, "op", "P", "Q")
    assert len(prep.images) == 1 and prep.load_errors


def test_production_mode_guards(tmp_path):
    with pytest.raises(ConfigError):
        make_settings(tmp_path, app_mode="production", vision_provider="mock")
    s = make_settings(tmp_path, app_mode="production", vision_provider="abby", abby_api_key="x" * 20,
                      abby_model="m")
    with pytest.raises(Exception, match="unapproved|approved"):
        InspectionPipeline(s).prepare([SAMPLES / "panel_pass.png"], REF_PATH, "op", "P", "Q")


def test_invalid_identifiers_rejected(tmp_path):
    s = make_settings(tmp_path)
    with pytest.raises(ValueError):
        InspectionPipeline(s).prepare([SAMPLES / "panel_pass.png"], REF_PATH, "../etc", "P", "Q")
