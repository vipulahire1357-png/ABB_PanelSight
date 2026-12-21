# Phase 5: sealed absence-verification records (panelsight.absence_verification.v1).

import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('webapp', '0011_comparison_annotations'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='AbsenceVerificationRecord',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('plan_sha256', models.CharField(max_length=64)),
                ('evidence_sha256', models.CharField(blank=True, default='', max_length=64)),
                ('evidence', models.JSONField(default=dict)),
                ('state', models.CharField(choices=[('claimed', 'Claimed'), ('completed', 'Completed'), ('failed', 'Failed')], default='claimed', max_length=12)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('inspection', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='absence_verifications', to='webapp.inspection')),
                ('requested_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('inspection', 'plan_sha256'), name='absence_verification_plan_unique')],
            },
        ),
    ]
