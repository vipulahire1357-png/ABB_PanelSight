"""Exercise the Django queue through the real engine and ABBY HTTP client."""
import asyncio
import base64
import hashlib
import io
import json
import threading
import time
from collections import Counter
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import httpx
import numpy as np
import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import close_old_connections
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from inspection_engine import Settings, load_settings
from inspection_engine.abby_client import AbbyClient
from inspection_engine.image_processing import load_image, preprocess
from tests.auth_helpers import admin_client
from tests.test_advanced_perception import absent, device, ferrule, label, response
from webapp.models import GenerationDraft, GoldenReference, Project, ReferenceGroup
from webapp.services import admission, reference_groups
from webapp.services.inspections import validate_reference
from webapp.services.perception import regenerate_overlay
from webapp.services.storage import reference_file

pytestmark = pytest.mark.django_db(transaction=True)
CROP = {"x": 20, "y": 20, "width": 900, "height": 600}


def synthetic_image(seed):
    rng = np.random.default_rng(seed)
    pixels = rng.integers(30, 225, (640, 940, 3), dtype=np.uint8)
    stream = io.BytesIO()
    Image.fromarray(pixels).save(stream, "PNG")
    return stream.getvalue()


def sent_digest(source, cfg):
    with Image.open(io.BytesIO(source)) as image:
        crop = image.crop((20, 20, 920, 620))
        stream = io.BytesIO()
        crop.save(stream, "PNG", optimize=False)
    loaded = load_image(stream.getvalue(), settings=cfg, name="reference.png")
    return hashlib.sha256(preprocess(loaded, cfg).data).hexdigest()


class Transport:
    def __init__(self):
        self.lock = threading.Lock()
        self.calls = Counter()
        self.active = self.maximum = 0
        self.fail_once = set()
        self.labels = {}
        self.modes = {}
        self.payloads = {}
        self.hold = None
        self.started = threading.Event()

    async def handle(self, request):
        body = json.loads(request.content)
        assert request.method == "POST" and request.url.path.endswith("/chat/completions")
        assert body["model"] == load_settings().model
        parts = body["messages"][1]["content"]
        assert len(parts) == 2 and parts[1]["type"] == "file"
        image = base64.b64decode(parts[1]["url"], validate=True)
        key = hashlib.sha256(image).hexdigest()
        label = self.labels[key]  # Unknown or combined images fail the test.
        with self.lock:
            self.calls[key] += 1
            self.active += 1
            self.maximum = max(self.maximum, self.active)
            if self.active == 2:
                self.started.set()
            fail = key in self.fail_once and self.calls[key] == 1
        try:
            if self.hold is not None:
                assert await asyncio.to_thread(self.hold.wait, 15)
            await asyncio.sleep(.25)
            mode = self.modes.get(key)
            if mode == "auth":
                return httpx.Response(401, json={"error": {"message": "offline-transport-test-key rejected"}})
            if mode == "network":
                raise httpx.ConnectError("connection unavailable", request=request)
            if mode == "timeout":
                raise httpx.ReadTimeout("request timed out", request=request)
            if mode == "envelope":
                return httpx.Response(200, text="not JSON")
            if mode == "truncated":
                return httpx.Response(200, json={"choices": [
                    {"message": {"content": '{"devices":['}, "finish_reason": "length"}]})
            if mode == "json":
                return httpx.Response(200, json={"choices": [
                    {"message": {"content": "not JSON"}, "finish_reason": "stop"}]})
            if mode == "evidence":
                return httpx.Response(200, json={"choices": [
                    {"message": {"content": json.dumps(response())}, "finish_reason": "stop"}]})
            if fail:
                return httpx.Response(429, json={"error": {"message": "Rate limited"}})
            content = self.payloads.get(key)
            if content is None:
                content = response(device(label, type="mcb"))
                content["devices"][0]["upper"][0]["text"] = "-" + label + "-1"
                content["devices"][0]["lower"][0]["text"] = "-" + label + "-2"
            return httpx.Response(200, json={"model": body["model"], "choices": [
                {"message": {"content": json.dumps(content)}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}})
        finally:
            with self.lock:
                self.active -= 1


@pytest.fixture
def transport_env(tmp_path, monkeypatch):
    monkeypatch.setenv("ABBY_API_KEY", "offline-transport-test-key")
    monkeypatch.setenv("ABBY_MAX_CONCURRENCY", "2")
    monkeypatch.setenv("ABBY_MAX_RETRIES", "0")
    monkeypatch.setenv("ABBY_TOTAL_DEADLINE_S", "30")
    monkeypatch.setattr(admission, "_gate", None)
    monkeypatch.setattr(admission, "_limit", None)
    monkeypatch.setattr(reference_groups, "_executor", None)
    transport = Transport()
    monkeypatch.setattr("inspection_engine.engine.AbbyClient",
                        lambda cfg: AbbyClient(cfg, transport=httpx.MockTransport(transport.handle)))
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references",
                           PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG=None, PANELSIGHT_REQUIRE_WIRING_SIGNATURE=False):
        client = admin_client()
        client.get(reverse("webapp:setup"))
        project = Project.objects.create(name="Transport test")
        try:
            yield client, project, transport
        finally:
            reference_groups.wait_for_workers()
            if reference_groups._executor:
                reference_groups._executor.shutdown(wait=True)


