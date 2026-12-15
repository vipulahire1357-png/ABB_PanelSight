"""Persistent projects, session-scoped generation drafts and references."""
import uuid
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

class GenerationDraft(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    generation_key = models.UUIDField(unique=True, default=uuid.uuid4, editable=False)
    session_key = models.CharField(max_length=64, db_index=True)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="drafts")
    device_class = models.CharField(max_length=120)
    admin_name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    source_image_path = models.CharField(max_length=500, blank=True)
    crop_image_path = models.CharField(max_length=500, blank=True)
    crop_box = models.JSONField(default=dict, blank=True)
    perception = models.JSONField(null=True, blank=True)
    original_perception = models.JSONField(null=True, blank=True)
    corrections = models.JSONField(default=list, blank=True)
    row_dispositions = models.JSONField(default=dict, blank=True)
    revision = models.PositiveIntegerField(default=1)
    state = models.CharField(max_length=20, default="uploaded")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

class GoldenReference(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="golden_references")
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
        constraints = [models.UniqueConstraint(models.F("project"), models.functions.Lower("device_class"), name="reference_device_class_ci_unique")]

    def __str__(self):
        return f"{self.project.name} / {self.device_class} / {self.device_name}"
