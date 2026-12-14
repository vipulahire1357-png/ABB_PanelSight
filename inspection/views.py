import io,json,hashlib,os
import uuid
from pathlib import Path
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError,transaction
from django.db.models import Count,Q
from django.http import FileResponse,Http404,HttpResponse,JsonResponse
from django.shortcuts import get_object_or_404,redirect,render
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import Project,GoldenReference,Inspection,Finding,ReviewEvent,ReferenceGenerationJob,ReferenceImage,DeviceType,Device,ReferenceReviewEvent,ReferenceGenerationReview,InspectionSession,InspectionSessionRequirement
from .forms import ProjectForm,ReferenceForm,InspectionForm,ReviewForm,ReferenceGenerationForm,InspectionSessionForm
from .engine import parse_roi
from .archive import write_archive,output_folder,archive_zip,write_session_archive
from .sessions import session_summary,refresh_session_status

def context(page,**values):
 stats={'projects':Project.objects.count(),'references':GoldenReference.objects.filter(approved=True).count(),'inspections':Inspection.objects.count(),'attention':Inspection.objects.filter(verdict__in=['FAIL','REVIEW','ERROR']).count()}
 return {'active':page,'stats':stats,**values}
@login_required
def setup(request):
 revise_id=request.GET.get('revise')
 existing=GoldenReference.objects.filter(pk=revise_id).first() if revise_id and revise_id.isdecimal() else None
 initial={}
 if existing: initial={'project':existing.project_id,'device_type':existing.device_type,'device_id':existing.device_id,'reading_order':existing.reference_json.get('reading_order','left_to_right')}
 existing_terminals=[{'terminal_id':v.get('terminal_id') or '', 'expected_ferrule':v['expected_ferrule'],'side':r['row_id']} for r in existing.reference_json.get('rows',[]) for v in r['positions']] if existing else []
 return render(request,'inspection/setup.html',context('setup',existing_terminals=existing_terminals,project_form=ProjectForm(),ref_form=ReferenceForm(initial=initial),generation_form=ReferenceGenerationForm(initial={'submission_key':uuid.uuid4().hex}),revised=existing,projects=Project.objects.all(),references=GoldenReference.objects.select_related('project').all()[:100],reference_jobs=ReferenceGenerationJob.objects.select_related('project').all()[:20]))

@login_required
@require_POST
def generate_reference(request):
 form=ReferenceGenerationForm(request.POST,request.FILES)
 if not form.is_valid():
  messages.error(request,'Reference setup: '+json.dumps(form.errors.get_json_data()));return redirect('setup')
 d=form.cleaned_data
 existing=ReferenceGenerationJob.objects.filter(idempotency_key=d['submission_key']).first()
 if existing:return redirect('reference_review',uid=existing.uid)
 try:
  from PIL import Image,ImageOps
  uploaded=d['image'];uploaded.seek(0)
  with Image.open(uploaded) as im:
   im=ImageOps.exif_transpose(im);width,height=im.size
  roi=parse_roi(json.dumps(d['roi_json']),width,height)
  uploaded.seek(0);digest=hashlib.sha256(uploaded.read()).hexdigest();uploaded.seek(0)
  with transaction.atomic():
   device_type,_=DeviceType.objects.get_or_create(name=d['device_type'].strip())
   device_id=d['device_id'].strip()
   if device_id:
    device=Device.objects.filter(project=d['project'],device_id=device_id).first()
    if device and device.device_type.name!=device_type.name:
     raise ValueError('This device ID is already registered under another device class in the project.')
   job=ReferenceGenerationJob.objects.create(project=d['project'],title=d['title'].strip(),device_type=device_type.name,
    device_id=device_id,roi={'bbox':list(roi)},created_by=request.user,status='QUEUED',idempotency_key=d['submission_key'])
   ReferenceImage.objects.create(job=job,image=uploaded,original_name=Path(uploaded.name).name[:255],
    width=width,height=height,sha256=digest)
  messages.success(request,'Reference extraction queued. No provider request is made until the confirmed crop is processed by the worker.')
 except IntegrityError as exc:
  existing=ReferenceGenerationJob.objects.filter(idempotency_key=d['submission_key']).first()
  if existing:return redirect('reference_review',uid=existing.uid)
  messages.error(request,'Reference setup could not be saved because its device record conflicts with an existing project record.')
  return redirect('setup')
 except Exception as exc:
  messages.error(request,'Reference setup failed: '+f'{type(exc).__name__}: {exc}'[:750])
  return redirect('setup')
 return redirect('reference_review',uid=job.uid)