def create_group(client, project):
    result = client.post(reverse("webapp:group_create"), {"project_id": str(project.pk), "panel_id": "Panel 01",
        "vertical_id": "Vertical 01", "admin_name": "Admin", "request_key": str(uuid4())})
    assert result.status_code == 200, result.content
    return result.json()["group_id"]


def prepare(client, group, transport, count):
    ids, keys = [], []
    for i in range(count):
        source = synthetic_image(i + 1)
        key = sent_digest(source, load_settings())
        transport.labels[key] = f"F{i + 201}"
        result = client.post(reverse("webapp:group_prepare", args=[group]), {
            "device_name": f"Device {i + 1}", "request_key": str(uuid4()), "crop": json.dumps(CROP),
            "image": SimpleUploadedFile(f"source-{i}.png", source, content_type="image/png")})
        assert result.status_code == 200, result.content
        ids.append(result.json()["draft_id"])
        keys.append(key)
    assert not transport.calls
    return ids, keys


def generate(client, group):
    result = client.post(reverse("webapp:group_generate", args=[group]))
    assert result.status_code == 200, result.content


def test_three_crops_real_transport_and_publication(transport_env):
    client, project, transport = transport_env
    group = create_group(client, project)
    ids, keys = prepare(client, group, transport, 3)
    # Exercise repeated requests while both inference slots are occupied.
    # Waiting for HTTP avoids racing SQLite's shared in-memory test database.
    transport.hold = threading.Event()
    try:
        generate(client, group)
        assert transport.started.wait(10)
        generate(client, group)
        assert client.get(reverse("webapp:group_status", args=[group])).status_code == 200
    finally:
        transport.hold.set()
    reference_groups.wait_for_workers()
    assert transport.calls == Counter(keys)
    assert 1 < transport.maximum <= 2
    assert ReferenceGroup.objects.get(pk=group).state == "completed", list(
        GenerationDraft.objects.filter(reference_group_id=group).values_list("device_class", "state", "processing_error"))
    for i, (draft_id, key) in enumerate(zip(ids, keys)):
        draft = GenerationDraft.objects.get(pk=draft_id)
        ref = draft.published_reference
        assert draft.state == "submitted" and ref.reference_group_id == ReferenceGroup.objects.get(pk=group).pk
        assert ref.device_class == f"Device {i + 1}"
        detected = ref.metadata["perception"]["devices"][0]
        assert detected["device_id"]["text"] == transport.labels[key]
        assert detected["upper"][0]["text"] == "-" + transport.labels[key] + "-1"
        assert detected["lower"][0]["text"] == "-" + transport.labels[key] + "-2"
        assert ref.metadata["perception"]["metrics"]["api_requests"] == 1
        assert ref.metadata["perception"]["provider"]["model"] == load_settings().model
        assert ref.metadata["reference_group"]["source_panel_id"] == "Panel 01"
        assert ref.metadata["reference_group"]["vertical_id"] == "Vertical 01"
        assert reference_file(ref.image_path).read_bytes() == synthetic_image(i + 1)
        canonical = reference_file(ref.cropped_image_path)
        assert canonical.read_bytes() == reference_groups.image_bytes(draft)
        assert reference_file(ref.annotated_image_path).read_bytes() == regenerate_overlay(canonical, draft.perception)
        assert validate_reference(ref, project).reference == ref
        detail = client.get(reverse("webapp:group_device_detail", args=[draft_id]))
        assert detail.status_code == 200 and "Upper ferrule" in detail.json()["html"]


