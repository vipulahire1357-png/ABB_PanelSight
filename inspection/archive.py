"""Immutable per-inspection evidence snapshots with unguessable job ID and safe project segments."""
import hashlib,json,os,tempfile,zipfile
from pathlib import Path
from django.conf import settings
from django.utils.text import slugify

def archive_root():
 p=settings.BASE_DIR/'data'/'projects';p.mkdir(parents=True,exist_ok=True);return p

def output_folder(ins):
 label=slugify(ins.project.code)[:55] or 'project'
 if getattr(ins,'session_id',None):
  session=ins.session
  return archive_root()/f'{label}-{ins.project_id}'/'inspection_sessions'/session.uid/'devices'/ins.uid
 return archive_root()/f'{label}-{ins.project_id}'/'inspections'/ins.uid

def write_archive(ins):
 folder=output_folder(ins);gr=folder/'golden_reference';evidence=folder/'inspection'
 gr.mkdir(parents=True,exist_ok=True);evidence.mkdir(parents=True,exist_ok=True)
 _atomic_json(gr/'reference.json',ins.reference_snapshot)
 info={'inspection_id':ins.uid,'project_id':ins.project_id,'project_code':ins.project.code,'device_id':ins.reference.device_id,'reference_revision':ins.reference.revision,'reference_sha256':ins.reference.reference_hash,'provider':ins.provider,'provider_model':ins.provider_model,'verdict':ins.verdict,'error':ins.error,'roi_xyxy_px':ins.roi,'created_at':ins.created_at.isoformat(),'completed_at':ins.completed_at.isoformat() if ins.completed_at else None,'findings':[{'kind':f.kind,'terminal':f.terminal,'expected':f.expected,'detected':f.detected,'state':f.state,'issue_code':f.issue_code,'bbox_xyxy_px':f.bbox,'confidence':f.confidence} for f in ins.findings.all()],'human_reviews':[{'decision':event.decision,'reviewer':event.reviewer.username,'reason':event.reason,'created_at':event.created_at.isoformat()} for event in ins.reviews.select_related('reviewer').all()],'observations':ins.raw_result}
 _atomic_json(evidence/'inspection.json',info)
 if ins.source_image:
  with ins.source_image.open('rb') as f:_atomic_bytes(evidence/'original'+Path(ins.source_image.name).suffix.lower(),f.read())
 if ins.annotated_image:
  with ins.annotated_image.open('rb') as f:_atomic_bytes(evidence/'annotated.jpg',f.read())
 if ins.cropped_image:
  with ins.cropped_image.open('rb') as f:_atomic_bytes(evidence/'cropped.png',f.read())
 ins.folder=str(folder.relative_to(settings.BASE_DIR));ins.save(update_fields=['folder'])
 return folder

def write_session_archive(session):
 """Write an aggregate report and ensure each completed device has an archive."""
 from .sessions import session_summary
 root=archive_root()/f'{slugify(session.project.code)[:55] or "project"}-{session.project_id}'/'inspection_sessions'/session.uid
 root.mkdir(parents=True,exist_ok=True)
 summary=session_summary(session)
 report={'schema_version':'panelsight.session_report.v1','session_id':session.uid,
  'project':session.project.code,'project_name':session.project.name,'panel_id':session.panel_id,
  'work_order':session.work_order,'operator':session.operator.username if session.operator else None,
  'status':session.status,'created_at':session.created_at.isoformat(),
  'completed_at':session.completed_at.isoformat() if session.completed_at else None,
  'overall_verdict':summary['overall_verdict'],'counts':summary['counts'],
  'required_devices':[{'device_type':item['requirement'].reference.device_type,
   'device_id':item['requirement'].reference.device_id,'verdict':item['verdict'],
   'inspection_id':item['inspection'].uid if item['inspection'] else None,
   'reference_revision':item['requirement'].reference.revision}
   for item in summary['devices']]}
 _atomic_json(root/'session_report.json',report)
 for inspection in session.inspections.select_related('project','reference','session').all():
  if not output_folder(inspection).is_dir():write_archive(inspection)
 return root

