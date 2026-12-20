import hashlib
import json

import cv2
import numpy as np

from hierarchical_comparison import render_comparison
from hierarchical_comparison.cli import main
from hierarchical_comparison.synthetic import build_case, terminal_group

from .helpers import run, slot, two_groups


def _case():
    ref = two_groups()
    insp = [terminal_group(100, 200, "X1", ["-X1-2", "-X1-1"]), terminal_group(200, 300, "X2", ["-X2-1", "-X2-2"], skip_up=(1,))]
    return build_case(ref, insp, tag="viz")


def test_annotation_is_deterministic_and_distinguishes_projection():
    case = _case()
    r = run(case)
    a = render_comparison(r, case.inspection_image)
    b = render_comparison(r, case.inspection_image)
    assert hashlib.sha256(a.tobytes()).hexdigest() == hashlib.sha256(b.tobytes()).hexdigest()
    s = slot(r, "REF-D02-U02")
    x0, y0, x1, y1 = s.projected_expected_box_px
    edge = a[y0, x0:x1]
    amber = np.all(edge == (0, 176, 255), axis=1)
    assert 0 < amber.sum() < len(edge)  # dashed: coloured and uncoloured segments on the projected edge
    swapped = slot(r, "REF-D01-U01").observed[0].box_px
    assert tuple(a[swapped[1], swapped[0] + 3]) == (15, 0, 255)  # confirmed defect drawn red, solid


def test_annotation_does_not_modify_source_array():
    case = _case()
    r = run(case)
    rgb = cv2.imdecode(np.frombuffer(case.inspection_image, np.uint8), cv2.IMREAD_COLOR)[:, :, ::-1].copy()
    before = rgb.copy()
    render_comparison(r, rgb)
    assert np.array_equal(before, rgb)


def test_cli_writes_new_result_and_annotation(tmp_path):
    case = _case()
    files = {}
    for name, value in case.kwargs.items():
        p = tmp_path / f"{name}.bin"
        p.write_bytes(value if isinstance(value, bytes) else value.model_dump_json().encode())
        files[name] = str(p)
    out, ann = tmp_path / "result.json", tmp_path / "annotated.png"
    code = main(["compare", "--reference-metadata", files["golden_reference"], "--inspection-metadata", files["inspection"],
                 "--reference-image", files["reference_image"], "--inspection-image", files["inspection_image"],
                 "--reference-spatial", files["reference_spatial"], "--inspection-spatial", files["inspection_spatial"],
                 "--slot-model", files["slot_model"], "--out", str(out), "--annotated", str(ann)])
    assert code == 6 and json.loads(out.read_text())["status"] == "FAIL" and ann.exists()
