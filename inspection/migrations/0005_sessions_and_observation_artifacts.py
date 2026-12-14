from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import inspection.models


class Migration(migrations.Migration):
    dependencies = [
        ("inspection", "0004_standardize_job_choices"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="referencegenerationjob", name="title",
            field=models.CharField(blank=True, max_length=160),
        ),
        migrations.AddField(
            model_name="referencegenerationjob", name="roi",
            field=models.JSONField(default=dict),
        ),
        migrations.AddField(
            model_name="referencegenerationjob", name="idempotency_key",
            field=models.CharField(blank=True, max_length=64, null=True, unique=True),
        ),
        migrations.AlterField(
            model_name="referencegenerationjob", name="device_id",
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name="referenceimage", name="cropped_image",
            field=models.ImageField(blank=True, upload_to="reference-crops/%Y/%m/%d"),
        ),
        migrations.AddField(
            model_name="referenceimage", name="annotated_image",
            field=models.ImageField(blank=True, upload_to="reference-annotations/%Y/%m/%d"),
        ),
        migrations.AddField(
            model_name="referenceimage", name="observation",
            field=models.JSONField(default=dict),
        ),
        migrations.AddField(
            model_name="goldenreference", name="title",
            field=models.CharField(blank=True, max_length=160),
        ),
        migrations.AddField(
            model_name="goldenreference", name="raw_observation",
            field=models.JSONField(default=dict),
        ),
        migrations.AddField(
            model_name="goldenreference", name="corrected_observation",
            field=models.JSONField(default=dict),
        ),
        migrations.CreateModel(
            name="InspectionSession",
            fields=[
                ("uid", models.CharField(default=inspection.models.uid, editable=False, max_length=12,
                                           primary_key=True, serialize=False)),
                ("panel_id", models.CharField(blank=True, max_length=90)),
                ("work_order", models.CharField(blank=True, max_length=120)),
                ("status", models.CharField(choices=[("DRAFT", "Draft"), ("IN_PROGRESS", "In Progress"),
                                                     ("COMPLETED", "Completed"),
                                                     ("COMPLETED_WITH_ATTENTION", "Completed With Attention")],
                                            default="DRAFT", max_length=32)),
                ("notes", models.TextField(blank=True)),
                ("idempotency_key", models.CharField(blank=True, max_length=64, null=True, unique=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("started_at", models.DateTimeField(blank=True, null=True)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                ("operator", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                               related_name="inspection_sessions", to=settings.AUTH_USER_MODEL)),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                               related_name="inspection_sessions", to="inspection.project")),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.CreateModel(
            name="InspectionSessionRequirement",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("order", models.PositiveSmallIntegerField(default=1)),
                ("required", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("reference", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                                 related_name="session_requirements", to="inspection.goldenreference")),
                ("session", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                               related_name="requirements", to="inspection.inspectionsession")),
            ],
            options={"ordering": ["order", "id"]},
        ),
        migrations.AddConstraint(
            model_name="inspectionsessionrequirement",
            constraint=models.UniqueConstraint(fields=("session", "reference"),
                                               name="unique_session_reference_requirement"),
        ),
        migrations.AddField(
            model_name="inspection", name="session",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name="inspections", to="inspection.inspectionsession"),
        ),
        migrations.AddField(
            model_name="inspection", name="cropped_image",
            field=models.ImageField(blank=True, upload_to="cropped/%Y/%m/%d"),
        ),
        migrations.AddField(
            model_name="inspection", name="idempotency_key",
            field=models.CharField(blank=True, max_length=64, null=True, unique=True),
        ),
    ]