@login_required
def reference_review(request,uid):
 job=get_object_or_404(ReferenceGenerationJob.objects.prefetch_related('images'),pk=uid)
 if request.method=='POST':
  if not request.user.is_staff:return HttpResponse('Administrator access required.',status=403)
  if job.status!='NEEDS_REVIEW':return HttpResponse('Reference generation is not ready for review.',status=409)
  observations=job.observations.get('observations',[]);changes=[]
  retained=[]
  for item in observations:
   key=item['id'];before=(item.get('text'),item.get('terminal_id'),item.get('assignment_status'),item.get('side','upper'))
   if request.POST.get('exclude_'+key)=='on':
    changes.append({'id':key,'before':before,'after':'EXCLUDED'});continue
   item['text']=request.POST.get('text_'+key,'')[:64].strip()
   item['terminal_id']=request.POST.get('terminal_'+key,'')[:64].strip()
   item['assignment_status']='ADMIN_CONFIRMED' if item.get('kind')=='ferrule' and request.POST.get('verified_'+key)=='on' else 'UNVERIFIED'
   item['side']=request.POST.get('side_'+key,'upper') if request.POST.get('side_'+key) in ('upper','lower') else 'upper'
   changes.append({'id':key,'before':before,'after':(item['text'],item['terminal_id'],item['assignment_status'],item['side'])})
   retained.append(item)
  observations=retained
  note=request.POST.get('review_note','')[:2000]
  confirmed_device_id=request.POST.get('confirmed_device_id','').strip()[:100]
  action=request.POST.get('action','save')
  job.observations['observations']=observations;job.observations['review_note']=note
  if confirmed_device_id:job.device_id=confirmed_device_id
  job.save(update_fields=['observations','device_id'])
  ReferenceGenerationReview.objects.create(job=job,reviewer=request.user,action=action.upper()[:30],changes={'observations':changes},note=note)
  if action=='approve':
   selected=[x for x in observations if x.get('kind')=='ferrule' and x.get('text') and x.get('terminal_id') and x.get('assignment_status')=='ADMIN_CONFIRMED']
   ids=[x['terminal_id'] for x in selected]
   if not job.device_id:
    messages.error(request,'Enter and confirm the device ID before approval.')
   elif not selected or len(set(ids))!=len(ids):
    messages.error(request,'Approval needs at least one unique ferrule-to-terminal assignment confirmed by an administrator.')
   else:
    rows=[]
    for side in ('upper','lower'):
     items=[x for x in selected if x.get('side','upper')==side]
     items.sort(key=lambda x:(x['image_index'],x['bbox_xyxy_px'][0]))
     if items:rows.append({'row_id':side,'roi_type':side+'_terminal_row','reading_order':'left_to_right','terminal_identity_basis':'terminal_marking','required_checks':['ferrule_label','terminal_assignment','sequence'],'positions':[{'position':i,'terminal_id':x['terminal_id'],'expected_ferrule':x['text']} for i,x in enumerate(items,1)]})
    refdoc={'schema_version':'panelsight.reference.v1','reference_id':job.device_id[:64],'revision':'1','approval':{'status':'approved','approved_by':request.user.username,'approved_at':timezone.now().isoformat(),'document_ref':note or f'PanelSight image review {job.uid}'},'device':{'device_type':job.device_type,'device_id_label':job.device_id},'rows':rows,'required_coverage':['device','device_id']+[r['roi_type'] for r in rows]}
    latest=GoldenReference.objects.filter(project=job.project,device_id=job.device_id).order_by('-revision').first();revision=latest.revision+1 if latest else 1;refdoc['revision']=str(revision)
    from panelsight.domain.reference import GoldenReference as NativeReference
    try:
     validated=NativeReference.model_validate(refdoc).model_dump(mode='json')
     with transaction.atomic():
      if latest:latest.approved=False;latest.save(update_fields=['approved'])
      device_type,_=DeviceType.objects.get_or_create(name=job.device_type)
      device,created=Device.objects.get_or_create(project=job.project,device_id=job.device_id,defaults={'device_type':device_type})
      if not created and device.device_type_id!=device_type.pk:raise ValueError('This device ID is registered under another class in this project.')
      raw=job.observations.get('canonical_observations',[])
      corrected={'schema_version':'panelsight.reference_corrections.v1','observation_ids':[x['id'] for x in observations],
       'confirmed_device_id':job.device_id,'assignments':[{'candidate_id':x['id'],'text':x['text'],'terminal_id':x['terminal_id'],'side':x['side'],'status':x['assignment_status']} for x in selected],
       'review_note':note}
      ref=GoldenReference.objects.create(project=job.project,device_type=job.device_type,device_id=job.device_id,title=job.title,revision=revision,reference_json=validated,raw_observation=raw,corrected_observation=corrected,reference_hash=NativeReference.model_validate(validated).content_hash(),approved=True,approved_by=request.user.username,created_by=request.user,generation_job=job,review_notes=note)
      ReferenceReviewEvent.objects.create(reference=ref,reviewer=request.user,action='APPROVED',changes={'observations':changes},note=note)
     from .archive import write_reference_archive
     write_reference_archive(ref)
     messages.success(request,f'Golden Reference revision {revision} approved and activated.')
     return redirect('setup')
    except ValueError as exc:messages.error(request,'Reference validation failed: '+str(exc))
  else:
   messages.success(request,'Review corrections saved.')
   if action!='approve':return redirect('reference_review',uid=uid)
 return render(request,'inspection/reference_review.html',context('setup',job=job,images=job.images.all(),observations=job.observations.get('observations',[]),is_admin=request.user.is_staff))
