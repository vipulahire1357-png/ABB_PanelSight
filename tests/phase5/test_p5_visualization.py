import hashlib

import numpy as np

from hierarchical_comparison import render_comparison

from .helpers import run, tb, two, v5


def test_v2_annotation_is_deterministic_and_marks_projection_dashed():
    ref = two()
    case = v5(ref, [ref[0], tb(200, 300, "X2", ["-X2-1", "-X2-2"], ["-X2-3", "-X2-4"], skip_up=(1,))], tag="viz5")
    r = run(case)
    a, b = render_comparison(r, case.inspection_image), render_comparison(r, case.inspection_image)
    assert hashlib.sha256(a.tobytes()).digest() == hashlib.sha256(b.tobytes()).digest()
    f = next(f for d in r.wiring for f in d.upper.ferrules if f.status == "SUSPECTED_MISSING_FERRULE")
    x0, y0, x1, y1 = f.projected_expected_box_px
    amber = np.all(a[y0, x0:x1] == (0, 176, 255), axis=1)
    assert 0 < amber.sum() < (x1 - x0)
    ok = next(f for d in r.wiring for f in d.lower.ferrules if f.status == "MATCH")
    assert tuple(a[ok.observed_box_px[1], ok.observed_box_px[0] + 3]) == (40, 170, 40)
