"""Integration on committed Phase 1/2 fixtures (tests/fixtures/spatial).

The fixtures use a placeholder image hash, so a deterministic PNG with the same
dimensions is rendered and its real hash is bound into copies of the evidence.
The committed fixture files themselves are never modified.
"""
import copy
import hashlib
import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from hierarchical_comparison import Verdict, compare_hierarchical
from spatial_engine import analyze_spatial, generate_terminal_slot_model

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "spatial"
PERCEPTION = ROOT / "perception_three_terminal_groups.json"
ADMIN = ROOT / "admin_three_terminal_groups.json"
pytestmark = pytest.mark.skipif(not (PERCEPTION.exists() and ADMIN.exists()), reason="repository fixtures not present")


def _png(perception: dict) -> bytes:
    w, h = perception["image"]["original_width"], perception["image"]["original_height"]
    img = np.full((h, w, 3), 90, np.uint8)
    for d in perception["devices"]:
        x0, y0, x1, y1 = d["device"]["box_px"]
        img[y0:y1, x0:x1] = 150
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, format="PNG")
    return buf.getvalue()


def _bind(raw: dict, png: bytes, run_id: str) -> dict:
    p = copy.deepcopy(raw)
    p["image"]["sha256"] = hashlib.sha256(png).hexdigest()
    p["inspection_id"] = run_id
    return p


def _inputs(edit_text: tuple[str, str] | None = None):
    raw = json.loads(PERCEPTION.read_text("utf-8"))
    png = _png(raw)
    sha = hashlib.sha256(png).hexdigest()
    ref = _bind(raw, png, "REF")
    insp_orig = _bind(raw, png, "INSP")
    insp_rev, corrections = copy.deepcopy(insp_orig), []
    if edit_text:
        d3 = insp_rev["devices"][2]
        obs = next(o for o in d3["upper"] if o["text"] == edit_text[0])
        corrections = [{"obs_id": obs["obs_id"], "field": "text", "before": obs["text"], "after": edit_text[1]}]
        obs["text"] = edit_text[1]
    ref_spatial, insp_spatial = analyze_spatial(ref), analyze_spatial(insp_orig)
    model = generate_terminal_slot_model(ref, ref_spatial, reference_id="GR-FIX", reference_version="1",
                                         admin_definitions=json.loads(ADMIN.read_text("utf-8")))
    ref_meta = {"metadata_schema_version": "panelsight.golden_reference.v2", "golden_reference_id": "GR-FIX", "version": 1,
                "project": {"id": "P"}, "device_class": {"name": "TB"}, "image_hashes": {"canonical_sha256": sha},
                "perception": ref, "original_perception": ref, "corrections": []}
    ref_bytes = json.dumps(ref_meta).encode()
    insp_meta = {"metadata_schema_version": "panelsight.inspection.v2", "inspection_id": "I-FIX",
                 "golden_reference": {"id": "GR-FIX", "version": 1, "metadata_sha256": hashlib.sha256(ref_bytes).hexdigest(),
                                      "image_sha256": sha},
                 "project": {"id": "P"}, "device_class": {"name": "TB"}, "image_hashes": {"canonical_sha256": sha},
                 "perception": insp_rev, "original_perception": insp_orig, "corrections": corrections}
    return dict(golden_reference=ref_bytes, inspection=json.dumps(insp_meta).encode(), reference_image=png,
                inspection_image=png, reference_spatial=ref_spatial, inspection_spatial=insp_spatial, slot_model=model)


def test_committed_fixture_identical_crop_has_no_defects_and_no_false_pass():
    r = compare_hierarchical(**_inputs(), created_at="t")
    assert r.status != Verdict.ERROR, r.status_reason
    assert not [f for f in r.findings if f.category == "defect"]
    assert r.summary.matched_devices == 3
    # Two groups have only provisional (label-derived) slots, so the crop cannot PASS by default.
    assert r.status == Verdict.REVIEW and "UNVERIFIED_SLOT_POSITIONS" in {f.code for f in r.findings}


def test_committed_fixture_audited_ocr_change_is_detected_on_admin_device():
    raw = json.loads(PERCEPTION.read_text("utf-8"))
    original = next(o["text"] for o in raw["devices"][2]["upper"] if o["text"])
    r = compare_hierarchical(**_inputs((original, original + "Z")), created_at="t")
    wrong = [f for f in r.findings if f.code == "WRONG_FERRULE_ID"]
    assert r.status == Verdict.FAIL and len(wrong) == 1 and wrong[0].observed_value == original + "Z"
