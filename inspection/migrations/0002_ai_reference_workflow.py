from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import inspection.models


class Migration(migrations.Migration):
    dependencies = [
        ('inspection', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(name='DeviceType', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('name', models.CharField(max_length=80, unique=True)),
            ('created_at', models.DateTimeField(auto_now_add=True)),
        ]),
        migrations.CreateModel(name='ReferenceGenerationJob', fields=[
            ('uid', models.CharField(default=inspection.models.uid, editable=False, max_length=12, primary_key=True, serialize=False)),
            ('device_type', models.CharField(max_length=80)), ('device_id', models.CharField(max_length=100)),
            ('status', models.CharField(choices=[('QUEUED', 'Queued'), ('RUNNING', 'Running'), ('NEEDS_REVIEW', 'Needs review'), ('FAILED', 'Failed')], default='QUEUED', max_length=20)),
            ('provider', models.CharField(blank=True, max_length=30)), ('provider_model', models.CharField(blank=True, max_length=150)),
            ('observations', models.JSONField(default=dict)), ('error', models.TextField(blank=True)),
            ('created_at', models.DateTimeField(auto_now_add=True)), ('completed_at', models.DateTimeField(blank=True, null=True)),
            ('created_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
            ('project', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='reference_jobs', to='inspection.project')),
        ], options={'ordering': ['-created_at']}),
        migrations.CreateModel(name='Device', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('device_id', models.CharField(max_length=100)), ('created_at', models.DateTimeField(auto_now_add=True)),
            ('device_type', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='devices', to='inspection.devicetype')),
            ('project', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='devices', to='inspection.project')),
        ], options={'ordering': ['device_id']}),
        migrations.AddConstraint(model_name='device', constraint=models.UniqueConstraint(fields=('project', 'device_id'), name='unique_project_device_id')),
        migrations.CreateModel(name='ReferenceImage', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('image', models.ImageField(upload_to='reference-input/%Y/%m/%d')), ('original_name', models.CharField(max_length=255)),
            ('width', models.PositiveIntegerField()), ('height', models.PositiveIntegerField()), ('sha256', models.CharField(max_length=64)),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('job', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='images', to='inspection.referencegenerationjob')),
        ]),
        migrations.AddField(model_name='goldenreference', name='generation_job', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='draft_references', to='inspection.referencegenerationjob')),
        migrations.AddField(model_name='goldenreference', name='review_notes', field=models.TextField(blank=True)),
        migrations.CreateModel(name='ReferenceReviewEvent', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('action', models.CharField(max_length=30)), ('changes', models.JSONField(default=dict)), ('note', models.TextField(blank=True)),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('reference', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='review_events', to='inspection.goldenreference')),
            ('reviewer', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
        ]),
        migrations.CreateModel(name='ReferenceGenerationReview', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('action', models.CharField(max_length=30)), ('changes', models.JSONField(default=dict)), ('note', models.TextField(blank=True)),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('job', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='review_events', to='inspection.referencegenerationjob')),
            ('reviewer', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
        ]),
    ]
