"""Offline tests for hierarchical perception. No ABBY credentials or network."""
import asyncio
import json

import httpx
import numpy as np
import pytest
from pydantic import ValidationError

from inspection_engine import (
    AdvancedInspectionEngine, AdvancedInspectionOptions, InspectionEngine, InspectionOptions, PerceptionResult, PerceptionV2,
    ProcessingStatus, Settings,
)
from inspection_engine.annotation import annotate_v2
from inspection_engine.abby_client import AbbyClient
from inspection_engine.exceptions import AbbyAuthError
from inspection_engine.prompts import (
    EXTRACT_PROMPT, HIERARCHICAL_PROMPT_VERSION, SYSTEM_PROMPT, hierarchical_json_schema, hierarchical_prompt,
)
from inspection_engine.v2_schemas import IssueCode as C
from inspection_engine.v2_labels import label_assessment
from .conftest import TEST_KEY, FakeClient, make_response, make_synthetic_image, synthetic_response


def label(text="X1", box=None, **updates):
    data = {"text": text, "box": box or [450, 150, 500, 250], "status": "ok", "candidates": [],
            "visibility": "present", "area": "visible", "absence_evidence": False}
    data.update(updates)
    return data


def absent(**updates):
    data = {"text": None, "box": None, "status": "unavailable", "candidates": [],
            "visibility": "absent", "area": "visible", "absence_evidence": True}
    data.update(updates)
    return data


def ferrule(text="-X1-1", box=None, **updates):
    data = {"text": text, "box": box or [100, 150, 200, 250], "status": "ok", "candidates": []}
    data.update(updates)
    return data


def device(text="X1", x=100, type="terminal_block", **updates):
    data = {
        "type": type, "box": [300, x, 700, x + 200], "fraction": 1.0, "visibility": "visible",
        "boundary": "clear", "boundary_evidence": {"terminal_block": "separator_or_marker",
                                                    "mcb": "integrated_poles",
                                                    "fuse": "independent_holder"}.get(type, "uncertain"),
        "label": label(text, [450, x + 50, 500, x + 150]),
        "upper": [ferrule(box=[100, x + 50, 200, x + 150])],
        "lower": [ferrule("-X1-2", [800, x + 50, 900, x + 150])],
        "unassigned": [], "rows": {"upper": "present", "lower": "present"},
    }
    data.update(updates)
    return data


def response(*devices, **updates):
    data = {"devices": list(devices), "unassigned": [], "issues": []}
    data.update(updates)
    return data


def run(data, options=None, settings=None):
    client = FakeClient(primary=data)
    engine = AdvancedInspectionEngine(settings or Settings(), client=client)
    result = engine.inspect_sync(make_synthetic_image(), options or AdvancedInspectionOptions(color_space="RGB"))
    return result, client


def codes(result):
    return {i.code for i in result.perception.issues}


