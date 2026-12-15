"""Live ABBY integration tests. Opt-in only:

    $env:PANELSIGHT_LIVE_TESTS="1"; python -m pytest tests/integration -q

They use only a synthetic, non-confidential image (plus optional images in
PANELSIGHT_LIVE_IMAGE that you are authorised to upload).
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