def test_capacity_failure_and_retry_only_failed_crop(transport_env):
    client, project, transport = transport_env
    group = create_group(client, project)
    ids, keys = prepare(client, group, transport, 5)
    transport.fail_once.add(keys[2])
    generate(client, group)
    reference_groups.wait_for_workers()
    assert transport.calls == Counter(keys)
    assert 1 < transport.maximum <= 2
    failed = GenerationDraft.objects.get(pk=ids[2])
    assert failed.state == "failed" and "abby_rate_limited" in failed.processing_error
    assert GoldenReference.objects.filter(reference_group_id=group).count() == 4
    retry = client.post(reverse("webapp:group_retry", args=[failed.pk]))
    assert retry.status_code == 200, retry.content
    reference_groups.wait_for_workers()
    assert transport.calls == Counter([*keys, keys[2]])
    assert ReferenceGroup.objects.get(pk=group).state == "completed"
    assert GoldenReference.objects.filter(reference_group_id=group).count() == 5


@pytest.mark.parametrize(("mode", "code", "state"), [
    ("auth", "abby_auth_error", "failed"),
    ("network", "abby_network_error", "failed"),
    ("timeout", "abby_timeout", "failed"),
    ("envelope", "abby_response_format_error", "failed"),
    ("truncated", "abby_response_truncated", "failed"),
    ("json", "response_parse_error", "failed"),
    ("evidence", "evidence_validation", "failed"),
])
def test_provider_failures_are_distinguishable_and_redacted(transport_env, mode, code, state):
    client, project, transport = transport_env
    group = create_group(client, project)
    ids, keys = prepare(client, group, transport, 1)
    transport.modes[keys[0]] = mode
    generate(client, group)
    reference_groups.wait_for_workers()
    draft = GenerationDraft.objects.get(pk=ids[0])
    assert draft.state == state, draft.processing_error
    assert draft.processing_error.startswith(code + ":"), draft.processing_error
    assert "offline-transport-test-key" not in draft.processing_error
    assert transport.calls == Counter(keys)
    assert not GoldenReference.objects.filter(reference_group_id=group).exists()


@pytest.mark.parametrize("config", [
    Settings(),
    Settings(api_key="changeme"),
    Settings(api_key="bad\nkey"),
    Settings(api_key="offline-transport-test-key", base_url="https://user:pass@example.org"),
    Settings(api_key="offline-transport-test-key", base_url="https://example.org?token=x"),
    Settings(api_key="offline-transport-test-key", model=" "),
])
def test_invalid_configuration_does_not_freeze_or_send(transport_env, monkeypatch, config):
    client, project, transport = transport_env
    group = create_group(client, project)
    ids, _ = prepare(client, group, transport, 1)
    monkeypatch.setattr(reference_groups, "load_settings", lambda: config)
    result = client.post(reverse("webapp:group_generate", args=[group]))
    assert result.status_code == 409 and result.json()["error"].startswith("config_error:")
    assert not ReferenceGroup.objects.get(pk=group).frozen_at
    assert GenerationDraft.objects.get(pk=ids[0]).state == "prepared"
    assert not transport.calls


def test_transport_results_require_wiring_approval(transport_env):
    from webapp.services.phase5 import approval_proposal
    client, project, transport = transport_env
    group = create_group(client, project)
    ids, keys = prepare(client, group, transport, 3)
    with override_settings(PANELSIGHT_REQUIRE_WIRING_SIGNATURE=True):
        generate(client, group)
        reference_groups.wait_for_workers()
        assert transport.calls == Counter(keys)
        assert not GoldenReference.objects.filter(reference_group_id=group).exists()
        for draft_id in ids:
            draft = GenerationDraft.objects.get(pk=draft_id)
            assert draft.state == "attention" and draft.processing_error.startswith("wiring_approval_pending:")
            token = approval_proposal(draft.perception, reference_groups.image_bytes(draft), draft=draft)["token"]
            result = client.post(reverse("webapp:group_publish", args=[draft_id]), json.dumps({
                "revision": draft.revision, "wiring_approval": {"token": token, "image_reviewed": True}}),
                content_type="application/json")
            assert result.status_code == 200, result.content
    assert transport.calls == Counter(keys)
    assert ReferenceGroup.objects.get(pk=group).state == "completed"
    refs = GoldenReference.objects.filter(reference_group_id=group)
    assert refs.count() == 3
    for ref in refs:
        assert ref.metadata["phase5"]["wiring_signature"]["signature_sha256"]
        validate_reference(ref, project)


def test_capacity_timeout_requeues_without_browser_polling(transport_env, monkeypatch):
    client, project, transport = transport_env
    monkeypatch.setenv("PANELSIGHT_ABBY_QUEUE_TIMEOUT_S", "0.05")
    group = create_group(client, project)
    ids, keys = prepare(client, group, transport, 2)
    # Simulate other inspection work holding all process-wide capacity.
    with admission.admit(2), admission.admit(2):
        generate(client, group)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            drafts = [reference_groups.get_draft(pk) for pk in ids]
            if all(d.processing_error.startswith("capacity_busy:") for d in drafts):
                break
            time.sleep(.05)
        else:
            pytest.fail("Device jobs did not return to the queue")
        assert not transport.calls
    reference_groups.wait_for_workers()
    assert transport.calls == Counter(keys)
    assert ReferenceGroup.objects.get(pk=group).state == "completed"


