import uuid
from django.db import models
from django.core.validators import MinValueValidator

def uid():return uuid.uuid4().hex[:12].upper()
class Project(models.Model):
 code=models.CharField(max_length=70,unique=True)
 name=models.CharField(max_length=150)
 panel_id=models.CharField(max_length=90,blank=True)
 description=models.TextField(blank=True)
 created_at=models.DateTimeField(auto_now_add=True)
 def __str__(self):return f'{self.code} · {self.name}'
 class Meta:ordering=['-created_at']

class DeviceType(models.Model):
 name=models.CharField(max_length=80,unique=True)
 created_at=models.DateTimeField(auto_now_add=True)
 def __str__(self):return self.name

class Device(models.Model):
 project=models.ForeignKey(Project,on_delete=models.PROTECT,related_name='devices')
 device_type=models.ForeignKey(DeviceType,on_delete=models.PROTECT,related_name='devices')
 device_id=models.CharField(max_length=100)
 created_at=models.DateTimeField(auto_now_add=True)
 class Meta:
  ordering=['device_id']
  constraints=[models.UniqueConstraint(fields=['project','device_id'],name='unique_project_device_id')]
 def __str__(self):return f'{self.device_type} · {self.device_id}'

class ReferenceGenerationJob(models.Model):
 class Status(models.TextChoices):QUEUED='QUEUED';RUNNING='RUNNING';NEEDS_REVIEW='NEEDS_REVIEW';FAILED='FAILED'
 uid=models.CharField(max_length=12,primary_key=True,default=uid,editable=False)
 project=models.ForeignKey(Project,on_delete=models.PROTECT,related_name='reference_jobs')
 title=models.CharField(max_length=160,blank=True)
 device_type=models.CharField(max_length=80)
 device_id=models.CharField(max_length=100,blank=True)
 roi=models.JSONField(default=dict)
 idempotency_key=models.CharField(max_length=64,null=True,blank=True,unique=True)
 status=models.CharField(max_length=20,choices=Status.choices,default=Status.QUEUED)
 provider=models.CharField(max_length=30,blank=True)
 provider_model=models.CharField(max_length=150,blank=True)
 observations=models.JSONField(default=dict)
 error=models.TextField(blank=True)
 created_by=models.ForeignKey('auth.User',null=True,on_delete=models.SET_NULL)
 created_at=models.DateTimeField(auto_now_add=True)
 started_at=models.DateTimeField(null=True,blank=True)
 completed_at=models.DateTimeField(null=True,blank=True)
 class Meta:ordering=['-created_at']

class ReferenceImage(models.Model):
 job=models.ForeignKey(ReferenceGenerationJob,on_delete=models.CASCADE,related_name='images')
 image=models.ImageField(upload_to='reference-input/%Y/%m/%d')
 cropped_image=models.ImageField(upload_to='reference-crops/%Y/%m/%d',blank=True)
 annotated_image=models.ImageField(upload_to='reference-annotations/%Y/%m/%d',blank=True)
 observation=models.JSONField(default=dict)
 original_name=models.CharField(max_length=255)
 width=models.PositiveIntegerField()
 height=models.PositiveIntegerField()
 sha256=models.CharField(max_length=64)
 created_at=models.DateTimeField(auto_now_add=True)

class ReferenceReviewEvent(models.Model):
 reference=models.ForeignKey('GoldenReference',on_delete=models.PROTECT,related_name='review_events')
 reviewer=models.ForeignKey('auth.User',on_delete=models.PROTECT)
 action=models.CharField(max_length=30)
 changes=models.JSONField(default=dict)
 note=models.TextField(blank=True)
 created_at=models.DateTimeField(auto_now_add=True)

class ReferenceGenerationReview(models.Model):
 job=models.ForeignKey(ReferenceGenerationJob,on_delete=models.PROTECT,related_name='review_events')
 reviewer=models.ForeignKey('auth.User',on_delete=models.PROTECT)
 action=models.CharField(max_length=30)
 changes=models.JSONField(default=dict)
 note=models.TextField(blank=True)
 created_at=models.DateTimeField(auto_now_add=True)
class GoldenReference(models.Model):
 project=models.ForeignKey(Project,on_delete=models.PROTECT,related_name='references')
 device_type=models.CharField(max_length=80)
 device_id=models.CharField(max_length=100)
 title=models.CharField(max_length=160,blank=True)
 revision=models.PositiveIntegerField(default=1)
 reference_json=models.JSONField()
 raw_observation=models.JSONField(default=dict)
 corrected_observation=models.JSONField(default=dict)
 reference_hash=models.CharField(max_length=64)
 approved=models.BooleanField(default=False)
 approved_by=models.CharField(max_length=100,blank=True)
 generation_job=models.ForeignKey('ReferenceGenerationJob',null=True,blank=True,on_delete=models.PROTECT,related_name='draft_references')
 review_notes=models.TextField(blank=True)
 created_by=models.ForeignKey('auth.User',null=True,blank=True,on_delete=models.SET_NULL)
 created_at=models.DateTimeField(auto_now_add=True)
 class Meta:ordering=['-created_at'];constraints=[models.UniqueConstraint(fields=['project','device_id','revision'],name='unique_ref_revision')]
 def __str__(self):return f'{self.device_type} · {self.device_id} · rev {self.revision}'
