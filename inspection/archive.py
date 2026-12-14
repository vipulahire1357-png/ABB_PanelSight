"""Immutable per-inspection evidence snapshots with unguessable job ID and safe project segments."""
import hashlib,json,os,zipfile
from pathlib import Path
from django.conf import settings
from django.utils.text import slugify

def archive_root():
 p=settings.BASE_DIR/'data'/'projects';p.mkdir(parents=True,exist_ok=True);return p

def output_folder(ins):
 label=slugify(ins.project.code)[:55] or 'project'
 return archive_root()/f'{label}-{ins.project_id}'/'inspections'/ins.uid

def write_archive(ins):
 folder=output_folder(ins);gr=folder/'golden_reference';evidence=folder/'inspection'
 gr.mkdir(parents=True,exist_ok=True);evidence.mkdir(parents=True,exist_ok=True)
 _atomic_json(gr/'reference.json',ins.reference_snapshot)
 info={'inspection_id':ins.uid,'project_id':ins.project_id,'project_code':ins.project.code,'device_id':ins.reference.device_id,'reference_revision':ins.reference.revision,'reference_sha256':ins.reference.reference_hash,'provider':ins.provider,'provider_model':ins.provider_model,'verdict':ins.verdict,'error':ins.error,'roi_xyxy_px':ins.roi,'created_at':ins.created_at.isoformat(),'completed_at':ins.completed_at.isoformat() if ins.completed_at else None,'findings':[{'kind':f.kind,'terminal':f.terminal,'expected':f.expected,'detected':f.detected,'state':f.state,'issue_code':f.issue_code,'bbox_xyxy_px':f.bbox,'confidence':f.confidence} for f in ins.findings.all()],'observations':ins.raw_result}
 _atomic_json(evidence/'inspection.json',info)
 if ins.source_image:
  with ins.source_image.open('rb') as f:_atomic_bytes(evidence/'original'+Path(ins.source_image.name).suffix.lower(),f.read())
 if ins.annotated_image:
  with ins.annotated_image.open('rb') as f:_atomic_bytes(evidence/'annotated.jpg',f.read())
 ins.folder=str(folder.relative_to(settings.BASE_DIR));ins.save(update_fields=['folder'])
 return folder

def _atomic_bytes(path,raw):
 temporary=path.with_name(path.name+'.tmp');temporary.write_bytes(raw);os.replace(temporary,path)
def _atomic_json(path,doc):_atomic_bytes(path,json.dumps(doc,indent=2,ensure_ascii=False).encode('utf-8'))
def archive_zip(folder):
 import io
 output=io.BytesIO()
 with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED) as z:
  for p in sorted(folder.rglob('*')):
   if p.is_file():z.write(p,arcname=str(p.relative_to(folder)).replace('\\','/'))
 output.seek(0);return output
