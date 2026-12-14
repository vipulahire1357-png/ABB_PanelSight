import io,json,hashlib,os
from pathlib import Path
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count,Q
from django.http import FileResponse,Http404,HttpResponse,JsonResponse
from django.shortcuts import get_object_or_404,redirect,render
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import Project,GoldenReference,Inspection,Finding,ReviewEvent,ReferenceGenerationJob,ReferenceImage,DeviceType,Device,ReferenceReviewEvent,ReferenceGenerationReview
from .forms import ProjectForm,ReferenceForm,InspectionForm,ReviewForm,ReferenceGenerationForm
from .engine import reference_hash,parse_roi
from .archive import write_archive,output_folder,archive_zip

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
 return render(request,'inspection/setup.html',context('setup',existing_terminals=existing_terminals,project_form=ProjectForm(),ref_form=ReferenceForm(initial=initial),generation_form=ReferenceGenerationForm(),revised=existing,projects=Project.objects.all(),references=GoldenReference.objects.select_related('project').all()[:50]))

@login_required
@require_POST
def generate_reference(request):
 form=ReferenceGenerationForm(request.POST,request.FILES)
 if not form.is_valid():
  messages.error(request,'Reference setup: '+json.dumps(form.errors.get_json_data()));return redirect('setup')
 d=form.cleaned_data
 device_type,_=DeviceType.objects.get_or_create(name=d['device_type'].strip())
 device,_=Device.objects.get_or_create(project=d['project'],device_id=d['device_id'].strip(),defaults={'device_type':device_type})
 job=ReferenceGenerationJob.objects.create(project=d['project'],device_type=device_type.name,device_id=device.device_id,created_by=request.user,status='QUEUED')
 try:
  from PIL import Image,ImageOps
  import hashlib
  for uploaded in d['images']:
   uploaded.seek(0)
   with Image.open(uploaded) as im:
    im=ImageOps.exif_transpose(im);width,height=im.size
   uploaded.seek(0);digest=hashlib.sha256(uploaded.read()).hexdigest();uploaded.seek(0)
   ReferenceImage.objects.create(job=job,image=uploaded,original_name=Path(uploaded.name).name[:255],width=width,height=height,sha256=digest)
  messages.success(request,'Reference generation queued. The PanelSight worker will process the images and prepare the review draft.')
 except Exception as exc:
  job.status='FAILED';job.error=f'{type(exc).__name__}: {exc}'[:750];job.completed_at=timezone.now();job.save()
  messages.error(request,'Reference generation failed: '+job.error)
 return redirect('reference_review',uid=job.uid)

@login_required
def reference_review(request,uid):
 job=get_object_or_404(ReferenceGenerationJob.objects.prefetch_related('images'),pk=uid)
 if request.method=='POST':
  if not request.user.is_staff:return HttpResponse('Administrator access required.',status=403)
  if job.status!='NEEDS_REVIEW':return HttpResponse('Reference generation is not ready for review.',status=409)
  observations=job.observations.get('observations',[]);changes=[]
  for item in observations:
   key=item['id'];before=(item.get('text'),item.get('terminal_id'),item.get('assignment_status'),item.get('side','upper'))
   item['text']=request.POST.get('text_'+key,'')[:64].strip()
   item['terminal_id']=request.POST.get('terminal_'+key,'')[:64].strip()
   item['assignment_status']='ADMIN_CONFIRMED' if request.POST.get('verified_'+key)=='on' else 'UNVERIFIED'
   item['side']=request.POST.get('side_'+key,'upper') if request.POST.get('side_'+key) in ('upper','lower') else 'upper'
   changes.append({'id':key,'before':before,'after':(item['text'],item['terminal_id'],item['assignment_status'],item['side'])})
  note=request.POST.get('review_note','')[:2000]
  action=request.POST.get('action','save')
  job.observations['observations']=observations;job.observations['review_note']=note;job.save(update_fields=['observations'])
  ReferenceGenerationReview.objects.create(job=job,reviewer=request.user,action=action.upper()[:30],changes={'observations':changes},note=note)
  if action=='approve':
   selected=[x for x in observations if x.get('kind')=='ferrule' and x.get('text') and x.get('terminal_id') and x.get('assignment_status')=='ADMIN_CONFIRMED']
   ids=[x['terminal_id'] for x in selected]
   if not selected or len(set(ids))!=len(ids):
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
      ref=GoldenReference.objects.create(project=job.project,device_type=job.device_type,device_id=job.device_id,revision=revision,reference_json=validated,reference_hash=NativeReference.model_validate(validated).content_hash(),approved=True,approved_by=request.user.username,created_by=request.user,generation_job=job,review_notes=note)
      ReferenceReviewEvent.objects.create(reference=ref,reviewer=request.user,action='APPROVED',changes={'observations':changes},note=note)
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
  messages.success(request,f'{obj.device_type} / {obj.device_id} revision {revision} created. '+('Approved.' if obj.approved else 'Awaiting approval.'))
 else:messages.error(request,'Reference: '+json.dumps(form.errors.get_json_data()))
 return redirect('setup')
@login_required
def prepare(request):
 return render(request,'inspection/prepare.html',context('prepare',form=InspectionForm(),projects=Project.objects.all(),references=GoldenReference.objects.filter(approved=True).select_related('project')))
@login_required
@require_POST
def inspect(request):
 form=InspectionForm(request.POST,request.FILES)
 if not form.is_valid():
  messages.error(request,'Inspection setup: '+json.dumps(form.errors.get_json_data()));return redirect('prepare')
 d=form.cleaned_data
 try:
  from PIL import Image,ImageOps
  d['image'].seek(0)
  im=Image.open(d['image']);width,height=ImageOps.exif_transpose(im).size
  d['image'].seek(0)
  roi=parse_roi(d['roi_json'],width,height)
 except (ValueError,TypeError,Exception) as e:
  messages.error(request,'Invalid image/ROI: '+str(e));return redirect('prepare')
 job=Inspection(project=d['project'],reference=d['reference'],source_image=d['image'],roi=list(roi) if d['roi_json'] else [],notes=d['notes'],created_by=request.user,reference_snapshot=d['reference'].reference_json)
 job.save()
 messages.success(request,'Inspection queued. Results will update after the PanelSight worker processes the image.')
 return redirect('result_detail',uid=job.uid)
@login_required
def results(request):
 all_ins=Inspection.objects.select_related('project','reference')
 attention=all_ins.filter(verdict__in=['FAIL','REVIEW','ERROR']).order_by('-created_at')[:60]
 latest=all_ins.exclude(verdict__in=['FAIL','REVIEW','ERROR']).order_by('-created_at')[:35]
 return render(request,'inspection/results.html',context('results',attention=attention,latest=latest))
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
 return render(request,'inspection/history.html',context('history',projects=projects,records=page_obj,selected_project=chosen,selected_status=status,q=q))
@login_required
def image_media(request,uid,kind):
 ins=get_object_or_404(Inspection,pk=uid)
 f=ins.annotated_image if kind=='annotated' else ins.source_image if kind=='original' else None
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
