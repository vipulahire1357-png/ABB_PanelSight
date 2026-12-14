from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("inspection", "0003_persistent_worker_jobs")]

    operations = [
        migrations.AlterField(
            model_name="referencegenerationjob",
            name="status",
            field=models.CharField(
                choices=[
                    ("QUEUED", "Queued"),
                    ("RUNNING", "Running"),
                    ("NEEDS_REVIEW", "Needs Review"),
                    ("FAILED", "Failed"),
                ],
                default="QUEUED",
                max_length=20,
            ),
        ),
        migrations.AlterField(
            model_name="inspection",
            name="verdict",
            field=models.CharField(
                choices=[
                    ("PENDING", "Pending"),
                    ("RUNNING", "Running"),
                    ("PASS", "Pass"),
                    ("FAIL", "Fail"),
                    ("REVIEW", "Review"),
                    ("ERROR", "Error"),
                ],
                default="PENDING",
                max_length=8,
            ),
        ),
    ]
