"""Persistent projects, session-scoped generation drafts and references."""
import uuid
from django.conf import settings
from django.db import models

class Project(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    folder_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    is_archived = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name", "created_at"]
        constraints = [models.UniqueConstraint(models.functions.Lower("name"), name="project_name_ci_unique")]

    def __str__(self):
        return self.name

class LoginAttempt(models.Model):
    """Hashed login throttle buckets, shared by application workers."""
    key = models.CharField(max_length=64, primary_key=True)
    failures = models.PositiveIntegerField(default=0)
    window_started = models.DateTimeField()
    blocked_until = models.DateTimeField(null=True, blank=True)


class RetiredUserAttribution(models.Model):
    """Attribution retained when a login account is removed."""
    model_label = models.CharField(max_length=100)
    record_id = models.CharField(max_length=100)
    field_name = models.CharField(max_length=64)
    username = models.CharField(max_length=150)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["model_label", "record_id", "field_name"],
                                               name="retired_user_record_field_unique")]

class ReferenceGroup(models.Model):
    """One source panel's golden evidence for a project and vertical."""
    class State(models.TextChoices):
        PREPARING = "preparing", "Preparing"
        QUEUED = "queued", "Queued"
        PROCESSING = "processing", "Processing"
        COMPLETED = "completed", "Completed"
        ATTENTION = "attention", "Needs attention"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request_key = models.UUIDField(unique=True, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="reference_groups")
    panel_id = models.CharField(max_length=120)
    vertical_id = models.CharField(max_length=120)
    vertical_key = models.CharField(max_length=400, editable=False)
    admin_name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    session_key = models.CharField(max_length=64, db_index=True)
    state = models.CharField(max_length=20, choices=State.choices, default=State.PREPARING, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    frozen_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["project", "vertical_key"], name="reference_group_vertical_unique")]

    def save(self, *args, **kwargs):
        self.vertical_id = self.vertical_id.strip()
        self.vertical_key = self.vertical_id.casefold()
        super().save(*args, **kwargs)


class GenerationDraft(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    generation_key = models.UUIDField(unique=True, default=uuid.uuid4, editable=False)
    session_key = models.CharField(max_length=64, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="drafts")
    reference_group = models.ForeignKey(ReferenceGroup, null=True, blank=True, on_delete=models.PROTECT, related_name="devices")
    device_key = models.CharField(max_length=400, blank=True)
    source_sha256 = models.CharField(max_length=64, blank=True)
    crop_sha256 = models.CharField(max_length=64, blank=True)
    annotation_path = models.CharField(max_length=500, blank=True)
    annotation_sha256 = models.CharField(max_length=64, blank=True)
    claim_token = models.UUIDField(null=True, blank=True, editable=False)
    claim_until = models.DateTimeField(null=True, blank=True, editable=False)
    processing_error = models.CharField(max_length=500, blank=True)
    published_reference = models.OneToOneField("GoldenReference", null=True, blank=True, on_delete=models.PROTECT, related_name="source_draft")
    supersedes_reference = models.ForeignKey("GoldenReference", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    device_class = models.CharField(max_length=120)
    admin_name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    source_image_path = models.CharField(max_length=500, blank=True)
    crop_image_path = models.CharField(max_length=500, blank=True)
    crop_box = models.JSONField(default=dict, blank=True)
    perception = models.JSONField(null=True, blank=True)
    original_perception = models.JSONField(null=True, blank=True)
    verification = models.JSONField(null=True, blank=True)
    corrections = models.JSONField(default=list, blank=True)
    row_dispositions = models.JSONField(default=dict, blank=True)
    revision = models.PositiveIntegerField(default=1)
    state = models.CharField(max_length=20, default="uploaded")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["reference_group", "device_key"],
            condition=models.Q(reference_group__isnull=False), name="reference_draft_device_unique")]

