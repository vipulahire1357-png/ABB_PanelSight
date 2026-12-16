"""Create a labelled, entirely synthetic offline comparison evaluation fixture."""
import argparse
import hashlib
import json
from pathlib import Path

from comparison_engine.evaluation import standard_scenarios


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", required=True)
    args = parser.parse_args()
    root = Path(args.destination).resolve()
    root.mkdir(parents=True, exist_ok=False)
    for name in ("images", "annotations", "cases"):
        (root / name).mkdir()
    samples, cases = [], []
    for index, scenario in enumerate(standard_scenarios(3)):
        ident = scenario.name
        case = scenario.case
        split = ("calibration", "validation", "test")[index % 3]
        image = f"images/{ident}.png"
        (root / image).write_bytes(case.inspection_image)
        perception = case.insp_meta["perception"]
        truth = {"image": Path(image).name, "device": None, "upper": [], "lower": []}
        if perception.get("device"):
            device = perception["device"]
            did = perception.get("device_id") or {}
            truth["device"] = {"name": device["name"], "id": did.get("text"),
                               "box": device["box_px"], "id_box": did.get("box_px")}
        for row in ("upper", "lower"):
            truth[row] = [{"id": obs["text"], "box": obs["box_px"], "visibility": "visible"}
                          for obs in perception[row] if obs.get("box_px")]
        annotation = f"annotations/{ident}.json"
        (root / annotation).write_text(json.dumps(truth), encoding="utf-8")
        files = {}
        for key, data, suffix in (("reference_metadata", case.golden_reference, "json"),
                                  ("inspection_metadata", case.inspection, "json"),
                                  ("reference_image", case.reference_image, "png")):
            files[key] = f"cases/{ident}-{key}.{suffix}"
            (root / files[key]).write_bytes(data)
        files["inspection_image"] = image
        samples.append({"id": ident, "image": image, "annotation": annotation,
                        "sha256": hashlib.sha256(case.inspection_image).hexdigest(),
                        "panel": ident, "session": ident, "split": split})
        cases.append({"sample_id": ident, "expected_status": scenario.expected_status,
                      "expected_defects": list(scenario.expected_defects.elements()), **files})
    (root / "dataset.json").write_text(json.dumps({"version": "panelsight.dataset.v1", "samples": samples}, indent=2),
                                       encoding="utf-8")
    (root / "comparison.json").write_text(json.dumps({"version": "panelsight.comparison_dataset.v1",
        "dataset": "dataset.json", "cases": cases}, indent=2), encoding="utf-8")
    print(json.dumps({"created": True, "cases": len(cases)}))


if __name__ == "__main__":
    main()
