"""Checked-in synthetic fixture: known pixel boxes <-> model coordinates <-> rendering."""
import json

import cv2
import numpy as np

from inspection_engine.annotation import COLOR_DEVICE
from inspection_engine.engine import InspectionEngine
from inspection_engine.evaluation import evaluate
from inspection_engine.schemas import ProcessingStatus

from .conftest import FIXTURES, SYN_DEVICE_ID, SYN_LOWER, SYN_UPPER, FakeClient, make_synthetic_image


def test_checked_in_fixture_matches_generator():
    img = cv2.cvtColor(cv2.imread(str(FIXTURES / "synthetic_device.png")), cv2.COLOR_BGR2RGB)
    generated = make_synthetic_image()
    assert img.shape == generated.shape
    # Hershey glyph rasterization differs between supported OpenCV versions.
    # Keep the device layout exact and allow small shifts in the text strokes.
    text_regions = [(SYN_DEVICE_ID[0] + 8, SYN_DEVICE_ID[1] + 15,
                     SYN_DEVICE_ID[0] + 85, SYN_DEVICE_ID[1] + 48)]
    text_regions += [(x + 3, y + 27, x + 31, y + 51)
                     for x, y, _, _ in [*SYN_UPPER.values(), *SYN_LOWER.values()]]
    layout = np.ones(img.shape[:2], dtype=bool)
    kernel = np.ones((5, 5), dtype=np.uint8)
    for x0, y0, x1, y1 in text_regions:
        layout[y0:y1, x0:x1] = False
        masks = [np.all(image[y0:y1, x0:x1] < 100, axis=2) for image in (img, generated)]
        assert all(mask.any() for mask in masks)
        for source, target in (masks, masks[::-1]):
            nearby = cv2.dilate(target.astype(np.uint8), kernel).astype(bool)
            assert (source & nearby).sum() / source.sum() >= 0.8
    assert np.array_equal(img[layout], generated[layout])


def test_fixture_pipeline_against_ground_truth(settings):
    response = json.loads((FIXTURES / "synthetic_response.json").read_text())
    gt = json.loads((FIXTURES / "synthetic_ground_truth.json").read_text())
    res = InspectionEngine(settings, client=FakeClient(primary=response)).inspect_sync(FIXTURES / "synthetic_device.png")
    p = res.perception
    assert p.status == ProcessingStatus.COMPLETE
    assert [o.box_px for o in p.upper] == [o["box"] for o in gt["upper"]]
    assert [o.text for o in p.lower] == [o["id"] for o in gt["lower"]]
    x0, y0, x1, y1 = gt["device"]["box"]
    assert tuple(res.annotated_bgr[y0 + 100, x0]) == COLOR_DEVICE
    report = evaluate([(gt, p)])
    assert report["ferrule_precision"] == 1.0 and report["ferrule_recall"] == 1.0  # mocked: not AI accuracy