@login_required
@require_POST
def create_project(request):
 if not request.user.is_staff:
  messages.error(request,'Only a designated engineering administrator may create projects.');return redirect('setup')
 form=ProjectForm(request.POST)
 if form.is_valid():
  form.save();messages.success(request,'Project created. Next, add a device Golden Reference.')
 else:messages.error(request,'Project: '+json.dumps(form.errors.get_json_data()))
 return redirect('setup')
@login_required
@require_POST
def create_reference(request):
 if not request.user.is_staff:
  messages.error(request,'Only a designated engineering administrator may edit and approve references.');return redirect('setup')
 form=ReferenceForm(request.POST)
 if form.is_valid():
  d=form.cleaned_data
  refdoc={'schema':'panelsight.golden_reference.v1','device_id':d['device_id'],'device_type':d['device_type'],'reading_order':d['reading_order'],'terminals':d['terminals'],'approved':d['approval']}
  with transaction.atomic():
   latest=GoldenReference.objects.select_for_update().filter(project=d['project'],device_id=d['device_id']).order_by('-revision').first()
   revision=(latest.revision+1) if latest else 1
   from panelsight.domain.reference import GoldenReference as NativeReference
   rows=[]
   for side in ('upper','lower'):
    items=[x for x in d['terminals'] if x['side']==side]
    if items:rows.append({'row_id':side,'roi_type':side+'_terminal_row','reading_order':d['reading_order'],'terminal_identity_basis':'terminal_marking','required_checks':['ferrule_label','terminal_assignment','sequence'],'positions':[{'position':i+1,'terminal_id':x['terminal_id'],'expected_ferrule':x['expected_ferrule']} for i,x in enumerate(items)]})
   refdoc={'schema_version':'panelsight.reference.v1','reference_id':d['device_id'][:64],'revision':str(revision),'device':{'device_type':d['device_type'],'device_id_label':d['device_id']},'approval':{'status':'approved' if d['approval'] else 'draft','approved_by':request.user.username if d['approval'] else None,'approved_at':timezone.now().isoformat() if d['approval'] else None,'document_ref':d['document_ref'] if d['approval'] else None},'rows':rows,'required_coverage':['device','device_id']+[r['roi_type'] for r in rows]}
   try:refdoc=NativeReference.model_validate(refdoc).model_dump(mode='json')
   except ValueError as e:
    messages.error(request,str(e));return redirect('setup')
   obj=GoldenReference.objects.create(project=d['project'],device_type=d['device_type'],device_id=d['device_id'],revision=revision,reference_json=refdoc,reference_hash=NativeReference.model_validate(refdoc).content_hash(),approved=d['approval'],approved_by=request.user.username if d['approval'] else '',created_by=request.user)
  from .archive import write_reference_archive
  write_reference_archive(obj)
  messages.success(request,f'{obj.device_type} / {obj.device_id} revision {revision} created. '+('Approved.' if obj.approved else 'Awaiting approval.'))
 else:messages.error(request,'Reference: '+json.dumps(form.errors.get_json_data()))
 return redirect('setup')