@pytest.mark.parametrize("strict", [False, True])
def test_advanced_http_payload_uses_versioned_hierarchical_prompt(strict):
    requests = []
    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"model": "gemini-3.8-flash", "choices": [{
            "message": {"content": json.dumps(response(device("F201", type="fuse"),
                                                       device("F202", 400, type="fuse")))},
            "finish_reason": "stop"}]})

    async def inspect():
        settings = Settings(api_key=TEST_KEY, strict_schema=strict)
        async with AbbyClient(settings, transport=httpx.MockTransport(handler)) as client:
            engine = AdvancedInspectionEngine(settings, client=client)
            return await engine.inspect(make_synthetic_image(), AdvancedInspectionOptions(
                profile="fuse", visibility_threshold=.83, color_space="RGB"))

    result = asyncio.run(inspect())
    assert result.perception.device_count == 2 and len(requests) == 1
    body = requests[0]
    assert body["model"] == "gemini-3.8-flash"
    assert body["messages"][0] == {"role": "system", "content": SYSTEM_PROMPT}
    content = body["messages"][1]["content"]
    assert content[0]["text"] == hierarchical_prompt("fuse", .83) != EXTRACT_PROMPT
    assert "Device visibility threshold: 83%" in content[0]["text"] and content[1]["type"] == "file"
    assert result.perception.provider.prompt_version == HIERARCHICAL_PROMPT_VERSION == "hierarchical.v4"
    if strict:
        schema = body["response_format"]["json_schema"]["schema"]
        assert schema == hierarchical_json_schema() and schema["required"] == ["devices", "unassigned", "issues"]
    else:
        assert body["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize("threshold", [-.1, 1.1, float("nan"), True])
def test_hierarchical_prompt_rejects_invalid_visibility_threshold(threshold):
    with pytest.raises(ValueError):
        hierarchical_prompt(visibility_threshold=threshold)


def test_single_mcb_one_primary_request_and_no_verification():
    result, client = run(response(device("FCM10", type="mcb")),
                         AdvancedInspectionOptions(profile="mcb", registered_device_name="Breaker", color_space="RGB"))
    p = result.perception
    assert p.status == ProcessingStatus.COMPLETE
    assert p.schema_version == "panelsight.perception.v2" and p.device_count == 1
    assert p.devices[0].device_type == "mcb" and p.devices[0].registered_device_name == "Breaker"
    assert p.devices[0].device_id.text == "FCM10"
    assert len(client.calls) == 1 and len(client.calls[0]["images"]) == 1
    assert p.metrics.api_requests == 1 and p.metrics.verification_calls == 0
    assert p.provider.prompt_version == HIERARCHICAL_PROMPT_VERSION
    assert "Inspection profile: mcb" in client.calls[0]["text"]
    assert "Breaker" not in client.calls[0]["text"]
    assert p.metrics.input_tokens == 1000 and p.metrics.primary_api_s == .01
    assert PerceptionV2.model_validate_json(p.model_dump_json()) == p


def test_terminal_groups_and_independent_fuse_holders():
    groups = [device("X1", 50), device("X2", 350), device("X9", 650)]
    groups[2]["upper"] = [ferrule(f"-X9-{i}", [100, 650 + i * 20, 200, 665 + i * 20]) for i in range(1, 7)]
    groups[2]["lower"] = [ferrule(f"-X9-{i}", [800, 650 + i * 20, 900, 665 + i * 20]) for i in range(1, 7)]
    r, client = run(response(*reversed(groups)))
    assert r.perception.device_count == 3 and len(client.calls) == 1
    assert [d.device_id.text for d in r.perception.devices] == ["X1", "X2", "X9"]
    assert len(r.perception.devices[2].upper) == len(r.perception.devices[2].lower) == 6
    fuses = [device(f"F20{i}", 20 + i * 195, type="fuse",
                    box=[300, 20 + i * 195, 700, 170 + i * 195],
                    label=label(f"F20{i}", [450, 40 + i * 195, 500, 140 + i * 195]))
             for i in range(5)]
    r, _ = run(response(*fuses))
    assert r.perception.device_count == 5
    assert all(d.device_type == "fuse" for d in r.perception.devices)


def test_integrated_multipole_and_profile_cannot_override_evidence():
    r, _ = run(response(device("FCM10", type="mcb")),
               AdvancedInspectionOptions(profile="fuse", color_space="RGB"))
    assert r.perception.device_count == 1 and r.perception.devices[0].device_type == "mcb"
    r, _ = run(response(device(type="fuse", boundary_evidence="integrated_poles")))
    assert C.AMBIGUOUS_DEVICE_BOUNDARY in codes(r)


@pytest.mark.parametrize("fraction,detected", [(0.76, True), (0.75, True), (0.749, False), (0.3, False)])
def test_unlabeled_visibility_boundary(fraction, detected):
    r, _ = run(response(device(label=absent(), fraction=fraction, visibility="partial")))
    assert r.perception.device_count == int(detected)
    assert len(r.perception.partial_devices) == int(not detected)
    assert {C.NO_LABEL, C.PARTIAL_DEVICE} <= codes(r)
    d = (r.perception.devices or r.perception.partial_devices)[0]
    assert label_assessment(d, partial=not detected) == ("missing" if detected else "review")


def test_partial_readable_and_uncertain_visibility():
    r, _ = run(response(device(fraction=.2, visibility="partial")))
    assert r.perception.device_count == 1 and C.PARTIAL_DEVICE in codes(r)
    r, _ = run(response(device(label=absent(), fraction=None, visibility="uncertain")))
    assert r.perception.device_count == 1 and C.UNCERTAIN_VISIBILITY in codes(r)
    assert r.perception.devices[0].visibility.calibrated is False
    r, _ = run(response(device(label=absent(), fraction=.2, visibility="uncertain")))
    assert r.perception.device_count == 1 and C.UNCERTAIN_VISIBILITY in codes(r)


def test_unreadable_occluded_and_absence_evidence():
    unreadable = label(None, status="unreadable")
    r, _ = run(response(device(label=unreadable)))
    assert r.perception.devices[0].device_id.text is None and C.UNREADABLE_LABEL in codes(r)
    r, _ = run(response(device(label=label(None, status="occluded", area="partial"))))
    assert C.LABEL_NOT_VISIBLE in codes(r) and C.NO_LABEL not in codes(r)
    r, _ = run(response(device(label=absent(area="partial", absence_evidence=False))))
    assert r.perception.devices[0].device_id.label_visibility == "uncertain"
    assert C.UNCERTAIN_LABEL in codes(r) and C.NO_LABEL not in codes(r)
    r, _ = run(response(device(label=unreadable, fraction=.5, visibility="partial")))
    assert r.perception.device_count == 1 and C.UNREADABLE_LABEL in codes(r)
    r, _ = run(response(device(label=label("X1", visibility="uncertain"), fraction=.5, visibility="partial")))
    assert r.perception.device_count == 1 and C.UNCERTAIN_LABEL in codes(r)


def test_ambiguous_boundary_duplicate_ids_and_repeated_ferrules():
    a = device("X1", 100, boundary="ambiguous")
    b = device("X1", 400)
    a["upper"] = [ferrule("-X2-1"), ferrule("-X2-1", [210, 150, 260, 250])]
    r, _ = run(response(b, a))
    assert {C.AMBIGUOUS_DEVICE_BOUNDARY, C.DUPLICATE_DEVICE_ID} <= codes(r)
    assert [d.device_id.text for d in r.perception.devices] == ["X1", "X1"]
    first = r.perception.devices[0]
    assert [o.text for o in first.upper] == ["-X2-1", "-X2-1"]
    assert all(o.parent_device_id == "D01" for o in first.upper)
    assert C.DUPLICATE_DETECTION not in codes(r)


def test_multiple_ferrules_unassigned_and_spatial_ids():
    a = device("X1", 100, upper=[ferrule("-X9-1", [100, 220, 180, 250]),
                                ferrule(None, [100, 150, 180, 180], status="unreadable")],
               unassigned=[ferrule("a-B/02", [730, 180, 780, 220])])
    glob = {**ferrule("zz", [10, 800, 50, 850]), "kind": "ferrule", "row": "upper"}
    r, _ = run(response(device("F1", 500), a, unassigned=[glob]))
    d = r.perception.devices[0]
    assert [(o.obs_id, o.text) for o in d.upper] == [("D01-U01", None), ("D01-U02", "-X9-1")]
    assert d.unassigned[0].obs_id == "D01-X01" and d.unassigned[0].parent_device_id == "D01"
    assert r.perception.unassigned[0].obs_id == "X01" and r.perception.unassigned[0].parent_device_id is None
    assert {C.UNASSIGNED, C.UNREADABLE_FERRULE} <= codes(r)
    ids = [d.obs_id for d in r.perception.devices] + [o.obs_id for o in r.perception.observations()]
    assert len(ids) == len(set(ids))
    again, _ = run(response(device("F1", 500), a, unassigned=[glob]))
    assert [o.obs_id for o in again.perception.observations()] == [o.obs_id for o in r.perception.observations()]


def test_exact_text_candidates_and_unassigned_device_label():
    a = device("=a-B_01/xx", label=label("=a-B_01/xx", status="ambiguous", candidates=["=a-B_01/xX"]))
    glob = {**label("Z-2"), "kind": "device_label", "row": "unassigned"}
    r, _ = run(response(a, unassigned=[glob]))
    assert r.perception.devices[0].device_id.text == "=a-B_01/xx"
    assert r.perception.devices[0].device_id.candidates == ["=a-B_01/xX"]
    assert r.perception.unassigned[0].kind == "device_label"


def test_invalid_geometry_and_malformed_items_do_not_destroy_valid_devices():
    bad = device("X2", 500, upper=[ferrule(box=[800, 10, 100, 20]), "garbage",
                                  ferrule(box=[0, 0, 1001, 100])])
    r, _ = run(response(device(), bad, "bad device"))
    assert r.status == ProcessingStatus.NEEDS_REVIEW and r.perception.device_count == 2
    assert len(r.perception.partial_devices) == 1
    assert {C.INVALID_BOX, C.MALFORMED_OBSERVATION} <= codes(r)
    assert all(o.box_px is None for o in r.perception.devices[1].upper)
    assert r.perception.raw_provider_evidence.parsed


def test_nonfinite_provider_coordinates_are_rejected_without_losing_other_records():
    raw = json.dumps(response(device(), device("X2", 500, upper=[ferrule(box=[1, 2, 3, 4])])))
    raw = raw.replace('"box": [1, 2, 3, 4]', '"box": [1, 2, 3, 1e999]')
    r, _ = run(make_response(raw))
    assert r.perception.device_count == 2 and C.INVALID_BOX in codes(r)
    assert r.perception.devices[1].upper[0].box_px is None
    PerceptionV2.model_validate(r.to_dict())


@pytest.mark.parametrize("text,truncated", [("not JSON", False), ('{"devices":[', True)])
def test_malformed_and_truncated_response(text, truncated):
    r, client = run(make_response(text, truncated=truncated))
    assert r.status == ProcessingStatus.ERROR and r.perception.error.code == "response_parse_error"
    assert r.perception.raw_provider_evidence.truncated == truncated
    assert r.perception.raw_provider_evidence.text == text and len(client.calls) == 1


def test_parseable_truncation_and_wrong_structure():
    r, _ = run(make_response(json.dumps(response(device())), truncated=True))
    assert r.status == ProcessingStatus.NEEDS_REVIEW and C.RESPONSE_TRUNCATED in codes(r)
    r, _ = run({"device": {}})
    assert r.status == ProcessingStatus.ERROR


def test_empty_crop_never_calls_provider():
    client = FakeClient(primary=response(device()))
    r = AdvancedInspectionEngine(Settings(), client=client).inspect_sync(
        np.zeros((100, 100, 3), dtype=np.uint8), AdvancedInspectionOptions(color_space="RGB"))
    assert r.status == ProcessingStatus.ERROR and r.perception.error.code == "image_invalid"
    assert not client.calls and r.perception.metrics.api_requests == 0


def test_threshold_configuration_and_validation():
    r, _ = run(response(device(label=absent(), fraction=.7, visibility="partial")),
               settings=Settings(device_visibility_threshold=.65))
    assert r.perception.device_count == 1 and r.perception.visibility_threshold == .65
    r, _ = run(response(device(label=absent(), fraction=.7, visibility="partial")),
               AdvancedInspectionOptions(color_space="RGB", visibility_threshold=.8))
    assert r.perception.device_count == 0
    for t in (-1, 1.1, float("nan")):
        with pytest.raises(ValueError):
            AdvancedInspectionOptions(visibility_threshold=t)


def test_row_conflict_overlap_and_implausible_association():
    a = device(upper=[ferrule(box=[850, 800, 900, 900])], lower=[ferrule(box=[100, 150, 200, 250])],
               rows={"upper": "empty", "lower": "present"})
    r, _ = run(response(a, device("X2", 100)))
    assert {C.ROW_CONFLICT, C.IMPLAUSIBLE_ASSOCIATION, C.AMBIGUOUS_DEVICE_BOUNDARY} <= codes(r)
    assert r.perception.devices[0].upper[0].association == "uncertain"
    assert r.perception.devices[0].upper[0].parent_device_id is None
    assert r.perception.devices[0].upper[0].candidate_parent_device_id == "D01"
    PerceptionV2.model_validate(r.to_dict())
    r, _ = run(response(device(unassigned=[ferrule(box=[100, 800, 200, 900])])))
    assert r.perception.devices[0].unassigned[0].association == "uncertain"


def test_annotation_is_multiple_and_preserves_original():
    rgb = make_synthetic_image()
    original = rgb.copy()
    r, _ = run(response(device(), device("X2", 500, label=absent(), fraction=.5, visibility="partial")))
    painted = annotate_v2(rgb, r.perception)
    assert np.array_equal(rgb, original) and not np.array_equal(painted, rgb[:, :, ::-1])
    assert painted.shape == rgb.shape and r.annotated_bgr is not None
    with pytest.raises(ValueError):
        annotate_v2(rgb[:100], r.perception)


def test_v1_is_unchanged_and_v2_contract_rejects_duplicate_ids():
    old = InspectionEngine(Settings(), client=FakeClient(primary=synthetic_response())).inspect_sync(
        make_synthetic_image(), InspectionOptions(color_space="RGB"))
    assert PerceptionResult.model_validate(old.to_dict()).schema_version == "panelsight.perception.v1"
    r, _ = run(response(device(), device("X2", 500)))
    data = r.to_dict()
    data["devices"][1]["obs_id"] = "D01"
    with pytest.raises(ValidationError):
        PerceptionV2.model_validate(data)


def test_v2_rejects_v1_options_before_calling_provider():
    client = FakeClient(primary=response(device()))
    engine = AdvancedInspectionEngine(Settings(), client=client)
    with pytest.raises(TypeError):
        engine.inspect_sync(make_synthetic_image(), InspectionOptions(verify=True))
    assert not client.calls


def test_mock_gateway_receives_one_request_per_image():
    payloads = []

    def gateway(request):
        payloads.append(json.loads(request.content))
        return httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps(response(device()))}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
        })

    async def inspect():
        settings = Settings(api_key="offline-test-key")
        async with AbbyClient(settings, transport=httpx.MockTransport(gateway)) as client:
            engine = AdvancedInspectionEngine(settings, client=client)
            return await engine.inspect_batch([make_synthetic_image()] * 2,
                                              AdvancedInspectionOptions(color_space="RGB", annotate=False))

    results = asyncio.run(inspect())
    assert len(payloads) == 2 and all(r.perception.metrics.api_requests == 1 for r in results)
    assert all(p["response_format"] == {"type": "json_object"} for p in payloads)
    assert all(len(p["messages"][1]["content"]) == 2 for p in payloads)
    assert all(p["messages"][1]["content"][1]["type"] == "file" for p in payloads)


def test_provider_failure_is_a_redacted_error():
    error = AbbyAuthError("rejected offline-test-key")
    error.attempts = 1
    r, client = run(error, settings=Settings(api_key="offline-test-key"))
    assert r.status == ProcessingStatus.ERROR and r.perception.metrics.api_requests == 1
    assert len(client.calls) == 1 and "offline-test-key" not in r.to_dict()["error"]["message"]


def test_prompt_schema_and_redaction():
    schema = hierarchical_json_schema()
    assert schema["required"] == ["devices", "unassigned", "issues"]
    assert schema["properties"]["devices"]["items"]["additionalProperties"] is False
    assert "physical connection" in hierarchical_prompt("auto")
    r, _ = run(response(device("secret-123456")), settings=Settings(api_key="secret-123456"))
    assert "secret-123456" not in r.perception.model_dump_json()
