"""Generate a small, fully local synthetic dataset in a new directory."""
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw
from inspection_engine.config import Settings
from inspection_engine.coordinates import pixels_to_ai
from inspection_engine.schemas import PerceptionResult, ProcessingStatus, ProviderInfo, ImageInfo
from inspection_engine.sorting import sort_and_number
from inspection_engine.validation import apply_extraction, assess, build_extraction


def create(destination: Path):
    destination = destination.resolve()
    destination.mkdir(parents=True, exist_ok=False)
    for name in ("images", "annotations", "predictions"):
        (destination / name).mkdir()
    samples = []
    for index, split in enumerate(("calibration", "calibration", "validation", "validation", "test", "test")):
        ident = f"synthetic-{index}"
        width, height = 900, 600
        device_box, id_box = [250, 150, 650, 450], [370, 260, 530, 320]
        upper = [{"id": f"-A0{index}-{j}", "box": [290 + 120*j, 30, 350 + 120*j, 120], "visibility": "visible"}
                 for j in range(3)]
        lower = [{"id": f"-B0{index}-{j}", "box": [290 + 120*j, 480, 350 + 120*j, 570], "visibility": "visible"}
                 for j in range(2)]
        device = {"name": "VMR", "id": f"ID0{index}", "box": device_box, "id_box": id_box}
        image = Image.new("RGB", (width, height), (230-index, 230-index, 230-index))
        draw = ImageDraw.Draw(image)
        draw.rectangle(device_box, fill=(120, 120, 130))
        draw.rectangle(id_box, fill="white")
        draw.text((id_box[0]+5, id_box[1]+5), device["id"], fill="black")
        for obs in upper + lower:
            draw.rectangle(obs["box"], fill="white", outline="black")
            draw.text((obs["box"][0]+3, obs["box"][1]+5), obs["id"], fill="black")
        image_path = destination / "images" / (ident + ".png")
        image.save(image_path)
        sha = hashlib.sha256(image_path.read_bytes()).hexdigest()
        truth = {"image": image_path.name, "device": device, "upper": upper, "lower": lower,
                 "condition": "correct" if index % 2 == 0 else "defective"}
        (destination / "annotations" / (ident + ".json")).write_text(json.dumps(truth, indent=2), encoding="utf-8")

        def ai(box):
            return [round(x) for x in pixels_to_ai(box, width, height)]
        def observations(items):
            return [{"id": o["id"], "box": ai(o["box"]), "status": "ok"} for o in items]
        raw = {"device": {"name": device["name"], "id": device["id"], "box": ai(device_box),
                          "id_box": ai(id_box), "status": "ok"},
               "upper": observations(upper), "lower": observations(lower), "unassigned": [],
               "rows": {"upper": "present", "lower": "present"}, "devices": 1, "issues": []}
        if index == 5:
            raw["upper"][0]["id"] += "X"
        pred = PerceptionResult(inspection_id=ident, timestamp="synthetic", status=ProcessingStatus.ERROR,
                                provider=ProviderInfo(model="synthetic", endpoint_path="offline", prompt_version="synthetic.v1"),
                                image=ImageInfo(name=image_path.name, sha256=sha, source_format="PNG",
                                                original_width=width, original_height=height))
        settings = Settings()
        apply_extraction(pred, build_extraction(raw, width, height, settings))
        sort_and_number(pred)
        assess(pred, settings)
        (destination / "predictions" / (ident + ".json")).write_text(pred.model_dump_json(indent=2), encoding="utf-8")
        samples.append({"id": ident, "image": "images/" + image_path.name,
                        "annotation": "annotations/" + ident + ".json", "sha256": sha,
                        "panel": f"panel-{index}", "session": f"session-{index}", "split": split})
    (destination / "manifest.json").write_text(json.dumps({"version": "panelsight.dataset.v1", "samples": samples}, indent=2),
                                                encoding="utf-8")