@login_required
@require_POST
def start_session(request):
 form=InspectionSessionForm(request.POST)
 if not form.is_valid():
  messages.error(request,'Inspection session: '+json.dumps(form.errors.get_json_data()));return redirect('prepare')
 data=form.cleaned_data
 existing=InspectionSession.objects.filter(idempotency_key=data['submission_key']).first()
 if existing:return redirect('session_detail',uid=existing.uid)
 try:
  with transaction.atomic():
   session=InspectionSession.objects.create(project=data['project'],panel_id=data['panel_id'],work_order=data['work_order'],operator=request.user,idempotency_key=data['submission_key'])
   InspectionSessionRequirement.objects.bulk_create([
    InspectionSessionRequirement(session=session,reference=reference,order=index)
    for index,reference in enumerate(data['references'],1)
   ])
 except IntegrityError:
  existing=InspectionSession.objects.filter(idempotency_key=data['submission_key']).first()
  if existing:return redirect('session_detail',uid=existing.uid)
  raise
 messages.success(request,f'Inspection session {session.uid} created with {session.requirements.count()} required device references.')
 from django.urls import reverse
 return redirect(f"{reverse('prepare')}?session_id={session.uid}")

@login_required
def session_detail(request,uid):
 session=get_object_or_404(InspectionSession.objects.select_related('project','operator'),pk=uid)
 return render(request,'inspection/session_detail.html',context('history',session=session,summary=session_summary(session)))

@login_required
@require_POST
def finish_session(request,uid):
 session=get_object_or_404(InspectionSession,pk=uid)
 if not request.user.is_staff and session.operator_id not in (None,request.user.pk):
  return HttpResponse('This session belongs to another operator.',status=403)
 summary=refresh_session_status(session,finish_incomplete=True)
 if summary['pending_count']:
  messages.warning(request,f"Session closed with {summary['pending_count']} required device inspections incomplete.")
 else:
  messages.success(request,'Inspection session completed with its recorded results.')
 return redirect('session_detail',uid=uid)

@login_required
def session_report(request,uid):
 session=get_object_or_404(InspectionSession.objects.select_related('project','operator'),pk=uid)
 write_session_archive(session)
 summary=session_summary(session)
 report={'schema_version':'panelsight.session_report.v1','session_id':session.uid,'project':session.project.code,
  'project_name':session.project.name,'panel_id':session.panel_id,'work_order':session.work_order,
  'operator':session.operator.username if session.operator else None,'status':session.status,
  'created_at':session.created_at.isoformat(),'completed_at':session.completed_at.isoformat() if session.completed_at else None,
  'overall_verdict':summary['overall_verdict'],'counts':summary['counts'],'required_devices':[
   {'reference_id':item['requirement'].reference_id,'device_type':item['requirement'].reference.device_type,
    'device_id':item['requirement'].reference.device_id,'verdict':item['verdict'],
    'inspection_id':item['inspection'].uid if item['inspection'] else None,
    'reference_revision':item['requirement'].reference.revision,
    'provider':item['inspection'].provider if item['inspection'] else None,
    'error':item['inspection'].error if item['inspection'] else None,
    'completed_at':item['inspection'].completed_at.isoformat() if item['inspection'] and item['inspection'].completed_at else None,
    'finding_count':item['inspection'].findings.count() if item['inspection'] else 0,
    'findings':[{'kind':finding.kind,'terminal':finding.terminal,'expected':finding.expected,
     'detected':finding.detected,'state':finding.state,'issue_code':finding.issue_code,
     'bbox_xyxy_px':finding.bbox,'detail':finding.detail}
     for finding in item['inspection'].findings.all()] if item['inspection'] else [],
    'evidence_archive':item['inspection'].folder if item['inspection'] else None}
   for item in summary['devices']]}
 response=HttpResponse(json.dumps(report,indent=2),content_type='application/json')
 response['Content-Disposition']=f'attachment; filename="PanelSight_Session_{session.uid}.json"'
 return response