class GoldenReference(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="golden_references")
    reference_group = models.ForeignKey(ReferenceGroup, null=True, blank=True, on_delete=models.PROTECT, related_name="references")
    device_key = models.CharField(max_length=400, blank=True)
    version = models.PositiveIntegerField(default=1)
    supersedes = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="successors")
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    device_class = models.CharField(max_length=120)
    device_name = models.CharField(max_length=200, blank=True)
    admin_name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    image_path = models.CharField(max_length=500)
    cropped_image_path = models.CharField(max_length=500)
    annotated_image_path = models.CharField(max_length=500, blank=True)
    metadata_path = models.CharField(max_length=500)
    metadata = models.JSONField()
    original_metadata = models.JSONField()
    corrections = models.JSONField(default=list, blank=True)
    crop_box = models.JSONField(default=dict, blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-submitted_at"]
        constraints = [
            models.UniqueConstraint(models.F("project"), models.functions.Lower("device_class"), "version",
                condition=models.Q(reference_group__isnull=True), name="reference_class_version_ci_unique"),
            models.UniqueConstraint(fields=["reference_group", "device_key"],
                condition=models.Q(reference_group__isnull=False), name="reference_group_device_unique"),
        ]

    def __str__(self):
        return f"{self.project.name} / {self.registered_name}"

    @property
    def registered_name(self):
        # The class was entered by the operator. Older device_name values may be AI-extracted.
        return self.device_class or self.device_name

    @property
    def selection_name(self):
        return self.registered_name if self.version == 1 else f"{self.registered_name} · v{self.version}"

class PanelInspectionBatch(models.Model):
    """Persistent panel submission, with device evidence retained separately."""
    class State(models.TextChoices):
        QUEUED = "queued", "Queued"
        PROCESSING = "processing", "Processing"
        READY = "ready", "Ready"
        ERROR = "error", "Needs retry"
        SUBMITTING = "submitting", "Submitting"
        SUBMITTED = "submitted", "Submitted"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request_key = models.UUIDField(unique=True, editable=False)
    session_key = models.CharField(max_length=64, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="panel_batches")
    panel_id = models.CharField(max_length=120)
    inspector_name = models.CharField(max_length=120)
    state = models.CharField(max_length=20, choices=State.choices, default=State.QUEUED, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

class InspectionDraft(models.Model):
    """Session-owned source evidence and reviewed perception before submission."""
    class State(models.TextChoices):
        UPLOADED = "uploaded", "Uploaded"
        QUEUED = "queued", "Queued"
        PROCESSING = "processing", "Processing"
        READY = "ready", "Ready"
        ERROR = "error", "Error"
        SUBMITTING = "submitting", "Submitting"
        SUBMITTED = "submitted", "Submitted"
        DISCARDED = "discarded", "Discarded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    generation_key = models.UUIDField(unique=True, default=uuid.uuid4, editable=False)
    session_key = models.CharField(max_length=64, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    panel_preparation = models.BooleanField(default=False)
    batch = models.ForeignKey(PanelInspectionBatch, null=True, blank=True, on_delete=models.PROTECT, related_name="devices")
    claim_token = models.UUIDField(null=True, blank=True, editable=False)
    claim_until = models.DateTimeField(null=True, blank=True, editable=False)
    source_sha256 = models.CharField(max_length=64, blank=True)
    crop_sha256 = models.CharField(max_length=64, blank=True)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="inspection_drafts")
    golden_reference = models.ForeignKey(GoldenReference, on_delete=models.PROTECT, related_name="inspection_drafts")
    panel_id = models.CharField(max_length=120)
    associate_name = models.CharField(max_length=120)
    source_image_path = models.CharField(max_length=500, blank=True)
    crop_image_path = models.CharField(max_length=500, blank=True)
    crop_box = models.JSONField(default=dict, blank=True)
    original_perception = models.JSONField(null=True, blank=True)
    verification = models.JSONField(null=True, blank=True)
    perception = models.JSONField(null=True, blank=True)
    processing_history = models.JSONField(default=list, blank=True)
    corrections = models.JSONField(default=list, blank=True)
    reference_metadata_sha256 = models.CharField(max_length=64)
    reference_image_sha256 = models.CharField(max_length=64)
    reference_version = models.PositiveIntegerField(default=1)
    state = models.CharField(max_length=20, choices=State.choices, default=State.UPLOADED, db_index=True)
    last_error = models.CharField(max_length=500, blank=True)
    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["session_key", "state"])]
        constraints = [models.UniqueConstraint(
            fields=["session_key"],
            condition=models.Q(panel_preparation=False, state__in=["uploaded", "processing", "ready", "error", "submitting"]),
            name="one_active_inspection_draft_per_session",
        ), models.UniqueConstraint(
            fields=["session_key", "project", "panel_id", "golden_reference"],
            condition=models.Q(panel_preparation=True, batch__isnull=True, state="uploaded"),
            name="unique_pending_panel_device",
        )]

    @property
    def device_class(self):
        return self.golden_reference.device_class

class InspectionSequence(models.Model):
    """Database-backed attempt allocation per exact reference and panel identifier."""
    golden_reference = models.ForeignKey(GoldenReference, on_delete=models.PROTECT, related_name="inspection_sequences")
    panel_id = models.CharField(max_length=120)
    next_attempt = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["golden_reference", "panel_id"], name="inspection_sequence_reference_panel_unique")]

