"""Shared offline fixtures. No real ABBY key or network is used."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from inspection_engine.abby_client import AbbyResponse, TokenUsage
from inspection_engine.config import Settings
from inspection_engine.coordinates import pixels_to_ai

FIXTURES = Path(__file__).parent / "fixtures"
TEST_KEY = "unit-test-secret-key-0123456789"

# Synthetic device layout in pixels [x0, y0, x1, y1] for a 900x600 (landscape) image.
SYN_W, SYN_H = 900, 600
# x values are multiples of 9 and y values multiples of 3 so integer 0-1000 model
# coordinates represent the pixel boxes exactly (900 px -> 1000 units, 600 px -> 1000 units).
SYN_DEVICE = [252, 150, 648, 450]
SYN_DEVICE_ID = [378, 270, 522, 321]
SYN_UPPER = {"-BAR1-L1": [297, 30, 360, 120], "-BAR1-L2": [414, 30, 477, 120], "-BAR1-L3": [540, 30, 603, 120]}
SYN_LOWER = {"-BAR1-11": [297, 480, 360, 570], "-BAR1-12": [414, 480, 477, 570]}


def make_synthetic_image(width: int = SYN_W, height: int = SYN_H) -> np.ndarray:
    """RGB synthetic device image with known boxes (scaled if size differs)."""
    sx, sy = width / SYN_W, height / SYN_H

    def s(b):
        return [round(b[0] * sx), round(b[1] * sy), round(b[2] * sx), round(b[3] * sy)]

    img = np.full((height, width, 3), 235, np.uint8)
    d = s(SYN_DEVICE)
    cv2.rectangle(img, (d[0], d[1]), (d[2] - 1, d[3] - 1), (120, 120, 130), -1)
    i = s(SYN_DEVICE_ID)
    cv2.rectangle(img, (i[0], i[1]), (i[2] - 1, i[3] - 1), (255, 255, 255), -1)
    cv2.putText(img, "BAR1", (i[0] + 10, i[3] - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.9 * min(sx, sy), (0, 0, 0), 2)
    for label, box in list(SYN_UPPER.items()) + list(SYN_LOWER.items()):
        b = s(box)
        cv2.rectangle(img, (b[0], b[1]), (b[2] - 1, b[3] - 1), (250, 250, 250), -1)
        cv2.putText(img, label[-2:], (b[0] + 5, (b[1] + b[3]) // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.6 * min(sx, sy), (0, 0, 0), 2)
    return img


def synthetic_response(width: int = SYN_W, height: int = SYN_H, **overrides: Any) -> dict:
    """Model response whose normalized boxes exactly describe the synthetic layout."""
    def ai(b):
        return [round(v) for v in pixels_to_ai(b, SYN_W, SYN_H)]

    data = {
        "device": {"name": "VMR", "id": "BAR1", "box": ai(SYN_DEVICE), "id_box": ai(SYN_DEVICE_ID), "status": "ok"},
        # deliberately unsorted to test spatial sorting
        "upper": [{"id": k, "box": ai(v), "status": "ok"} for k, v in reversed(list(SYN_UPPER.items()))],
        "lower": [{"id": k, "box": ai(v), "status": "ok"} for k, v in SYN_LOWER.items()],
        "unassigned": [],
        "rows": {"upper": "present", "lower": "present"},
        "devices": 1,
        "issues": [],
    }
    data.update(overrides)
    return data


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(api_key=TEST_KEY, output_dir=tmp_path / "output")


@pytest.fixture
def synthetic_png(tmp_path) -> Path:
    path = tmp_path / "synthetic_device.png"
    cv2.imwrite(str(path), cv2.cvtColor(make_synthetic_image(), cv2.COLOR_RGB2BGR))
    return path


def make_response(text: str, *, usage: TokenUsage | None = None, finish: str = "stop", truncated: bool = False,
                  attempts: int = 1, retries: int = 0) -> AbbyResponse:
    return AbbyResponse(text=text, finish_reason=finish, truncated=truncated,
                        usage=usage or TokenUsage(input_tokens=1000, output_tokens=200, total_tokens=1200),
                        latency_s=0.01, attempts=attempts, retries=retries, json_mode_used=True, status_code=200)


class FakeClient:
    """Scripted stand-in for AbbyClient.complete (dependency injection)."""

    def __init__(self, primary: Any, verify: Any = None) -> None:
        self.primary = primary
        self.verify = verify
        self.calls: list[dict] = []

    async def complete(self, *, system, text, images=(), max_tokens=None, json_schema=None, deadline=None):
        self.calls.append({"system": system, "text": text, "images": list(images), "max_tokens": max_tokens})
        is_verify = "red rectangle" in text
        script = self.verify if is_verify else self.primary
        if callable(script) and not isinstance(script, (str, dict)):
            script = script(images[0].filename if images else "")
        if isinstance(script, Exception):
            raise script
        if isinstance(script, dict):
            script = json.dumps(script)
        if isinstance(script, AbbyResponse):
            return script
        return make_response(script)