class InspectionSession(models.Model):
 class Status(models.TextChoices):DRAFT='DRAFT';IN_PROGRESS='IN_PROGRESS';COMPLETED='COMPLETED';COMPLETED_WITH_ATTENTION='COMPLETED_WITH_ATTENTION'
 uid=models.CharField(max_length=12,primary_key=True,default=uid,editable=False)
 project=models.ForeignKey(Project,on_delete=models.PROTECT,related_name='inspection_sessions')
 panel_id=models.CharField(max_length=90,blank=True)
 work_order=models.CharField(max_length=120,blank=True)
 status=models.CharField(max_length=32,choices=Status.choices,default=Status.DRAFT)
 operator=models.ForeignKey('auth.User',null=True,blank=True,on_delete=models.SET_NULL,related_name='inspection_sessions')
 notes=models.TextField(blank=True)
 idempotency_key=models.CharField(max_length=64,null=True,blank=True,unique=True)
 created_at=models.DateTimeField(auto_now_add=True)
 started_at=models.DateTimeField(null=True,blank=True)
 completed_at=models.DateTimeField(null=True,blank=True)
 class Meta:ordering=['-created_at']

 def __str__(self):return f'{self.project.code} · {self.uid}'


class InspectionSessionRequirement(models.Model):
 session=models.ForeignKey(InspectionSession,on_delete=models.CASCADE,related_name='requirements')
 reference=models.ForeignKey(GoldenReference,on_delete=models.PROTECT,related_name='session_requirements')
 order=models.PositiveSmallIntegerField(default=1)
 required=models.BooleanField(default=True)
 created_at=models.DateTimeField(auto_now_add=True)
 class Meta:
  ordering=['order','id']
  constraints=[models.UniqueConstraint(fields=['session','reference'],name='unique_session_reference_requirement')]


class Inspection(models.Model):
 class Verdict(models.TextChoices):PENDING='PENDING';RUNNING='RUNNING';PASS='PASS';FAIL='FAIL';REVIEW='REVIEW';ERROR='ERROR'
 uid=models.CharField(max_length=12,primary_key=True,default=uid,editable=False)
 project=models.ForeignKey(Project,on_delete=models.PROTECT,related_name='inspections')
 session=models.ForeignKey(InspectionSession,null=True,blank=True,on_delete=models.PROTECT,related_name='inspections')
 reference=models.ForeignKey(GoldenReference,on_delete=models.PROTECT,related_name='inspections')
 source_image=models.ImageField(upload_to='source/%Y/%m/%d')
 cropped_image=models.ImageField(upload_to='cropped/%Y/%m/%d',blank=True)
 annotated_image=models.ImageField(upload_to='annotated/%Y/%m/%d',blank=True)
 verdict=models.CharField(max_length=8,choices=Verdict.choices,default=Verdict.PENDING)
 provider=models.CharField(max_length=30,default='mock')
 provider_model=models.CharField(max_length=150,blank=True)
 notes=models.TextField(blank=True)
 raw_result=models.JSONField(default=dict)
 reference_snapshot=models.JSONField(default=dict)
 idempotency_key=models.CharField(max_length=64,null=True,blank=True,unique=True)
 roi=models.JSONField(default=dict)
 folder=models.CharField(max_length=260,blank=True)
 error=models.TextField(blank=True)
 created_by=models.ForeignKey('auth.User',null=True,on_delete=models.SET_NULL)
 created_at=models.DateTimeField(auto_now_add=True)
 started_at=models.DateTimeField(null=True,blank=True)
 completed_at=models.DateTimeField(null=True,blank=True)
 class Meta:ordering=['-created_at']
class Finding(models.Model):
 class State(models.TextChoices):MATCH='MATCH';MISMATCH='MISMATCH';REVIEW='REVIEW'
 inspection=models.ForeignKey(Inspection,on_delete=models.CASCADE,related_name='findings')
 kind=models.CharField(max_length=50)
 terminal=models.CharField(max_length=60,blank=True)
 expected=models.CharField(max_length=180,blank=True)
 detected=models.CharField(max_length=180,blank=True)
 state=models.CharField(max_length=9,choices=State.choices)
 issue_code=models.CharField(max_length=60,blank=True)
 bbox=models.JSONField(default=list)
 confidence=models.FloatField(null=True,blank=True)
 priority=models.PositiveSmallIntegerField(default=3)
 detail=models.CharField(max_length=280,blank=True)
 class Meta:ordering=['priority','id']
class ReviewEvent(models.Model):
 inspection=models.ForeignKey(Inspection,on_delete=models.CASCADE,related_name='reviews')
 reviewer=models.ForeignKey('auth.User',on_delete=models.PROTECT)
 decision=models.CharField(max_length=20,choices=[('OPEN','Open'),('CONFIRMED_FAIL','Confirmed fail'),('ACCEPTED','Accepted with documented exception'),('REINSPECT','Reinspection required')])
 reason=models.TextField()
 created_at=models.DateTimeField(auto_now_add=True)
 class Meta:ordering=['-created_at']
