import asyncio
import json

import numpy as np
import pytest
from PIL import Image

from inspection_engine.abby_client import TokenUsage
from inspection_engine.config import Settings
from inspection_engine.engine import InspectionEngine, InspectionOptions
from inspection_engine.exceptions import AbbyAuthError
from inspection_engine.schemas import ProcessingStatus

from .conftest import SYN_LOWER, SYN_UPPER, FakeClient, make_response, make_synthetic_image, synthetic_response


def test_full_pipeline_complete(settings, synthetic_png):
    client = FakeClient(primary=synthetic_response())
    res = InspectionEngine(settings, client=client).inspect_sync(synthetic_png)
    p = res.perception
    assert p.status == ProcessingStatus.COMPLETE, p.issues
    assert p.device.name is None and p.device_id.text == "BAR1"
    assert [o.text for o in p.upper] == list(SYN_UPPER) and [o.text for o in p.lower] == list(SYN_LOWER)
    assert [o.box_px for o in p.upper] == list(SYN_UPPER.values())
    assert p.image.original_width == 900 and p.image.sent_width == 900 and len(p.image.sha256) == 64
    assert res.annotated_bgr is not None and res.annotated_bgr.shape == (600, 900, 3)
    m = p.metrics
    assert m.api_requests == 1 and m.input_tokens == 1000 and m.token_usage_source == "provider_reported"
    assert m.total_s > 0 and m.preprocess_s is not None and m.annotation_s is not None
    # exactly one request with exactly one image and no golden reference
    assert len(client.calls) == 1 and len(client.calls[0]["images"]) == 1
    assert client.calls[0]["images"][0].mime_type == "image/jpeg"


def test_device_name_comes_from_operator(settings, synthetic_png):
    result = InspectionEngine(settings, client=FakeClient(primary=synthetic_response())).inspect_sync(
        synthetic_png, InspectionOptions(device_name="Fuse"))
    assert result.perception.device.name == "Fuse"


def test_resized_image_coordinates_map_to_original():
    s = Settings(api_key="k" * 12, max_long_side=450)
    rgb = make_synthetic_image()
    res = InspectionEngine(s, client=FakeClient(primary=synthetic_response())).inspect_sync(
        rgb, InspectionOptions(color_space="RGB", name="arr"))
    p = res.perception
    assert (p.image.sent_width, p.image.sent_height) == (450, 300)
    assert [o.box_px for o in p.upper] == list(SYN_UPPER.values())  # original pixel coordinates


def test_portrait_input():
    rgb = np.ascontiguousarray(np.rot90(make_synthetic_image()))  # 600x900 portrait
    data = {"device": {"name": "D", "id": "X1", "box": [100, 100, 900, 900], "id_box": [450, 400, 550, 600], "status": "ok"},
            "upper": [{"id": "-X1-1", "box": [0, 100, 50, 300], "status": "ok"}],
            "lower": [{"id": "-X1-2", "box": [950, 700, 1000, 900], "status": "ok"}],
            "unassigned": [], "rows": {"upper": "present", "lower": "present"}, "devices": 1, "issues": []}
    res = InspectionEngine(Settings(api_key="k" * 12), client=FakeClient(primary=data)).inspect_sync(
        rgb, InspectionOptions(color_space="RGB"))
    p = res.perception
    assert (p.image.original_width, p.image.original_height) == (600, 900)
    assert p.upper[0].box_px == [60, 0, 180, 45] and p.lower[0].box_px == [420, 855, 540, 900]


def test_malformed_json_is_error(settings, synthetic_png):
    res = InspectionEngine(settings, client=FakeClient(primary="I cannot help")).inspect_sync(synthetic_png)
    assert res.status == ProcessingStatus.ERROR and res.perception.error.code == "response_parse_error"
    assert res.perception.metrics.api_requests == 1


def test_truncated_response_is_error(settings, synthetic_png):
    trunc = make_response('{"device": {"name": "VM', finish="length", truncated=True)
    res = InspectionEngine(settings, client=FakeClient(primary=trunc)).inspect_sync(synthetic_png)
    assert res.status == ProcessingStatus.ERROR and "truncated" in res.perception.error.message


def test_truncated_but_parseable_needs_review(settings, synthetic_png):
    trunc = make_response(json.dumps(synthetic_response()), finish="length", truncated=True)
    res = InspectionEngine(settings, client=FakeClient(primary=trunc)).inspect_sync(synthetic_png)
    assert res.status == ProcessingStatus.NEEDS_REVIEW
    assert "response_truncated" in {i.code for i in res.perception.issues}