@login_required
def session_export(request,uid):
 session=get_object_or_404(InspectionSession.objects.select_related('project','operator'),pk=uid)
 folder=write_session_archive(session)
 return FileResponse(archive_zip(folder),as_attachment=True,filename=f'PanelSight_Session_{uid}.zip',content_type='application/zip')

@login_required
def session_files(request,uid):
 session=get_object_or_404(InspectionSession.objects.select_related('project'),pk=uid)
 root=write_session_archive(session).resolve()
 relative=request.GET.get('path','').strip().replace('\\','/')
 target=(root/relative).resolve()
 if target!=root and root not in target.parents:raise Http404()
 if not target.exists() or not target.is_dir():raise Http404()
 entries=[]
 for item in sorted(target.iterdir(),key=lambda p:(p.is_file(),p.name.casefold())):
  rel=item.relative_to(root).as_posix()
  entries.append({'name':item.name,'path':rel,'is_dir':item.is_dir(),'size':item.stat().st_size if item.is_file() else None})
 parent=Path(relative).parent.as_posix() if relative else ''
 if parent=='.':parent=''
 return render(request,'inspection/session_files.html',context('history',session=session,current_path=relative,parent_path=parent,entries=entries))

@login_required
def session_file(request,uid):
 session=get_object_or_404(InspectionSession.objects.select_related('project'),pk=uid)
 root=write_session_archive(session).resolve()
 relative=request.GET.get('path','').strip().replace('\\','/')
 target=(root/relative).resolve()
 if target==root or root not in target.parents or not target.is_file():raise Http404()
 try:return FileResponse(target.open('rb'),as_attachment=True,filename=target.name)
 except OSError:raise Http404()

@login_required
def prepare(request):
 session_id=request.GET.get('session_id','')
 session=get_object_or_404(InspectionSession.objects.select_related('project'),pk=session_id) if session_id else None
 references=(GoldenReference.objects.filter(approved=True,session_requirements__session=session).select_related('project').distinct()
             if session else GoldenReference.objects.filter(approved=True).select_related('project'))
 projects=Project.objects.filter(pk=session.project_id) if session else Project.objects.all()
 initial={'project':session.project_id,'session_id':session.uid} if session else {}
 form=InspectionForm(initial={**initial,'submission_key':uuid.uuid4().hex})
 return render(request,'inspection/prepare.html',context('prepare',form=form,projects=projects,references=references,
  session=session,session_summary=session_summary(session) if session else None,session_form=InspectionSessionForm(initial={'submission_key':uuid.uuid4().hex})))
