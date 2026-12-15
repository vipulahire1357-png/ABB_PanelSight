"""Checked-in synthetic fixture: known pixel boxes <-> model coordinates <-> rendering."""
import json

import cv2
import numpy as np

from inspection_engine.annotation import COLOR_DEVICE
from inspection_engine.engine import InspectionEngine
from inspection_engine.evaluation import evaluate
from inspection_engine.schemas import ProcessingStatus

from .conftest import FIXTURES, FakeClient, make_synthetic_image


def test_checked_in_fixture_matches_generator():
    img = cv2.cvtColor(cv2.imread(str(FIXTURES / "synthetic_device.png")), cv2.COLOR_BGR2RGB)
    assert np.array_equal(img, make_synthetic_image())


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
