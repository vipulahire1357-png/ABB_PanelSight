import uuid
from django.db import migrations, models
import django.db.models.deletion
import django.db.models.functions.text

class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(
            name="Project",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("folder_id", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ("name", models.CharField(max_length=120)), ("description", models.TextField(blank=True)),
                ("is_archived", models.BooleanField(db_index=True, default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
            ], options={"ordering": ["name", "created_at"]},
        ),
        migrations.CreateModel(
            name="GenerationDraft",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("generation_key", models.UUIDField(default=uuid.uuid4, unique=True, editable=False)),
                ("session_key", models.CharField(db_index=True, max_length=64)),
                ("device_class", models.CharField(max_length=120)), ("admin_name", models.CharField(max_length=120)),
                ("description", models.TextField(blank=True)), ("source_image_path", models.CharField(blank=True, max_length=500)),
                ("crop_image_path", models.CharField(blank=True, max_length=500)), ("crop_box", models.JSONField(blank=True, default=dict)),
                ("perception", models.JSONField(blank=True, null=True)), ("original_perception", models.JSONField(blank=True, null=True)),
                ("corrections", models.JSONField(blank=True, default=list)), ("row_dispositions", models.JSONField(blank=True, default=dict)),
                ("revision", models.PositiveIntegerField(default=1)), ("state", models.CharField(default="uploaded", max_length=20)),
                ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="drafts", to="webapp.project")),
            ], options={"ordering": ["-created_at"]},
        ),
        migrations.CreateModel(
            name="GoldenReference",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("device_class", models.CharField(max_length=120)), ("device_name", models.CharField(blank=True, max_length=200)),
                ("admin_name", models.CharField(max_length=120)), ("description", models.TextField(blank=True)),
                ("image_path", models.CharField(max_length=500)), ("cropped_image_path", models.CharField(max_length=500)),
                ("annotated_image_path", models.CharField(blank=True, max_length=500)), ("metadata_path", models.CharField(max_length=500)),
                ("metadata", models.JSONField()), ("original_metadata", models.JSONField()),
                ("corrections", models.JSONField(blank=True, default=list)), ("crop_box", models.JSONField(blank=True, default=dict)),
                ("submitted_at", models.DateTimeField(auto_now_add=True)),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="golden_references", to="webapp.project")),
            ], options={"ordering": ["-submitted_at"]},
        ),
        migrations.AddConstraint(model_name="project", constraint=models.UniqueConstraint(django.db.models.functions.text.Lower("name"), name="project_name_ci_unique")),
        migrations.AddConstraint(model_name="goldenreference", constraint=models.UniqueConstraint(models.F("project"), django.db.models.functions.text.Lower("device_class"), name="reference_device_class_ci_unique")),
    ]
