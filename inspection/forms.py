from django import forms
from pathlib import Path
from .models import Project,GoldenReference,Inspection,ReviewEvent,InspectionSession
class ProjectForm(forms.ModelForm):
 class Meta:model=Project;fields=['code','name','panel_id','description'];widgets={'description':forms.Textarea(attrs={'rows':2})}
class ReferenceForm(forms.Form):
 project=forms.ModelChoiceField(queryset=Project.objects.none())
 device_type=forms.CharField(max_length=80,help_text='Example: VMR, MCB, Circuit Breaker')
 device_id=forms.CharField(max_length=100,help_text='Example: BAR1')
 reading_order=forms.ChoiceField(choices=[('left_to_right','Left → Right'),('right_to_left','Right → Left')])
 terminals=forms.CharField(widget=forms.Textarea(attrs={'rows':5}),help_text='One row per terminal: terminal_id | expected_ferrule | side (upper/lower). Example: L1 | -BAR1-L1 | upper')
 document_ref=forms.CharField(max_length=200,required=False,help_text="Approved drawing or document revision")
 approval=forms.BooleanField(required=False,help_text='Approve this revision for inspection after checking against plant drawing')
 def __init__(self,*args,**kwargs):
  super().__init__(*args,**kwargs);self.fields['project'].queryset=Project.objects.all()
 def clean_terminals(self):
  result=[];seen=set()
  for ix,line in enumerate(self.cleaned_data['terminals'].splitlines(),1):
   if not line.strip():continue
   parts=[x.strip() for x in line.split('|')]
   if len(parts)!=3 or not all(parts) or parts[2].lower() not in ('upper','lower'):raise forms.ValidationError(f'Line {ix}: use terminal ID | ferrule ID | upper or lower')
   if parts[0] in seen:raise forms.ValidationError(f'Duplicate terminal: {parts[0]}')
   seen.add(parts[0]);result.append({'terminal_id':parts[0],'expected_ferrule':parts[1],'side':parts[2].lower()})
  if not result:raise forms.ValidationError('At least one terminal required')
  return result
class InspectionForm(forms.Form):
 project=forms.ModelChoiceField(queryset=Project.objects.none())
 reference=forms.ModelChoiceField(queryset=GoldenReference.objects.none())
 image=forms.ImageField(help_text='JPEG, PNG or WEBP; maximum 15 MB and 35 megapixels')
 roi_json=forms.CharField(required=False,widget=forms.HiddenInput())
 session_id=forms.CharField(required=False,widget=forms.HiddenInput())
 submission_key=forms.CharField(max_length=64,widget=forms.HiddenInput())
 notes=forms.CharField(required=False,widget=forms.Textarea(attrs={'rows':2}))
 def __init__(self,*args,**kwargs):
  super().__init__(*args,**kwargs);self.fields['project'].queryset=Project.objects.all();self.fields['reference'].queryset=GoldenReference.objects.filter(approved=True)
 def clean_image(self):
  f=self.cleaned_data['image']
  if f.size>15*1024*1024:raise forms.ValidationError('Maximum image size is 15 MB')
  if getattr(f,'image',None) and f.image.width*f.image.height>35_000_000:raise forms.ValidationError('Maximum image resolution is 35 megapixels')
  if f.content_type not in ('image/jpeg','image/png','image/webp'):raise forms.ValidationError('Upload JPEG, PNG or WEBP')
  return f
 def clean(self):
  c=super().clean()
  if c.get('reference') and c.get('project') and c['reference'].project_id!=c['project'].pk:raise forms.ValidationError('Reference must belong to selected project')
  return c
class ReviewForm(forms.Form):
 decision=forms.ChoiceField(choices=ReviewEvent._meta.get_field('decision').choices)
 reason=forms.CharField(widget=forms.Textarea(attrs={'rows':3}),min_length=8)

class ReferenceGenerationForm(forms.Form):
 project=forms.ModelChoiceField(queryset=Project.objects.none())
 device_type=forms.CharField(max_length=80)
 device_id=forms.CharField(max_length=100,required=False)
 title=forms.CharField(max_length=160,required=False)
 image=forms.ImageField(widget=forms.ClearableFileInput(attrs={'accept':'image/jpeg,image/png,image/webp'}))
 roi_json=forms.CharField(widget=forms.HiddenInput())
 submission_key=forms.CharField(max_length=64,widget=forms.HiddenInput())
 def __init__(self,*args,**kwargs):
  super().__init__(*args,**kwargs);self.fields['project'].queryset=Project.objects.all()
 def clean_image(self):
  f=self.cleaned_data['image']
  from PIL import Image
  if f.size>15*1024*1024:raise forms.ValidationError('Reference image must be 15 MB or smaller.')
  if getattr(f,'content_type','') not in ('image/jpeg','image/png','image/webp'):
   raise forms.ValidationError('Only JPEG, PNG and WEBP images are supported.')
  try:
   f.seek(0)
   with Image.open(f) as im:
    fmt=im.format
    im.verify()
   f.seek(0)
   with Image.open(f) as im:
    if im.width*im.height>35_000_000:raise forms.ValidationError('Maximum image resolution is 35 megapixels.')
   allowed={'JPEG':('.jpg','.jpeg','image/jpeg'),'PNG':('.png','image/png'),'WEBP':('.webp','image/webp')}
   if fmt not in allowed or Path(f.name).suffix.lower() not in allowed[fmt][:2] or f.content_type!=allowed[fmt][2]:
    raise forms.ValidationError('Image extension, MIME type and decoded image format must agree (JPEG, PNG or WEBP).')
  except forms.ValidationError:raise
  except Exception:raise forms.ValidationError('The uploaded image is not a valid image.') from None
  return f
 def clean_roi_json(self):
  import json
  try:
   roi=json.loads(self.cleaned_data['roi_json'])
   if not isinstance(roi,list) or len(roi)!=4:raise ValueError
   if any(type(value) not in (int,float) for value in roi):raise ValueError
  except (TypeError,ValueError,json.JSONDecodeError):
   raise forms.ValidationError('Draw and confirm a crop around the device before generating a Golden Reference.') from None
  return roi


class InspectionSessionForm(forms.Form):
 submission_key=forms.CharField(max_length=64,widget=forms.HiddenInput())
 project=forms.ModelChoiceField(queryset=Project.objects.none())
 panel_id=forms.CharField(max_length=90,required=False)
 work_order=forms.CharField(max_length=120,required=False)
 references=forms.ModelMultipleChoiceField(queryset=GoldenReference.objects.none(),required=True,
   widget=forms.SelectMultiple(attrs={'size':6}))
 def __init__(self,*args,**kwargs):
  super().__init__(*args,**kwargs)
  self.fields['project'].queryset=Project.objects.all()
  self.fields['references'].queryset=GoldenReference.objects.filter(approved=True).select_related('project')
  project_id=(self.data.get('project') if self.is_bound else self.initial.get('project'))
  if str(project_id or '').isdecimal():
   self.fields['references'].queryset=self.fields['references'].queryset.filter(project_id=project_id)
