from django.contrib import admin
from .models import GenerationDraft, GoldenReference, Project

@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("name", "is_archived", "created_at")
    search_fields = ("name",)
    list_filter = ("is_archived",)

    def has_delete_permission(self, request, obj=None):
        # Projects are archived from Inspection Setup so history remains addressable.
        return False

@admin.register(GoldenReference)
class GoldenReferenceAdmin(admin.ModelAdmin):
    list_display = ("project", "device_class", "device_name", "admin_name", "submitted_at")
    readonly_fields = tuple(f.name for f in GoldenReference._meta.fields)

admin.site.register(GenerationDraft)
