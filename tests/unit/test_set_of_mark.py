import numpy as np

from panelsight.imaging.set_of_mark import draw_marks, order_boxes, place_labels


def test_order_right_to_left_and_rows():
    items = [("a", [0, 0, 10, 10]), ("b", [20, 0, 30, 10]), ("c", [40, 2, 50, 12]), ("d", [0, 50, 10, 60])]
    assert order_boxes(items, "left_to_right") == ["a", "b", "c", "d"]
    assert order_boxes(items, "right_to_left") == ["c", "b", "a", "d"]


def test_order_is_deterministic_regardless_of_input_order():
    items = [("x1", [100, 0, 120, 10]), ("x2", [0, 0, 20, 10]), ("x3", [50, 0, 70, 10])]
    assert order_boxes(items) == order_boxes(list(reversed(items))) == ["x2", "x3", "x1"]


def _overlap(a, b):
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def test_labels_do_not_cover_candidate_boxes():
    boxes = [[40, 40, 100, 70], [120, 40, 180, 70], [200, 40, 260, 70]]
    labels = place_labels(boxes, ["[1]", "[2]", "[3]"], (300, 120), 0.6, 2)
    for lb in labels:
        assert all(not _overlap(lb, b) for b in boxes)
        assert 0 <= lb[0] and lb[2] <= 300 and 0 <= lb[1] and lb[3] <= 120
    for i in range(3):
        for j in range(i + 1, 3):
            assert not _overlap(labels[i], labels[j])


def test_draw_marks_preserves_unmarked_crop():
    crop = np.zeros((120, 300, 3), np.uint8)
    marked = draw_marks(crop, [(1, [40, 40, 100, 70]), (2, [120, 40, 180, 70])], 2, 0.6)
    assert crop.sum() == 0 and marked.sum() > 0 and marked.shape == crop.shape
    # interior of candidate box (where printed text lives) stays untouched
    assert marked[50:60, 50:90].sum() == 0
