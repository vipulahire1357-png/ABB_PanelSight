"""Deterministic SIMULATED provider for demonstration, offline execution and testing.

It reads a `<image>.truth.json` sidecar (shipped with the synthetic sample images) and returns
what is printed there for each marked candidate. It does NOT perform OCR on real images: without a
sidecar every mark is reported UNREADABLE. Results are always flagged simulated and can never
authorize a production release.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any, Optional

from ..imaging.coordinates import iou, px_to_norm1000
from .base import (AuthenticationError, ProviderResponse, ProviderTimeout, RateLimitError, TransientProviderError,
                   Usage, VisionProvider, VisionRequest)
from .capabilities import ProviderCapabilities

KIND_FOR_ROI = {"device": "device", "device_id": "device_id_label"}


class MockVisionProvider(VisionProvider):
    name = "mock"
    simulated = True

    def __init__(self, settings, scenario: Optional[str] = None, latency_s: Optional[float] = None):
        self.s = settings
        self.scenario = scenario or settings.mock_scenario
        self.latency_s = settings.mock_latency_s if latency_s is None else latency_s
        self._truth: dict[str, Optional[dict]] = {}
        self.calls: dict[str, int] = {}
        self.max_in_flight = 0
        self._in_flight = 0

    @property
    def model(self) -> str:
        return "mock-simulated-v1"

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(server_side_schema=False, json_mode=True, explicit_cache=False,
                                    implicit_cache_reporting=False, thinking_control=False,
                                    external_processing=False, simulated=True)

    def _load_truth(self, source_path: str) -> Optional[dict]:
        if source_path not in self._truth:
            p = Path(source_path)
            side = p.with_name(p.stem + ".truth.json")
            data = None
            if side.is_file():
                data = json.loads(side.read_text(encoding="utf-8"))
                if not data.get("simulated_ground_truth"):
                    data = None
            if data is None and p.is_file():
                digest = hashlib.sha256(p.read_bytes()).digest()
                sample_root = Path(__file__).resolve().parents[2] / "sample_images"
                for sample in sample_root.glob("*.png"):
                    if hashlib.sha256(sample.read_bytes()).digest() == digest:
                        sample_sidecar = sample.with_suffix(".truth.json")
                        if sample_sidecar.is_file():
                            candidate = json.loads(sample_sidecar.read_text(encoding="utf-8"))
                            if candidate.get("simulated_ground_truth"):
                                data = candidate
                        break
            self._truth[source_path] = data
        return self._truth[source_path]

    def _observe(self, req: VisionRequest) -> dict:
        truth = self._load_truth(req.image_source_path)
        default_want = None if req.roi_type == "full_image" else KIND_FOR_ROI.get(req.roi_type, "ferrule")
        obs = []
        for m in req.expected_marks:
            want = req.candidate_kinds.get(m, default_want)
            box = req.mark_boxes_orig.get(m)
            best, best_iou = None, 0.0
            for item in (truth or {}).get("items", []):
                if want is not None and item["kind"] != want:
                    continue
                v = iou(box, item["bbox"]) if box else 0.0
                if v > best_iou:
                    best, best_iou = item, v
            if truth is None:
                obs.append({"mark": m, "status": "UNREADABLE", "detected_label": None, "terminal_label": None,
                            "orientation": "UNKNOWN", "issue": "OTHER"})
            elif best is None or best_iou < 0.3:
                obs.append({"mark": m, "status": "NOT_A_FERRULE" if want in ("ferrule", None) else "NOT_VISIBLE",
                            "detected_label": None, "terminal_label": None, "orientation": "UNKNOWN", "issue": None})
            elif not best.get("readable", True) or self.scenario == "all_unreadable":
                obs.append({"mark": m, "status": "UNREADABLE", "detected_label": None,
                            "terminal_label": best.get("terminal_label"), "orientation": "UNKNOWN",
                            "issue": best.get("issue") or "OTHER"})
            else:
                obs.append({"mark": m, "status": "READABLE", "detected_label": best["text"],
                            "terminal_label": best.get("terminal_label"),
                            "orientation": best.get("orientation", "UPRIGHT"), "issue": None})
        if self.scenario == "missing_mark" and obs:
            obs = obs[:-1]
        if self.scenario == "duplicate_mark" and obs:
            obs.append(dict(obs[0]))
        return {"observations": obs}

    def _propose(self, req: VisionRequest) -> dict:
        truth = self._load_truth(req.image_source_path) or {"items": []}
        x0, y0, x1, y1 = req.crop_bbox_orig
        w, h = x1 - x0, y1 - y0
        dets = []
        for item in truth.get("items", []):
            b = item["bbox"]
            if b[0] >= x0 and b[1] >= y0 and b[2] <= x1 and b[3] <= y1:
                local = [b[0] - x0, b[1] - y0, b[2] - x0, b[3] - y0]
                dets.append({"k": item["kind"], "i": item.get("text", "") if item.get("readable", True) else "",
                             "b": px_to_norm1000(local, w, h, "yx")})
        return {"detections": dets}

    async def generate(self, request: VisionRequest, cache_handle: Any = None) -> ProviderResponse:
        n = self.calls.get(request.crop_id, 0) + 1
        self.calls[request.crop_id] = n
        self._in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self._in_flight)
        try:
            if self.latency_s:
                await asyncio.sleep(self.latency_s)
            sc = self.scenario
            if sc == "timeout":
                raise ProviderTimeout("simulated timeout")
            if sc == "server_error":
                raise TransientProviderError("HTTP 503: simulated server error")
            if sc == "auth_error":
                raise AuthenticationError("HTTP 401: simulated invalid credentials")
            if sc == "rate_limit_then_ok" and n == 1:
                raise RateLimitError("HTTP 429: simulated rate limit", retry_after=0.01)
            if sc == "invalid_response":
                return ProviderResponse(text='{"observations": [{"mark": 1, "status": "READ', usage=Usage(),
                                        model=self.model, simulated=True)
            body = self._propose(request) if request.kind == "propose" else self._observe(request)
            return ProviderResponse(text=json.dumps(body), usage=Usage(), model=self.model, simulated=True)
        finally:
            self._in_flight -= 1