def test_auth_error_result(settings, synthetic_png):
    err = AbbyAuthError("HTTP 401: rejected", status=401)
    err.attempts = 1
    res = InspectionEngine(settings, client=FakeClient(primary=err)).inspect_sync(synthetic_png)
    p = res.perception
    assert p.status == ProcessingStatus.ERROR and p.error.code == "abby_auth_error"
    assert p.metrics.api_requests == 1 and p.metrics.token_usage_source == "unavailable"
    assert res.original_rgb is not None


def test_invalid_image_error_without_api_call(settings, tmp_path):
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"corrupt")
    client = FakeClient(primary=synthetic_response())
    res = InspectionEngine(settings, client=client).inspect_sync(bad)
    assert res.status == ProcessingStatus.ERROR and res.perception.error.code == "image_invalid"
    assert client.calls == []


def test_verify_option_runs_targeted_verification(settings, synthetic_png):
    data = synthetic_response()
    data["lower"][1].update(id=None, status="unreadable")
    client = FakeClient(primary=data, verify={"id": "-BAR1-12", "status": "ok"})
    res = InspectionEngine(settings, client=client).inspect_sync(synthetic_png, InspectionOptions(verify=True))
    p = res.perception
    assert p.lower[1].text == "-BAR1-12" and p.lower[1].provenance.primary_text is None
    assert p.status == ProcessingStatus.COMPLETE, p.issues
    assert p.metrics.api_requests == 2 and p.metrics.verification_calls == 1 and p.metrics.input_tokens == 2000
    assert p.provider.verify_prompt_version == "verify.v1"


def test_verify_disabled_by_default(settings, synthetic_png):
    data = synthetic_response()
    data["lower"][1].update(id=None, status="unreadable")
    client = FakeClient(primary=data, verify={"id": "-BAR1-12", "status": "ok"})
    res = InspectionEngine(settings, client=client).inspect_sync(synthetic_png)
    assert len(client.calls) == 1 and res.status == ProcessingStatus.NEEDS_REVIEW


def test_input_types(settings, synthetic_png):
    engine = InspectionEngine(settings, client=FakeClient(primary=synthetic_response()))
    for src, opt in [(synthetic_png.read_bytes(), InspectionOptions()),
                     (Image.open(synthetic_png), InspectionOptions()),
                     (str(synthetic_png), InspectionOptions())]:
        assert engine.inspect_sync(src, opt).status == ProcessingStatus.COMPLETE


def test_sync_wrapper_refuses_running_loop(settings, synthetic_png):
    engine = InspectionEngine(settings, client=FakeClient(primary=synthetic_response()))

    async def inner():
        with pytest.raises(RuntimeError):
            engine.inspect_sync(synthetic_png)
        return await engine.inspect(synthetic_png)
    assert asyncio.run(inner()).status == ProcessingStatus.COMPLETE


def test_batch_concurrency_bounded(synthetic_png):
    s = Settings(api_key="k" * 12, max_concurrency=2)
    state = {"cur": 0, "max": 0}

    class SlowClient(FakeClient):
        async def complete(self, **kw):
            state["cur"] += 1
            state["max"] = max(state["max"], state["cur"])
            await asyncio.sleep(0.02)
            state["cur"] -= 1
            return await super().complete(**kw)

    engine = InspectionEngine(s, client=SlowClient(primary=synthetic_response()))
    seen = []
    results = engine.inspect_batch_sync([synthetic_png] * 6, on_result=lambda i, r: seen.append(i))
    assert len(results) == 6 and sorted(seen) == list(range(6)) and state["max"] <= 2
    assert all(r.status == ProcessingStatus.COMPLETE for r in results)


def test_unreported_usage_is_null(settings, synthetic_png):
    resp = make_response(json.dumps(synthetic_response()), usage=TokenUsage())
    res = InspectionEngine(settings, client=FakeClient(primary=resp)).inspect_sync(synthetic_png)
    m = res.perception.metrics
    assert m.input_tokens is None and m.token_usage_source == "unavailable"


def test_engine_import_does_not_need_key(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ABBY_API_KEY", raising=False)
    engine = InspectionEngine(Settings())
    assert engine.settings.model == "gemini-3.8-flash"
