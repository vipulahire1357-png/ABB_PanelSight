import json
from pathlib import Path
from tempfile import TemporaryDirectory
from django.test import TestCase,override_settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from .models import Project,GoldenReference,Inspection,ReferenceGenerationJob,InspectionSession,InspectionSessionRequirement
from .engine import parse_roi
from .sessions import session_summary
from panelsight.domain.observation import ObservationDocument

class BoundaryTests(TestCase):
 def test_roi_rejects_inverted_coordinates(self):
  with self.assertRaises(ValueError):parse_roi('[100,1,90,5]',200,200)
 def test_canonical_observation_rejects_object_outside_image(self):
  data={'engine_version':'test','extraction_id':'x','created_at':'2026-01-01T00:00:00Z','completed_at':'2026-01-01T00:00:01Z',
   'images':[{'image_id':'image_001','file_name':'panel.png','sha256':'0'*64,'width_px':100,'height_px':100}],
   'rois':[{'roi_id':'roi_001','image_id':'image_001','roi_type':'general','bbox_xyxy_px':[0,0,100,100]}],
   'objects':[{'object_id':'object_001','candidate_id':'c1','image_id':'image_001','object_class':'ferrule','ocr_text':'-A1','status':'READABLE','bbox_xyxy_px':[90,90,120,99]}],
   'provider':'mock','model':'test'}
  with self.assertRaises(ValueError):ObservationDocument.model_validate(data)
