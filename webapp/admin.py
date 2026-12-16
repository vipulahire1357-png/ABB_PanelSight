from django.contrib import admin
from .models import GoldenReference, Project, ProjectAccess

@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("name", "is_archived", "created_at")
    search_fields = ("name",)
    list_filter = ("is_archived",)
    readonly_fields = tuple(f.name for f in Project._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        # Projects are archived from Inspection Setup so history remains addressable.
        return False

@admin.register(GoldenReference)
class GoldenReferenceAdmin(admin.ModelAdmin):
    list_display = ("project", "device_class", "device_name", "admin_name", "submitted_at")
    readonly_fields = tuple(f.name for f in GoldenReference._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ProjectAccess)
class ProjectAccessAdmin(admin.ModelAdmin):
    list_display = ("project", "user", "role")
    list_filter = ("role",)
