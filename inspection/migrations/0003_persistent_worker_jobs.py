from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("inspection", "0002_ai_reference_workflow")]

    operations = [
        migrations.AddField(
            model_name="referencegenerationjob",
            name="started_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="inspection",
            name="started_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="inspection",
            name="verdict",
            field=models.CharField(
                choices=[
                    ("PENDING", "PENDING"),
                    ("RUNNING", "RUNNING"),
                    ("PASS", "PASS"),
                    ("FAIL", "FAIL"),
                    ("REVIEW", "REVIEW"),
                    ("ERROR", "ERROR"),
                ],
                default="PENDING",
                max_length=8,
            ),
        ),
    ]
