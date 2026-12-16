"""Generate synthetic example inputs (reference, PASS/FAIL/REVIEW inspections) and results."""
from __future__ import annotations

import copy
from pathlib import Path

from . import synthetic as syn
from .engine import ComparisonEngine


def write_examples(folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    results = folder / "example_comparison_results"
    results.mkdir(exist_ok=True)
    spec = syn.default_spec()
    fail = copy.deepcopy(spec); fail.upper[0], fail.upper[1] = fail.upper[1], fail.upper[0]; fail.lower[2] = None
    cases = {
        "pass": syn.make_case(transform=syn.T(40, 30) @ syn.S(1.2), out_size=(1170, 790), inspection_id="aaaaaaaa-0000-4000-8000-000000000001"),
        "fail": syn.make_case(insp_spec=fail, inspection_id="aaaaaaaa-0000-4000-8000-000000000002", attempt=1),
        "review": syn.make_case(insp_edit=lambda p: p["upper"][2].update(text=None, status="unreadable", issues=["observation_unreadable"]),
                                insp_original_edit=lambda p: p["upper"][2].update(text=None, status="unreadable", issues=["observation_unreadable"]),
                                inspection_id="aaaaaaaa-0000-4000-8000-000000000003", attempt=2),
    }
    written = []
    first = cases["pass"]
    for name, data in (("reference.json", first.golden_reference), ("reference.png", first.reference_image)):
        (folder / name).write_bytes(data); written.append(folder / name)
    engine = ComparisonEngine()
    for name, case in cases.items():
        (folder / f"inspection_{name}.json").write_bytes(case.inspection)
        (folder / f"inspection_{name}.png").write_bytes(case.inspection_image)
        result = engine.compare(*case.args())
        (results / f"comparison_{name}.json").write_text(result.to_json() + "\n", encoding="utf-8")
        written += [folder / f"inspection_{name}.json", folder / f"inspection_{name}.png", results / f"comparison_{name}.json"]
    return written