@login_required
@require_POST
def inspect(request):
 form=InspectionForm(request.POST,request.FILES)
 if not form.is_valid():
  messages.error(request,'Inspection setup: '+json.dumps(form.errors.get_json_data()));return redirect('prepare')
 d=form.cleaned_data
 existing=Inspection.objects.filter(idempotency_key=d['submission_key']).first()
 if existing:return redirect('result_detail',uid=existing.uid)
 session=get_object_or_404(InspectionSession,pk=d['session_id']) if d['session_id'] else None
 if session:
  if not request.user.is_staff and session.operator_id not in (None,request.user.pk):
   return HttpResponse('This session belongs to another operator.',status=403)
  if session.status in (InspectionSession.Status.COMPLETED,InspectionSession.Status.COMPLETED_WITH_ATTENTION):
   messages.error(request,'This inspection session is closed. Start a new session for additional device checks.')
   return redirect('session_detail',uid=session.uid)
  if session.project_id!=d['project'].pk or not session.requirements.filter(reference=d['reference'],required=True).exists():
   messages.error(request,'Select a required approved reference from the active inspection session.')
   return redirect('prepare')
 try:
  from PIL import Image,ImageOps
  d['image'].seek(0)
  im=Image.open(d['image']);im=ImageOps.exif_transpose(im);width,height=im.size
  d['image'].seek(0)
  roi=parse_roi(d['roi_json'],width,height)
 except (ValueError,TypeError,Exception) as e:
  messages.error(request,'Invalid image/ROI: '+str(e));return redirect('prepare')
 job=Inspection(project=d['project'],session=session,reference=d['reference'],source_image=d['image'],roi=list(roi),notes=d['notes'],created_by=request.user,reference_snapshot=d['reference'].reference_json,idempotency_key=d['submission_key'])
 try:
  with transaction.atomic():job.save()
 except IntegrityError:
  existing=Inspection.objects.filter(idempotency_key=d['submission_key']).first()
  if existing:return redirect('result_detail',uid=existing.uid)
  raise
 try:
  with Image.open(job.source_image.path) as stored:
   prepared=ImageOps.exif_transpose(stored).convert('RGB')
  crop=prepared.crop(tuple(roi));buffer=io.BytesIO();crop.save(buffer,format='PNG')
  job.cropped_image.save(f'{job.uid}_crop.png',ContentFile(buffer.getvalue()),save=False)
  job.save(update_fields=['cropped_image'])
 except Exception as exc:
  job.verdict='ERROR';job.error=f'Crop preparation failed: {type(exc).__name__}: {exc}'[:750];job.completed_at=timezone.now();job.save()
  messages.error(request,job.error);return redirect('result_detail',uid=job.uid)
 if session:
  session.status=InspectionSession.Status.IN_PROGRESS;session.started_at=session.started_at or timezone.now();session.completed_at=None
  session.save(update_fields=['status','started_at','completed_at'])
 messages.success(request,'Inspection queued. Results will update after the PanelSight worker processes the image.')
 return redirect('result_detail',uid=job.uid)
@login_required
def results(request):
 all_ins=Inspection.objects.select_related('project','reference')
 attention=all_ins.filter(verdict__in=['FAIL','REVIEW','ERROR']).order_by('-created_at')[:60]
 processing=all_ins.filter(verdict__in=['PENDING','RUNNING']).order_by('-created_at')[:30]
 latest=all_ins.exclude(verdict__in=['FAIL','REVIEW','ERROR','PENDING','RUNNING']).order_by('-created_at')[:35]
 recent_sessions=[]
 for session in InspectionSession.objects.select_related('project').all()[:20]:
  recent_sessions.append({'session':session,'summary':session_summary(session)})
 return render(request,'inspection/results.html',context('results',attention=attention,processing=processing,latest=latest,recent_sessions=recent_sessions))
@login_required
def result_detail(request,uid):
 ins=get_object_or_404(Inspection.objects.select_related('project','reference'),pk=uid)
 return render(request,'inspection/detail.html',context('results',inspection=ins,attention=ins.findings.exclude(state='MATCH'),matched=ins.findings.filter(state='MATCH'),review_form=ReviewForm(),reviews=ins.reviews.select_related('reviewer').all()))
@login_required
@require_POST
def review(request,uid):
 if not request.user.is_staff:
  messages.error(request,'Only designated quality reviewers may record disposition.');return redirect('result_detail',uid=uid)
 ins=get_object_or_404(Inspection,pk=uid)
 form=ReviewForm(request.POST)
 if form.is_valid():
  ReviewEvent.objects.create(inspection=ins,reviewer=request.user,**form.cleaned_data)
  write_archive(ins)
  if ins.session_id:write_session_archive(ins.session)
  messages.success(request,'Human review added. Original automated inspection verdict has not been changed.')
 else:messages.error(request,'Review: '+json.dumps(form.errors.get_json_data()))
 return redirect('result_detail',uid=uid)