def write_reference_archive(reference):
 """Snapshot an immutable Golden Reference revision and its source evidence."""
 label=slugify(reference.project.code)[:55] or 'project'
 device=f"{slugify(reference.device_id)[:60] or 'device'}-{hashlib.sha256(reference.device_id.encode('utf-8')).hexdigest()[:8]}"
 folder=archive_root()/f'{label}-{reference.project_id}'/'golden_references'/device/f'revision-{reference.revision}'
 folder.mkdir(parents=True,exist_ok=True)
 _atomic_json(folder/'reference.json',reference.reference_json)
 _atomic_json(folder/'raw_observation.json',reference.raw_observation)
 _atomic_json(folder/'corrected_observation.json',reference.corrected_observation)
 manifest={'schema_version':'panelsight.reference_archive.v1','project':reference.project.code,
  'device_type':reference.device_type,'device_id':reference.device_id,'title':reference.title,
  'revision':reference.revision,'approved':reference.approved,'approved_by':reference.approved_by,
  'reference_hash':reference.reference_hash,'created_at':reference.created_at.isoformat()}
 _atomic_json(folder/'manifest.json',manifest)
 if reference.generation_job_id:
  for index,item in enumerate(reference.generation_job.images.order_by('id'),1):
   evidence=folder/'images'/f'image-{index:02d}';evidence.mkdir(parents=True,exist_ok=True)
   for field,name in ((item.image,'original'),(item.cropped_image,'crop'),(item.annotated_image,'annotated')):
    if field:
     with field.open('rb') as source:_atomic_bytes(evidence/f'{name}{Path(field.name).suffix.lower()}',source.read())
     if name=='original':_atomic_json(evidence/'observation.json',item.observation)
 return folder

def write_reference_job_archive(job, observations=None):
 label=slugify(job.project.code)[:55] or 'project'
 folder=archive_root()/f'{label}-{job.project_id}'/'reference_drafts'/job.uid
 folder.mkdir(parents=True,exist_ok=True)
 _atomic_json(folder/'observations.json',observations if observations is not None else job.observations)
 manifest={'schema_version':'panelsight.reference_draft_archive.v1','job_id':job.uid,
  'project':job.project.code,'title':job.title,'device_type':job.device_type,'device_id':job.device_id,
  'status':job.status,'provider':job.provider,'provider_model':job.provider_model,
  'created_at':job.created_at.isoformat(),'completed_at':job.completed_at.isoformat() if job.completed_at else None}
 _atomic_json(folder/'manifest.json',manifest)
 for index,item in enumerate(job.images.order_by('id'),1):
  target=folder/'images'/f'image-{index:02d}';target.mkdir(parents=True,exist_ok=True)
  for field,name in ((item.image,'original'),(item.cropped_image,'crop'),(item.annotated_image,'annotated')):
   if field:
    with field.open('rb') as source:_atomic_bytes(target/f'{name}{Path(field.name).suffix.lower()}',source.read())
    if name=='original':_atomic_json(target/'observation.json',item.observation)
 return folder

def _atomic_bytes(path,raw):
 fd,name=tempfile.mkstemp(prefix=path.name+'.',suffix='.tmp',dir=path.parent)
 try:
  with os.fdopen(fd,'wb') as stream:stream.write(raw)
  os.replace(name,path)
 finally:
  if os.path.exists(name):os.unlink(name)
def _atomic_json(path,doc):_atomic_bytes(path,json.dumps(doc,indent=2,ensure_ascii=False).encode('utf-8'))
def archive_zip(folder):
 import io
 output=io.BytesIO()
 with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED) as z:
  for p in sorted(folder.rglob('*')):
   if p.is_file():z.write(p,arcname=str(p.relative_to(folder)).replace('\\','/'))
 output.seek(0);return output
