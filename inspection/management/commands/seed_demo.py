import json
from django.core.management.base import BaseCommand
from django.conf import settings
from inspection.models import Project,GoldenReference
from panelsight.domain.reference import GoldenReference as NativeReference
class Command(BaseCommand):
 def handle(self,*args,**kwargs):
  p,_=Project.objects.get_or_create(code='DEMO-001',defaults={'name':'Synthetic panel demonstration'})
  ref=NativeReference.model_validate_json((settings.BASE_DIR/'references/example_reference.json').read_text())
  GoldenReference.objects.update_or_create(project=p,device_id=ref.device.device_id_label,revision=1,defaults={'device_type':ref.device.device_type,'reference_json':ref.model_dump(mode='json'),'reference_hash':ref.content_hash(),'approved':True,'approved_by':'DEMO ONLY — not plant approved'})
  self.stdout.write('Demo reference loaded; use sample_images/panel_pass.png or panel_mismatch.png')
