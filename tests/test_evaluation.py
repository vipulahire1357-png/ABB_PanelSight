from inspection_engine.config import Settings
from inspection_engine.evaluation import evaluate, match_boxes
from inspection_engine.schemas import PerceptionResult, ProcessingStatus, ProviderInfo
from inspection_engine.sorting import sort_and_number
from inspection_engine.validation import apply_extraction, assess, build_extraction

from .conftest import SYN_DEVICE, SYN_DEVICE_ID, SYN_H, SYN_LOWER, SYN_UPPER, SYN_W, synthetic_response


def pred(data):
    s = Settings()
    r = PerceptionResult(inspection_id="i", timestamp="t", status=ProcessingStatus.ERROR,
                         provider=ProviderInfo(model="m", endpoint_path="/p", prompt_version="v"))
    apply_extraction(r, build_extraction(data, SYN_W, SYN_H, s))
    sort_and_number(r)
    assess(r, s)
    return r


GT = {"image": "syn.png", "device": {"name": "VMR", "id": "BAR1", "box": SYN_DEVICE, "id_box": SYN_DEVICE_ID},
      "upper": [{"id": k, "box": v} for k, v in SYN_UPPER.items()],
      "lower": [{"id": k, "box": v} for k, v in SYN_LOWER.items()]}


def test_perfect_prediction():
    rep = evaluate([(GT, pred(synthetic_response()))])
    assert rep["ferrule_precision"] == 1.0 and rep["ferrule_recall"] == 1.0
    assert rep["ferrule_ocr_exact_match"] == 1.0 and rep["device_id_exact_match"] == 1.0
    assert rep["row_assignment_accuracy"] == 1.0 and rep["mean_box_iou"] == 1.0


def test_missing_and_wrong_ocr():
    data = synthetic_response()
    data["lower"] = data["lower"][:1]
    data["upper"][0]["id"] = "-BAR1-L9"
    rep = evaluate([(GT, pred(data))])
    assert rep["ferrule_recall"] == 0.8 and rep["ferrule_precision"] == 1.0
    assert rep["ferrule_ocr_exact_match"] == 0.75


def test_one_to_one_matching():
    gt = [[0, 0, 10, 10]]
    preds = [[0, 0, 10, 10], [0, 0, 10, 9]]
    assert len(match_boxes(gt, preds, 0.5)) == 1