@login_required
def history(request):
 chosen=request.GET.get('project','');status=request.GET.get('status','');q=request.GET.get('q','').strip()
 projects=Project.objects.annotate(inspection_count=Count('inspections'))
 records=Inspection.objects.select_related('project','reference')
 if chosen.isdecimal():records=records.filter(project_id=int(chosen))
 if status in ('PASS','FAIL','REVIEW','ERROR','PENDING','RUNNING'):records=records.filter(verdict=status)
 if q:records=records.filter(Q(uid__icontains=q)|Q(reference__device_id__icontains=q)|Q(project__code__icontains=q))
 from django.core.paginator import Paginator
 pages=Paginator(records,20);page_obj=pages.get_page(request.GET.get('page'))
 sessions=InspectionSession.objects.select_related('project','operator')
 if chosen.isdecimal():sessions=sessions.filter(project_id=int(chosen))
 if q:sessions=sessions.filter(Q(uid__icontains=q)|Q(panel_id__icontains=q)|Q(work_order__icontains=q)|Q(project__code__icontains=q))
 return render(request,'inspection/history.html',context('history',projects=projects,records=page_obj,sessions=sessions[:20],selected_project=chosen,selected_status=status,q=q))
@login_required
def image_media(request,uid,kind):
 ins=get_object_or_404(Inspection,pk=uid)
 f=ins.annotated_image if kind=='annotated' else ins.cropped_image if kind=='crop' else ins.source_image if kind=='original' else None
 if not f:raise Http404()
 try:return FileResponse(f.open('rb'),content_type='image/jpeg' if f.name.lower().endswith(('.jpg','.jpeg')) else 'image/png' if f.name.lower().endswith('.png') else 'image/webp',as_attachment=False)
 except FileNotFoundError:raise Http404()

@login_required
def reference_image_media(request,image_id):
 item=get_object_or_404(ReferenceImage,pk=image_id)
 try:
  from PIL import Image
  with Image.open(item.image.path) as img:
   content_type={'JPEG':'image/jpeg','PNG':'image/png','WEBP':'image/webp'}.get(img.format,'application/octet-stream')
  return FileResponse(item.image.open('rb'),content_type=content_type,as_attachment=False)
 except FileNotFoundError:raise Http404()
@login_required
def export(request,uid):
 ins=get_object_or_404(Inspection,pk=uid)
 if ins.verdict in ('PENDING','RUNNING'):
  messages.info(request,'The inspection is still queued or running. Export its evidence after completion.')
  return redirect('result_detail',uid=uid)
 folder=output_folder(ins)
 if not folder.is_dir():folder=write_archive(ins)
 data=archive_zip(folder)
 return FileResponse(data,as_attachment=True,filename=f'PanelSight_{uid}.zip',content_type='application/zip')

@login_required
def evidence_json(request,uid,kind):
 ins=get_object_or_404(Inspection.objects.select_related('project','reference'),pk=uid)
 if kind=='reference':
  content=ins.reference_snapshot;name=f'{uid}_golden_reference.json'
 elif kind=='inspection':
  content={'inspection_id':ins.uid,'project':ins.project.code,'device':ins.reference.device_id,'verdict':ins.verdict,'reference_revision':ins.reference.revision,'reference_hash':ins.reference.reference_hash,'provider':ins.provider,'observations':ins.raw_result,'findings':[{'kind':f.kind,'terminal':f.terminal,'expected':f.expected,'detected':f.detected,'state':f.state,'issue_code':f.issue_code,'bbox_xyxy_px':f.bbox} for f in ins.findings.all()]};name=f'{uid}_inspection.json'
 else:raise Http404()
 response=HttpResponse(json.dumps(content,indent=2,ensure_ascii=False),content_type='application/json')
 response['Content-Disposition']=f'attachment; filename="{name}"'
 response['Cache-Control']='private, no-store'
 return response
