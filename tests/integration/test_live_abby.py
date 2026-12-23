"""Live ABBY integration tests. Opt-in only:

    $env:PANELSIGHT_LIVE_TESTS="1"; python -m pytest tests/integration -q

They use only a synthetic, non-confidential image (plus optional images in
PANELSIGHT_LIVE_IMAGE that you are authorised to upload).

Set PANELSIGHT_LIVE_MULTI_IMAGE=1 as well to enable the synthetic batch smoke test.
"""
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.getenv("PANELSIGHT_LIVE_TESTS") != "1", reason="live ABBY tests are opt-in")


def test_live_api_smoke():
    from inspection_engine import cli
    assert cli.main(["check-api"]) == cli.EXIT_OK


def test_live_inspection_of_authorised_image():
    image = os.getenv("PANELSIGHT_LIVE_IMAGE")
    if not image:
        pytest.skip("set PANELSIGHT_LIVE_IMAGE to an authorised test image")
    from inspection_engine import InspectionEngine, load_settings
    res = InspectionEngine(load_settings()).inspect_sync(Path(image))
    assert res.perception.status.value in {"COMPLETE", "NEEDS_REVIEW"}, res.perception.error


def synthetic_batch():
    import io
    from PIL import Image, ImageDraw
    images = []
    for index in range(2):
        image = Image.new("RGB", (900, 600), "#d9dce0")
        draw = ImageDraw.Draw(image)
        draw.rectangle((250, 150, 650, 450), fill="#858a91", outline="#30343a", width=4)
        draw.rectangle((385, 270, 515, 320), fill="white", outline="black", width=2)
        draw.text((405, 285), f"F20{index + 1}", fill="black")
        for y in (35, 480):
            for x in (300, 415, 535):
                draw.rectangle((x, y, x + 60, y + 85), fill="white", outline="#30343a", width=3)
                draw.text((x + 5, y + 25), f"{index + 1}-{x // 10}", fill="black")
        stream = io.BytesIO()
        image.save(stream, "PNG")
        images.append(stream.getvalue())
    return images


@pytest.mark.skipif(os.getenv("PANELSIGHT_LIVE_MULTI_IMAGE") != "1", reason="live multi-image test is opt-in")
def test_live_hierarchical_multi_image_smoke():
    import hashlib
    from inspection_engine import AdvancedInspectionEngine, AdvancedInspectionOptions, load_settings

    images = synthetic_batch()
    cfg = load_settings()
    cfg.require_api_key()
    results = AdvancedInspectionEngine(cfg).inspect_batch_sync(
        images, AdvancedInspectionOptions(name="synthetic.png", annotate=False))
    assert len(results) == len(images)
    for source, result in zip(images, results):
        assert result.status.value in {"COMPLETE", "NEEDS_REVIEW"}, (
            result.perception.error.code if result.perception.error else result.status.value)
        assert result.perception.image.sha256 == hashlib.sha256(source).hexdigest()
        assert result.perception.metrics.api_requests >= 1