class PortalTests(TestCase):
 def setUp(self):
  self.user=get_user_model().objects.create_user('quality',password='Password123!',is_staff=True)
  self.client.login(username='quality',password='Password123!')
  self.project=Project.objects.create(code='PR-001',name='Panel 1')
 def test_pages(self):
  for name in ['setup','prepare','results','history']:self.assertEqual(self.client.get(reverse(name)).status_code,200)
 def test_project_create(self):
  r=self.client.post(reverse('create_project'),{'code':'PR-002','name':'Panel 2'})
  self.assertEqual(r.status_code,302);self.assertTrue(Project.objects.filter(code='PR-002').exists())
 def test_reference_create(self):
  response=self.client.post(reverse('create_reference'),{'project':self.project.pk,'device_type':'VMR','device_id':'BAR1','reading_order':'right_to_left','terminals':'L1 | -BAR1-L1 | upper','document_ref':'DWG-001 rev A','approval':'on'})
  self.assertEqual(response.status_code,302)
  self.assertTrue(GoldenReference.objects.filter(project=self.project,approved=True).exists())
 def test_reference_create_without_explicit_approval_stays_draft(self):
  self.client.post(reverse('create_reference'),{'project':self.project.pk,'device_type':'VMR','device_id':'BAR2','reading_order':'right_to_left','terminals':'L1 | -BAR2-L1 | upper'})
  self.assertTrue(GoldenReference.objects.filter(project=self.project,device_id='BAR2',approved=False).exists())
 def test_requires_login(self):
  self.client.logout();self.assertEqual(self.client.get(reverse('history')).status_code,302)
 def test_reference_review_is_staff_only(self):
  operator=get_user_model().objects.create_user('operator',password='Password123!')
  job=ReferenceGenerationJob.objects.create(project=self.project,device_type='Relay',device_id='K1',created_by=operator,status='NEEDS_REVIEW',observations={'observations':[]})
  self.client.force_login(operator)
  self.assertEqual(self.client.post(reverse('reference_review',args=[job.uid]),{'action':'approve'}).status_code,403)
 def test_admin_confirmed_reference_observation_can_be_approved(self):
  job=ReferenceGenerationJob.objects.create(project=self.project,device_type='Relay',device_id='K1',created_by=self.user,status='NEEDS_REVIEW',observations={'observations':[{'id':'ferrule_001','kind':'ferrule','text':'-K1-A1','terminal_id':'A1','assignment_status':'UNVERIFIED','image_index':0,'bbox_xyxy_px':[1,1,20,20]}]})
  self.client.post(reverse('reference_review',args=[job.uid]),{'action':'approve','text_ferrule_001':'-K1-A1','terminal_ferrule_001':'A1','verified_ferrule_001':'on','side_ferrule_001':'upper'})
  self.assertTrue(GoldenReference.objects.filter(project=self.project,approved=True).exists())
 def test_unverified_reference_observation_stays_draft(self):
  job=ReferenceGenerationJob.objects.create(project=self.project,device_type='Relay',device_id='K2',created_by=self.user,status='NEEDS_REVIEW',observations={'observations':[{'id':'ferrule_001','kind':'ferrule','text':'-K2-A1','terminal_id':'A1','assignment_status':'UNVERIFIED','image_index':0,'bbox_xyxy_px':[1,1,20,20]}]})
  self.client.post(reverse('reference_review',args=[job.uid]),{'action':'approve','text_ferrule_001':'-K2-A1','terminal_ferrule_001':'A1','side_ferrule_001':'upper'})
  self.assertFalse(GoldenReference.objects.filter(project=self.project,device_id='K2',approved=True).exists())
 def test_reference_upload_enqueues_without_running_inference_in_request(self):
  source=Path(__file__).resolve().parent.parent/'sample_images'/'panel_pass.png'
  upload=SimpleUploadedFile('reference.png',source.read_bytes(),content_type='image/png')
  from PIL import Image
  with Image.open(source) as image:roi=json.dumps([0,0,image.width,image.height])
  with TemporaryDirectory() as media,override_settings(MEDIA_ROOT=media):
   response=self.client.post(reverse('generate_reference'),{'project':self.project.pk,'device_type':'Contactor','device_id':'Q1','image':upload,'roi_json':roi,'submission_key':'test-reference-001'})
   self.assertEqual(response.status_code,302)
   self.assertIn('/references/jobs/',response.url)
   job=ReferenceGenerationJob.objects.get(device_id='Q1')
   self.assertEqual(job.status,ReferenceGenerationJob.Status.QUEUED)
   self.assertEqual(job.images.count(),1)
 def test_inspection_submission_enqueues_instead_of_blocking_request(self):
  self.client.post(reverse('create_reference'),{'project':self.project.pk,'device_type':'VMR','device_id':'BAR1','reading_order':'left_to_right','terminals':'L1 | -BAR1-L1 | upper','document_ref':'DWG-001 rev A','approval':'on'})
  reference=GoldenReference.objects.get(project=self.project,approved=True)
  source=Path(__file__).resolve().parent.parent/'sample_images'/'panel_pass.png'
  upload=SimpleUploadedFile('inspect.png',source.read_bytes(),content_type='image/png')
  with TemporaryDirectory() as media,override_settings(MEDIA_ROOT=media):
   response=self.client.post(reverse('inspect'),{'project':self.project.pk,'reference':reference.pk,'image':upload,'roi_json':'','notes':'','submission_key':'test-inspection-001'})
   self.assertEqual(response.status_code,302)
   inspection=Inspection.objects.get(project=self.project,reference=reference)
   self.assertEqual(inspection.verdict,Inspection.Verdict.PENDING)
 def test_session_aggregate_tracks_required_device_references(self):
  self.client.post(reverse('create_reference'),{'project':self.project.pk,'device_type':'VMR','device_id':'BAR1','reading_order':'left_to_right','terminals':'L1 | -BAR1-L1 | upper','approval':'on'})
  reference=GoldenReference.objects.get(project=self.project,device_id='BAR1')
  session=InspectionSession.objects.create(project=self.project,operator=self.user)
  requirement=InspectionSessionRequirement.objects.create(session=session,reference=reference)
  summary=session_summary(session)
  self.assertEqual(summary['required_count'],1)
  self.assertEqual(summary['pending_count'],1)
  self.assertEqual(summary['devices'][0]['requirement'],requirement)
