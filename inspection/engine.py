"""Isolation layer: deterministic comparison and non-fabricating vision adapters.
The real API mode is experimental pending ABB gateway validation and plant acceptance.
"""
import hashlib,io,json,os,re,time
from pathlib import Path
import cv2
import httpx
import numpy as np
from PIL import Image,ImageDraw,ImageOps
from django.conf import settings
from django.core.files.base import ContentFile
from django.utils import timezone
from .models import Finding

def reference_hash(doc):return hashlib.sha256(json.dumps(doc,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def parse_roi(raw,width,height):
 try:
  data=json.loads(raw) if raw else None
  if data is None:return (0,0,width,height)
  if not isinstance(data,list) or len(data)!=4:raise ValueError()
  x1,y1,x2,y2=[int(round(float(v))) for v in data]
  if not (0<=x1<x2<=width and 0<=y1<y2<=height):raise ValueError()
  return (x1,y1,x2,y2)
 except (ValueError,TypeError,OverflowError):raise ValueError('ROI must contain four valid original-image pixel coordinates')

def validate_observations(payload,width,height):
 if not isinstance(payload,dict) or not isinstance(payload.get('detections'),list):raise ValueError('Expected JSON object with detections array')
 if type(payload.get('coverage_complete',False)) is not bool:raise ValueError('coverage_complete must be boolean')
 clean=[]
 for item in payload['detections']:
  if not isinstance(item,dict):raise ValueError('Invalid detection record')
  kind=item.get('type');label=item.get('text','')
  if kind not in ('device','device_id_label','ferrule'):raise ValueError('Unexpected detection type')
  if not isinstance(label,str) or len(label)>200:raise ValueError('Invalid detection text')
  b=item.get('bbox_xyxy_px')
  if b is not None:
   if not isinstance(b,list) or len(b)!=4 or not all(type(x) in (int,float) for x in b):raise ValueError('Invalid box')
   b=[int(round(v)) for v in b]
   if not (0<=b[0]<b[2]<=width and 0<=b[1]<b[3]<=height):raise ValueError('Out of frame box')
  terminal=item.get('terminal_id')
  if terminal is not None and (not isinstance(terminal,str) or len(terminal)>80):raise ValueError('Invalid terminal')
  confidence=item.get('confidence')
  if confidence is not None and (type(confidence) not in (float,int) or not 0<=confidence<=1):raise ValueError('Invalid confidence')
  clean.append({'type':kind,'text':label.strip(),'bbox_xyxy_px':b or [],'terminal_id':terminal or '', 'confidence':confidence})
 if len(clean)>250:raise ValueError('Too many detections')
 return {'detections':clean,'coverage_complete':payload.get('coverage_complete',False)}

def mock_detect(reference,image,scenario):
 """Demo-only ground-truth generator; not real image inference."""
 specs=reference['terminals'];d=[{'type':'device_id_label','text':reference['device_id'],'bbox_xyxy_px':[35,24,180,65],'confidence':1.0}]
 for n,s in enumerate(specs):
  x=38+(n%4)*115;y=105+(n//4)*80
  label=s['expected_ferrule']
  if scenario=='mismatch' and n==0:label='-WRONG-FERRULE'
  if scenario=='unreadable' and n==0:label=''
  d.append({'type':'ferrule','text':label,'terminal_id':s['terminal_id'],'bbox_xyxy_px':[x,y,x+100,y+34],'confidence':1.0})
 if scenario=='extra':d.append({'type':'ferrule','text':'-UNEXPECTED','terminal_id':'EXTRA','bbox_xyxy_px':[36,220,136,251],'confidence':1.0})
 return {'detections':d,'coverage_complete':True}

def api_detect(image_bytes,provider):
 if provider!='abby':raise ValueError('Only Abby is configured for live use in this edition')
 key=os.getenv('ABBY_API_KEY','').strip()
 if not key:raise RuntimeError('ABBY_API_KEY is missing. Configure .env or use demo mode.')
 base=os.getenv('ABBY_BASE_URL','https://api.abby.abb.com').rstrip('/')
 path=os.getenv('ABBY_CHAT_PATH','/api/v1/chat/completions')
 if not base.startswith('https://'):raise RuntimeError('ABB gateway must use HTTPS')
 url=base+('/'+path.lstrip('/'))
 import base64
 encoded=base64.b64encode(image_bytes).decode()
 image_format=os.getenv('ABBY_IMAGE_FORMAT','abby_file')
 if image_format=='abby_file':image_url=encoded
 elif image_format=='data_url':image_url='data:image/jpeg;base64,'+encoded
 else:raise RuntimeError('Unsupported ABB image format')
 prompt=('Read electrical control panel image objectively. Respond with JSON only: '
  '{"detections":[{"type":"device_id_label|device|ferrule","text":"literal visible printed text or empty",'
  '"terminal_id":"visible physical terminal ID if visually certain, otherwise empty",'
  '"bbox_xyxy_px":[x1,y1,x2,y2],"confidence":0.0}],"coverage_complete":false}. '
  'Coordinates must be XYXY in THIS IMAGE pixels. Include every visible device ID and ferrule. '
  'Never infer a label from expected values. Never invent terminal associations from proximity. '
  'Set coverage_complete true only when the entire relevant terminal region is visible and readable.')
 model=os.getenv('ABBY_MODEL','').strip()
 if not model:raise RuntimeError('ABBY_MODEL must be configured')
 headers={os.getenv('ABBY_AUTH_HEADER','Authorization'):(os.getenv('ABBY_AUTH_SCHEME','Bearer')+' '+key).strip()}
 body={'model':model,'messages':[{'role':'user','content':[{'type':'text','text':prompt},{'type':'image_url','image_url':{'url':image_url}}]}],'response_format':{'type':'json_object'}}
 timeout=min(max(int(os.getenv('PANEL_REQUEST_TIMEOUT','90')),5),180)
 with httpx.Client(timeout=timeout,verify=True,follow_redirects=False) as client:
  response=client.post(url,headers=headers,json=body)
  response.raise_for_status();data=response.json()
 try:content=data['choices'][0]['message']['content']
 except (KeyError,IndexError,TypeError):raise ValueError('Abby returned unsupported response format')
 if not isinstance(content,str):raise ValueError('Abby returned non-text response')
 return json.loads(content)

def evaluate(reference,observed):
 """Favor REVIEW over falsely proving a connection from pixel proximity."""
 specs=reference['terminals'];detections=observed['detections'];findings=[];covered=observed['coverage_complete']
 ids=[d for d in detections if d['type']=='device_id_label']
 if not ids:
  findings.append(dict(kind='Device ID',terminal='',expected=reference['device_id'],detected='',state='REVIEW',issue_code='DEVICE_ID_NOT_OBSERVED',bbox=[],confidence=None,priority=0,detail='Device ID not verified.'))
 else:
  d=ids[0];m=d['text']==reference['device_id'];readable=bool(d['text']);conf=d['confidence'];verified=conf is None or conf>=0.75
  state='MATCH' if m and verified else 'MISMATCH' if readable and verified else 'REVIEW'
  findings.append(dict(kind='Device ID',terminal='',expected=reference['device_id'],detected=d['text'],state=state,issue_code='' if state=='MATCH' else 'WRONG_DEVICE_ID' if state=='MISMATCH' else 'DEVICE_ID_UNCERTAIN',bbox=d['bbox_xyxy_px'],confidence=conf,priority=0 if state!='MATCH' else 3,detail=''))
  if len(ids)>1:findings.append(dict(kind='Device ID',terminal='',expected='Single device ID',detected=f'{len(ids)} candidates',state='REVIEW',issue_code='MULTIPLE_DEVICE_IDS',bbox=[],confidence=None,priority=0,detail='Ambiguous device identity.'))
 by_terminal={}
 for d in detections:
  if d['type']=='ferrule' and d['terminal_id']:by_terminal.setdefault(d['terminal_id'],[]).append(d)
 expected_ids={s['terminal_id'] for s in specs}
 for s in specs:
  term=s['terminal_id'];expected=s['expected_ferrule'];candidates=by_terminal.get(term,[])
  if not candidates:
   findings.append(dict(kind='Ferrule',terminal=term,expected=expected,detected='',state='REVIEW',issue_code='TERMINAL_NOT_VERIFIED',bbox=[],confidence=None,priority=0,detail='Terminal-to-ferrule assignment not visually established.'))
   continue
  if len(candidates)>1:
   findings.append(dict(kind='Ferrule',terminal=term,expected=expected,detected=', '.join(v['text'] for v in candidates),state='REVIEW',issue_code='AMBIGUOUS_TERMINAL',bbox=[],confidence=None,priority=0,detail='Multiple observed labels for one terminal.'))
   continue
  d=candidates[0];found=d['text'];conf=d['confidence'];verified=conf is None or conf>=0.75
  state='MATCH' if found==expected and verified else 'MISMATCH' if found and verified else 'REVIEW'
  issue='' if state=='MATCH' else 'INCORRECT_FERRULE_ID' if state=='MISMATCH' else 'UNREADABLE_OR_UNCERTAIN'
  findings.append(dict(kind='Ferrule',terminal=term,expected=expected,detected=found,state=state,issue_code=issue,bbox=d['bbox_xyxy_px'],confidence=conf,priority=0 if state!='MATCH' else 3,detail=''))
 for d in detections:
  if d['type']=='ferrule' and d['terminal_id'] and d['terminal_id'] not in expected_ids:
   state='MISMATCH' if covered and d['text'] and (d['confidence'] is None or d['confidence']>=0.75) else 'REVIEW'
   findings.append(dict(kind='Ferrule',terminal=d['terminal_id'],expected='Not in reference',detected=d['text'],state=state,issue_code='EXTRA_FERRULE_CANDIDATE',bbox=d['bbox_xyxy_px'],confidence=d['confidence'],priority=0,detail='Unexpected candidate; physical connection requires confirmation.'))
 unknown=[d for d in detections if d['type']=='ferrule' and not d['terminal_id']]
 for d in unknown:findings.append(dict(kind='Ferrule',terminal='',expected='Association required',detected=d['text'],state='REVIEW',issue_code='UNASSIGNED_FERRULE',bbox=d['bbox_xyxy_px'],confidence=d['confidence'],priority=0,detail='OCR found text but terminal cannot be established.'))
 if not covered:findings.append(dict(kind='Coverage',terminal='',expected='Complete view',detected='Partial/uncertain',state='REVIEW',issue_code='INCOMPLETE_COVERAGE',bbox=[],confidence=None,priority=0,detail='Some required regions may not be visible.'))
 # FAIL if verified mismatch, but NEVER PASS with any uncertain observations.
 verdict='FAIL' if any(x['state']=='MISMATCH' for x in findings) else 'REVIEW' if any(x['state']=='REVIEW' for x in findings) or not findings else 'PASS'
 return verdict,findings

def annotate(source_bytes,findings,roi):
 img=Image.open(io.BytesIO(source_bytes));img=img.convert('RGB');draw=ImageDraw.Draw(img);x0,y0,_,_=roi
 for f in findings:
  b=f.get('bbox') or []
  if not b:continue
  x1,y1,x2,y2=[v+o for v,o in zip(b,(x0,y0,x0,y0))]
  color='#D41E2A' if f['state']=='MISMATCH' else '#D18A00' if f['state']=='REVIEW' else '#23985D'
  draw.rectangle((x1,y1,x2,y2),outline=color,width=2)
  if f['state']!='MATCH':
   text=f['issue_code'].replace('_',' ')[:30]
   top=max(0,y1-17);draw.rectangle((x1,top,x1+min(220,len(text)*7+8),y1),fill=color);draw.text((x1+3,top+2),text,fill='white')
 output=io.BytesIO();img.save(output,'JPEG',quality=92);return output.getvalue()

def run_inspection(ins):
 from panelsight.config import load_settings
 from panelsight.domain.reference import GoldenReference
 from panelsight.inspection.pipeline import InspectionPipeline
 from pathlib import Path
 from django.db import transaction
 import hashlib, shutil
 from .archive import output_folder
 ins.reference_snapshot=ins.reference.reference_json
 try:
  cfg=load_settings(overrides={'output_dir':output_folder(ins)/'inspection'/'engine'})
  ins.provider=cfg.vision_provider
  if not cfg.simulated and os.getenv('PANEL_ALLOW_PROVIDER_UPLOAD','false').lower()!='true':
   raise ValueError('Provider uploads require explicit IT authorization')
  if cfg.simulated and not settings.DEBUG:raise ValueError('Mock requires local development mode')
  ref=GoldenReference.model_validate(ins.reference_snapshot)
  if cfg.vision_provider!='mock' and not ref.is_approved:raise ValueError('Live inspection requires approved reference')
  source=Path(ins.source_image.path)
  if cfg.simulated:
   # Only use bundled truth for an exact byte-for-byte sample match.
   for sample in (settings.BASE_DIR/'sample_images').glob('*.png'):
    if hashlib.sha256(sample.read_bytes()).digest()==hashlib.sha256(source.read_bytes()).digest():
     shutil.copyfile(sample.with_suffix('.truth.json'),source.with_suffix('.truth.json'));break
  pipe=InspectionPipeline(cfg)
  specs=None
  if isinstance(ins.roi,list) and ins.roi and isinstance(ins.roi[0],dict):specs=ins.roi
  elif isinstance(ins.roi,list) and len(ins.roi)==4:
   # A single user ROI limits evidence to that region, never claims full coverage.
   specs=[{'roi_type':'general','bbox':ins.roi}]
  prep=pipe.prepare([source],ref,operator_id='user-'+str(ins.created_by_id or 0),project_id='project-'+str(ins.project_id),panel_id='panel-'+str(ins.project_id),inspection_id=ins.uid,rois=specs)
  result=pipe.run(prep)
  ins.raw_result=result.model_dump(mode='json');ins.verdict=result.verdict.value;ins.provider_model=result.model
  findings=[]
  for c in result.checks:
   state=c.result if c.result in ('MATCH','MISMATCH') else 'REVIEW'
   boxes=[e.bbox_xyxy_px for e in c.evidence if e.bbox_xyxy_px]
   findings.append(dict(kind=c.check_type,terminal=c.terminal_id or c.row_id or '',expected=c.expected or '',detected=c.detected or '',state=state,issue_code=','.join(x.value for x in c.issue_codes)[:60],bbox=boxes[0] if boxes else [],priority={'MISMATCH':0,'REVIEW':1,'MATCH':3}[state],detail=''))
  for issue in result.issues:
   if issue.check_id and any(c.check_id==issue.check_id for c in result.checks):continue
   boxes=[e.bbox_xyxy_px for e in issue.evidence if e.bbox_xyxy_px]
   findings.append(dict(kind='Issue',terminal='',expected='',detected='',state='REVIEW',issue_code=issue.code.value,bbox=boxes[0] if boxes else [],priority=1,detail=issue.message[:280]))
  with transaction.atomic():
   Finding.objects.bulk_create([Finding(inspection=ins,**f) for f in findings])
   img=ImageOps.exif_transpose(Image.open(source)).convert('RGB');draw=ImageDraw.Draw(img)
   for f in findings:
    if f['state']!='MATCH' and f['bbox']:draw.rectangle(tuple(f['bbox']),outline='#D41E2A' if f['state']=='MISMATCH' else '#D18A00',width=3)
   ins.annotated_image.save(f'{ins.uid}.jpg',ContentFile(_jpeg(img)),save=False)
 except Exception as exc:
  ins.verdict='ERROR';ins.error=f'{type(exc).__name__}: {exc}'[:750]
 ins.completed_at=timezone.now();ins.save();return ins

def _jpeg(im):
 buf=io.BytesIO();im.save(buf,'JPEG',quality=94);return buf.getvalue()
