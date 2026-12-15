import asyncio
import io
import json

import numpy as np
from PIL import Image

from inspection_engine.config import Settings
from inspection_engine.exceptions import AbbyServerError
from inspection_engine.schemas import Observation, PerceptionResult, ProcessingStatus, Provenance, ProviderInfo, VerificationResponse
from inspection_engine.sorting import sort_and_number
from inspection_engine.validation import apply_extraction, assess, build_extraction
from inspection_engine.verification import make_crop, merge_verification, select_candidates, verify_observations

from .conftest import SYN_H, SYN_W, FakeClient, make_synthetic_image, synthetic_response


def obs(text, status):
    return Observation(obs_id="U01", kind="ferrule", row="upper", text=text, status=status, box_px=[0, 0, 10, 10],
                       provenance=Provenance(primary_text=text, primary_status=status))


def test_merge_rules():
    o = obs(None, "unreadable")
    assert merge_verification(o, VerificationResponse(id="-K1-2", status="ok")).outcome == "resolved"
    assert o.text == "-K1-2" and o.status == "ok" and o.provenance.primary_text is None

    o = obs("-K1-2", "ambiguous")
    assert merge_verification(o, VerificationResponse(id="-K1-2", status="ok")).outcome == "confirmed"
    assert o.status == "ok"

    o = obs("-K1-2", "ambiguous")
    rec = merge_verification(o, VerificationResponse(id="-K1-Z", status="ok"))
    assert rec.outcome == "conflict" and o.status == "ambiguous" and o.text == "-K1-2"
    assert o.candidates == ["-K1-2", "-K1-Z"]

    o = obs(None, "unreadable")
    assert merge_verification(o, VerificationResponse(id=None, status="unreadable")).outcome == "unresolved"
    assert o.status == "unreadable" and o.text is None

    o = obs(None, "unreadable")
    rec = merge_verification(o, None, error="boom")
    assert rec.outcome == "failed" and o.text is None


def test_crop_contains_box_and_marker():
    rgb = make_synthetic_image()
    data, crop_box = make_crop(rgb, [300, 30, 360, 120], padding=0.5, upscale_to=512, max_side=2048)
    x0, y0, x1, y1 = crop_box
    assert x0 <= 300 and y0 <= 30 and x1 >= 360 and y1 >= 120
    img = Image.open(io.BytesIO(data))
    assert max(img.size) >= 400  # upscaled small crop


def build(data):
    s = Settings(api_key="k" * 12)
    r = PerceptionResult(inspection_id="i", timestamp="t", status=ProcessingStatus.ERROR,
                         provider=ProviderInfo(model="m", endpoint_path="/p", prompt_version="v"))
    apply_extraction(r, build_extraction(data, SYN_W, SYN_H, s))
    sort_and_number(r)
    return r, s


def unreadable_data():
    data = synthetic_response()
    for item in data["lower"]:
        item.update(id=None, status="unreadable")
    data["upper"][0].update(status="ambiguous")  # rightmost upper = U03
    data["upper"].append({"id": None, "box": None, "status": "unreadable"})  # no box -> skipped
    return data


def test_verification_end_to_end_and_partial_failure():
    r, s = build(unreadable_data())

    def script(filename):
        if filename == "L01.jpg":
            return {"id": "-BAR1-11", "status": "ok"}
        if filename == "L02.jpg":
            return AbbyServerError("down")
        if filename == "U03.jpg":
            return {"id": "-BAR1-L8", "status": "ok"}  # conflicts with primary -BAR1-L3
        return {"id": None, "status": "unreadable"}

    client = FakeClient(primary=None, verify=script)
    outcomes = asyncio.run(verify_observations(r, make_synthetic_image(), client, s))
    assess(r, s)
    assert len(outcomes) == 3 and len(client.calls) == 3
    l1, l2 = r.lower
    assert l1.text == "-BAR1-11" and l1.status == "ok" and l1.provenance.verification.outcome == "resolved"
    assert l2.text is None and l2.provenance.verification.outcome == "failed"
    u3 = [o for o in r.upper if o.obs_id == "U03"][0]
    assert u3.status == "ambiguous" and u3.provenance.verification.outcome == "conflict"
    assert "verification_conflict" in u3.issues
    nobox = [o for o in r.upper if o.box_px is None][0]
    assert nobox.provenance.verification.outcome == "skipped"
    v = r.verification
    assert (v.resolved, v.failed, v.conflicts, v.skipped, v.calls) == (1, 1, 1, 1, 3)
    assert r.status == ProcessingStatus.NEEDS_REVIEW


def test_call_limit_respected():
    r, _ = build(unreadable_data())
    s = Settings(api_key="k" * 12, verify_max_calls=1)
    client = FakeClient(primary=None, verify={"id": "X", "status": "ok"})
    asyncio.run(verify_observations(r, make_synthetic_image(), client, s))
    assert len(client.calls) == 1 and r.verification.skipped == 3


def test_no_candidates_no_calls():
    r, s = build(synthetic_response())
    client = FakeClient(primary=None, verify={"id": "X", "status": "ok"})
    assert asyncio.run(verify_observations(r, make_synthetic_image(), client, s)) == []
    assert client.calls == []


def test_invalid_verification_json_is_failure():
    r, s = build(unreadable_data())
    client = FakeClient(primary=None, verify="not json")
    asyncio.run(verify_observations(r, make_synthetic_image(), client, s))
    assert r.verification.failed == 3 and all(o.text is None for o in r.lower)


def test_selection_order_deterministic():
    r, _ = build(unreadable_data())
    croppable, no_box = select_candidates(r)
    assert [o.obs_id for o in croppable] == ["U03", "L01", "L02"] and len(no_box) == 1
