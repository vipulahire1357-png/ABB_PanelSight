from django.contrib import admin

from .models import (
    Device,
    DeviceType,
    Finding,
    GoldenReference,
    Inspection,
    InspectionSession,
    InspectionSessionRequirement,
    Project,
    ReferenceGenerationJob,
    ReferenceGenerationReview,
    ReferenceImage,
    ReferenceReviewEvent,
    ReviewEvent,
)


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "panel_id", "created_at")
    search_fields = ("code", "name", "panel_id")
    ordering = ("-created_at",)


@admin.register(GoldenReference)
class GoldenReferenceAdmin(admin.ModelAdmin):
    list_display = ("project", "device_type", "device_id", "revision", "approved", "created_at")
    list_filter = ("approved", "device_type")
    search_fields = ("project__code", "device_id", "device_type", "reference_hash")
    readonly_fields = ("reference_hash", "created_at", "generation_job")


@admin.register(Inspection)
class InspectionAdmin(admin.ModelAdmin):
    list_display = ("uid", "project", "reference", "verdict", "provider", "created_at")
    list_filter = ("verdict", "provider", "created_at")
    search_fields = ("uid", "project__code", "reference__device_id")
    readonly_fields = ("uid", "reference_snapshot", "raw_result", "created_at", "completed_at")


@admin.register(ReferenceGenerationJob)
class ReferenceGenerationJobAdmin(admin.ModelAdmin):
    list_display = ("uid", "project", "device_type", "device_id", "status", "provider", "created_at")
    list_filter = ("status", "provider", "created_at")
    search_fields = ("uid", "project__code", "device_id")
    readonly_fields = ("observations", "error", "created_at", "completed_at")


admin.site.register((Device, DeviceType, Finding, ReferenceGenerationReview, ReferenceImage,
                     ReferenceReviewEvent, ReviewEvent, InspectionSession, InspectionSessionRequirement))