class Inspection(models.Model):
    """Immutable evidence record consumed later by the Phase 4 comparison service."""
    class ComparisonStatus(models.TextChoices):
        PENDING = "PENDING_COMPARISON", "Pending comparison"
        PASS = "PASS", "MATCH"
        FAIL = "FAIL", "DEFECT"
        INCOMPLETE = "INCOMPLETE", "Incomplete inspection"
        REVIEW = "REVIEW", "Historical review"
        ERROR = "ERROR", "Error"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source_draft = models.OneToOneField(InspectionDraft, on_delete=models.PROTECT, related_name="inspection")
    panel_batch = models.ForeignKey(PanelInspectionBatch, null=True, blank=True, on_delete=models.PROTECT, related_name="inspections")
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    golden_reference = models.ForeignKey(GoldenReference, on_delete=models.PROTECT, related_name="inspections")
    panel_id = models.CharField(max_length=120)
    associate_name = models.CharField(max_length=120)
    attempt_number = models.PositiveIntegerField()
    device_name = models.CharField(max_length=200, blank=True)
    device_id = models.CharField(max_length=200, blank=True)
    source_image_path = models.CharField(max_length=500)
    image_path = models.CharField(max_length=500)
    annotated_image_path = models.CharField(max_length=500)
    metadata_path = models.CharField(max_length=500)
    original_perception = models.JSONField()
    perception = models.JSONField()
    metadata = models.JSONField()
    corrections = models.JSONField(default=list, blank=True)
    crop_box = models.JSONField(default=dict, blank=True)
    processing_status = models.CharField(max_length=20)
    comparison_status = models.CharField(max_length=32, choices=ComparisonStatus.choices, default=ComparisonStatus.PENDING, db_index=True)
    current_comparison = models.ForeignKey("ComparisonResult", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    comparison_claim = models.UUIDField(null=True, blank=True, editable=False)
    comparison_claim_until = models.DateTimeField(null=True, blank=True, editable=False)
    reference_metadata_sha256 = models.CharField(max_length=64)
    reference_image_sha256 = models.CharField(max_length=64)
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-submitted_at"]
        constraints = [models.UniqueConstraint(fields=["golden_reference", "panel_id", "attempt_number"], name="inspection_reference_panel_attempt_unique")]
        indexes = [models.Index(fields=["golden_reference", "panel_id", "attempt_number"])]

    @property
    def project(self):
        return self.golden_reference.project

    @property
    def device_class(self):
        return self.golden_reference.device_class

class ComparisonResult(models.Model):
    """Immutable, versioned comparison of one submitted inspection and its exact reference."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    inspection = models.ForeignKey(Inspection, on_delete=models.PROTECT, related_name="comparison_results")
    golden_reference = models.ForeignKey(GoldenReference, on_delete=models.PROTECT, related_name="comparison_results")
    status = models.CharField(max_length=16, db_index=True)
    schema_version = models.CharField(max_length=64)
    algorithm_version = models.CharField(max_length=64)
    config_version = models.CharField(max_length=64)
    config_digest = models.CharField(max_length=64)
    reference_evidence_sha256 = models.CharField(max_length=64, blank=True)
    inspection_evidence_sha256 = models.CharField(max_length=64, blank=True)
    fingerprint = models.CharField(max_length=64, db_index=True)
    revision = models.PositiveIntegerField(default=1)
    result = models.JSONField()
    result_path = models.CharField(max_length=500, blank=True)
    result_sha256 = models.CharField(max_length=64, blank=True)
    annotation_path = models.CharField(max_length=500, blank=True)
    annotation_sha256 = models.CharField(max_length=64, blank=True)
    duration_ms = models.FloatField(default=0.0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-revision", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["inspection", "fingerprint"], name="comparison_inspection_fingerprint_unique"),
            models.UniqueConstraint(fields=["inspection", "revision"], name="comparison_inspection_revision_unique"),
        ]
        indexes = [models.Index(fields=["inspection", "created_at"])]


class AbsenceAttestationRecord(models.Model):
    """Administrator statements bound to one immutable inspection and reference."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    inspection = models.ForeignKey(Inspection, on_delete=models.PROTECT, related_name="absence_attestations")
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=20)
    target_id = models.CharField(max_length=200)
    payload = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["inspection", "kind", "target_id"],
                                                name="absence_inspection_target_unique")]


class AbsenceVerificationRecord(models.Model):
    """A durable pre-request claim and its sealed verification evidence, when available."""
    class State(models.TextChoices):
        CLAIMED = "claimed", "Claimed"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    inspection = models.ForeignKey(Inspection, on_delete=models.PROTECT, related_name="absence_verifications")
    plan_sha256 = models.CharField(max_length=64)
    evidence_sha256 = models.CharField(max_length=64, blank=True, default="")
    evidence = models.JSONField(default=dict)
    state = models.CharField(max_length=12, choices=State.choices, default=State.CLAIMED)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["inspection", "plan_sha256"],
                                                name="absence_verification_plan_unique")]
