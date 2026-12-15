from inspection_engine.schemas import Observation, PerceptionResult, ProcessingStatus, ProviderInfo
from inspection_engine.sorting import sort_and_number, sort_row


def obs(text, box, row="upper"):
    return Observation(obs_id="TMP", kind="ferrule", row=row, text=text, status="ok", box_px=box, box_valid=box is not None)


def test_left_to_right_by_center_not_text():
    items = [obs("A-3", [300, 0, 340, 10]), obs("Z-1", [10, 0, 50, 10]), obs("M-2", [150, 5, 190, 15])]
    assert [o.text for o in sort_row(items)] == ["Z-1", "M-2", "A-3"]


def test_invalid_boxes_last_and_stable():
    items = [obs("x", None), obs("b", [100, 0, 110, 5]), obs("y", None), obs("a", [0, 0, 10, 5])]
    assert [o.text for o in sort_row(items)] == ["a", "b", "x", "y"]


def test_rows_independent_and_ids():
    r = PerceptionResult(inspection_id="x", timestamp="t", status=ProcessingStatus.COMPLETE,
                         provider=ProviderInfo(model="m", endpoint_path="/p", prompt_version="v"))
    r.upper = [obs("u2", [200, 0, 210, 5]), obs("u1", [0, 0, 10, 5])]
    r.lower = [obs("l2", [90, 50, 99, 60], "lower"), obs("l1", [5, 50, 15, 60], "lower"), obs("l3", [500, 50, 510, 60], "lower")]
    r.unassigned = [obs("x1", [1, 1, 2, 2], "unassigned")]
    sort_and_number(r)
    assert [(o.obs_id, o.text) for o in r.upper] == [("U01", "u1"), ("U02", "u2")]
    assert [(o.obs_id, o.text) for o in r.lower] == [("L01", "l1"), ("L02", "l2"), ("L03", "l3")]
    assert r.unassigned[0].obs_id == "X01"


def test_tie_breaker_deterministic():
    items = [obs("lower-y", [0, 50, 10, 60]), obs("upper-y", [0, 0, 10, 10])]
    assert [o.text for o in sort_row(items)] == ["upper-y", "lower-y"]