@pytest.mark.parametrize("lease", ["expired", "missing"])
def test_worker_recovers_expired_claim_without_browser(transport_env, lease):
    client, project, transport = transport_env
    group = create_group(client, project)
    ids, keys = prepare(client, group, transport, 2)
    with patch.object(reference_groups, "dispatch"):
        generate(client, group)
    GenerationDraft.objects.filter(pk=ids[0]).update(
        state="processing", claim_token=uuid4(),
        claim_until=timezone.now() - timedelta(seconds=1) if lease == "expired" else None)
    call_command("process_reference_queue", verbosity=0)
    assert transport.calls == Counter(keys)
    assert ReferenceGroup.objects.get(pk=group).state == "completed"


def test_publication_failure_retains_inference_for_review(transport_env):
    client, project, transport = transport_env
    group = create_group(client, project)
    ids, keys = prepare(client, group, transport, 1)
    with patch("webapp.views.write_bytes", side_effect=OSError("storage unavailable")):
        generate(client, group)
        reference_groups.wait_for_workers()
    draft = GenerationDraft.objects.get(pk=ids[0])
    assert draft.state == "attention" and draft.perception
    assert draft.processing_error.startswith("reference_publication_failed:")
    assert not GoldenReference.objects.filter(reference_group_id=group).exists()
    result = client.post(reverse("webapp:group_publish", args=[draft.pk]),
                         json.dumps({"revision": draft.revision}), content_type="application/json")
    assert result.status_code == 200, result.content
    assert transport.calls == Counter(keys)
    assert ReferenceGroup.objects.get(pk=group).state == "completed"


def test_invalid_image_is_reported_before_transport(transport_env):
    client, project, transport = transport_env
    group = create_group(client, project)
    image = io.BytesIO()
    Image.new("RGB", (940, 640), "#aaaaaa").save(image, "PNG")
    result = client.post(reverse("webapp:group_prepare", args=[group]), {
        "device_name": "Uniform", "request_key": str(uuid4()), "crop": json.dumps(CROP),
        "image": SimpleUploadedFile("uniform.png", image.getvalue(), content_type="image/png")})
    assert result.status_code == 200
    generate(client, group)
    reference_groups.wait_for_workers()
    draft = GenerationDraft.objects.get(pk=result.json()["draft_id"])
    assert draft.state == "failed" and draft.processing_error.startswith("image_invalid:")
    assert not transport.calls


def test_retry_racing_worker_exit_is_scheduled(transport_env, monkeypatch):
    client, project, transport = transport_env
    group = create_group(client, project)
    ids, keys = prepare(client, group, transport, 1)
    transport.fail_once.add(keys[0])
    exiting, release = threading.Event(), threading.Event()
    is_queued = reference_groups.is_queued

    def pause_first_exit(pk):
        queued = is_queued(pk)
        if not queued and not exiting.is_set():
            exiting.set()
            assert release.wait(10)
        return queued

    monkeypatch.setattr(reference_groups, "is_queued", pause_first_exit)
    errors = []

    def retry():
        close_old_connections()
        try:
            draft = reference_groups.get_draft(ids[0])
            reference_groups.retry_device(draft, user=draft.created_by, session_key=draft.session_key)
        except Exception as exc:
            errors.append(exc)
        finally:
            close_old_connections()

    generate(client, group)
    assert exiting.wait(10)
    thread = threading.Thread(target=retry)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and reference_groups.get_draft(ids[0]).state != "queued":
            time.sleep(.05)
        assert reference_groups.get_draft(ids[0]).state == "queued"
    finally:
        release.set()
        thread.join(10)
    assert not thread.is_alive() and not errors
    reference_groups.wait_for_workers()
    assert transport.calls == Counter({keys[0]: 2})
    assert ReferenceGroup.objects.get(pk=group).state == "completed"


def test_four_images_detail_with_issues_and_retry(transport_env):
    from webapp.services.panel_output import review_data
    client, project, transport = transport_env
    group = create_group(client, project)
    ids, keys = prepare(client, group, transport, 4)
    transport.payloads[keys[0]] = response(device("F201", type="mcb"), issues=["Review image lighting."])
    unreadable = device("F202", 400, type="mcb",
                        label=label(None, [450, 450, 500, 550], status="unreadable"))
    partial = device(None, 700, type="mcb", fraction=.25, visibility="partial",
                     label=absent(visibility="not_visible", area="partial", absence_evidence=False))
    extra = {**ferrule("-X9", [50, 700, 100, 800]), "kind": "ferrule", "row": "unassigned"}
    transport.payloads[keys[1]] = response(device("F203", type="mcb"), unreadable, partial,
                                           unassigned=[extra], issues=["Check the label."])
    transport.fail_once.add(keys[2])
    transport.hold = threading.Event()
    try:
        generate(client, group)
        assert transport.started.wait(10)
        for _ in range(2):
            assert client.get(reverse("webapp:group_status", args=[group])).status_code == 200
        generate(client, group)
    finally:
        transport.hold.set()
    reference_groups.wait_for_workers()
    assert transport.calls == Counter(keys) and transport.maximum == 2
    published = GenerationDraft.objects.get(pk=ids[0])
    pending = GenerationDraft.objects.get(pk=ids[1])
    assert published.state == "submitted" and published.published_reference.metadata["perception"]["issues"]
    assert pending.state == "attention" and pending.perception["partial_devices"]
    assert pending.perception["unassigned"]
    for draft in (published, pending):
        result = client.get(reverse("webapp:group_device_detail", args=[draft.pk]))
        assert result.status_code == 200 and "Structured metadata" in result.json()["html"]
        assert "Upper ferrule" in result.json()["html"] and "Lower ferrule" in result.json()["html"]
    metadata = pending.perception
    metadata["issues"].extend([
        {"code": "UNREADABLE_LABEL", "message": "Unreadable label", "severity": "review"},
        {"code": "DUPLICATE_DETECTION", "message": "Technical diagnostic", "severity": "review"},
    ])
    assert [i["code"] for i in review_data(pending)["warnings"]].count("UNREADABLE_LABEL") >= 1
    assert "DUPLICATE_DETECTION" not in [i["code"] for i in review_data(pending)["warnings"]]
    assert client.post(reverse("webapp:group_retry", args=[ids[2]])).status_code == 200
    reference_groups.wait_for_workers()
    assert transport.calls == Counter([*keys, keys[2]])
    assert GoldenReference.objects.filter(reference_group_id=group).count() == 3
    validate_reference(published.published_reference, project)


def test_annotation_retry_reuses_saved_inference(transport_env):
    client, project, transport = transport_env
    group = create_group(client, project)
    ids, keys = prepare(client, group, transport, 1)
    with patch.object(reference_groups, "regenerate_overlay", side_effect=OSError("storage unavailable")):
        generate(client, group)
        reference_groups.wait_for_workers()
    draft = GenerationDraft.objects.get(pk=ids[0])
    assert draft.state == "attention" and draft.perception
    assert draft.processing_error.startswith("annotation_failed:")
    assert client.post(reverse("webapp:group_retry", args=[draft.pk])).status_code == 200
    reference_groups.wait_for_workers()
    draft.refresh_from_db()
    assert draft.state == "submitted" and transport.calls == Counter(keys)


def test_replace_invalid_capture_preserves_previous_evidence(transport_env):
    client, project, transport = transport_env
    group = create_group(client, project)
    image = io.BytesIO()
    Image.new("RGB", (940, 640), "#aaaaaa").save(image, "PNG")
    result = client.post(reverse("webapp:group_prepare", args=[group]), {
        "device_name": "Device", "request_key": str(uuid4()), "crop": json.dumps(CROP),
        "image": SimpleUploadedFile("uniform.png", image.getvalue(), content_type="image/png")})
    pk = result.json()["draft_id"]
    generate(client, group)
    reference_groups.wait_for_workers()
    draft = GenerationDraft.objects.get(pk=pk)
    assert draft.state == "failed" and not transport.calls
    old_source = reference_groups.draft_file(draft, draft.source_image_path)
    assert client.post(reverse("webapp:group_retry", args=[pk])).status_code == 409
    source = synthetic_image(10)
    key = sent_digest(source, load_settings())
    transport.labels[key] = "F210"
    data = {"device_name": "Device", "request_key": str(uuid4()), "replace_id": pk, "crop": json.dumps(CROP),
            "image": SimpleUploadedFile("replacement.png", source, content_type="image/png")}
    result = client.post(reverse("webapp:group_prepare", args=[group]), data)
    assert result.status_code == 200, result.content
    reference_groups.wait_for_workers()
    draft.refresh_from_db()
    assert draft.state == "submitted" and old_source.read_bytes() == image.getvalue()
    assert draft.row_dispositions["replacement_history"] and transport.calls == Counter([key])
