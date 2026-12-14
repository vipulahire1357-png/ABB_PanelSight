import json
from pathlib import Path
from tempfile import TemporaryDirectory
from django.test import TestCase,override_settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from .models import Project,GoldenReference,Inspection,ReferenceGenerationJob
from .engine import evaluate,reference_hash,validate_observations,parse_roi
class EngineTests(TestCase):
 def setUp(self):
  self.ref={'device_id':'BAR1','device_type':'VMR','terminals':[{'terminal_id':'L1','expected_ferrule':'-BAR1-L1','side':'upper'}]}
  self.obs={'coverage_complete':True,'detections':[{'type':'device_id_label','text':'BAR1','bbox_xyxy_px':[1,1,50,20],'terminal_id':'','confidence':1.0},{'type':'ferrule','text':'-BAR1-L1','bbox_xyxy_px':[1,30,70,60],'terminal_id':'L1','confidence':1.0}]}
 def test_matching(self):self.assertEqual(evaluate(self.ref,self.obs)[0],'PASS')
 def test_wrong_ferrule(self):
  self.obs['detections'][1]['text']='WRONG';self.assertEqual(evaluate(self.ref,self.obs)[0],'FAIL')
 def test_incomplete(self):
  self.obs['coverage_complete']=False;self.assertEqual(evaluate(self.ref,self.obs)[0],'REVIEW')
 def test_unknown_terminal_review(self):
  self.obs['detections'][1]['terminal_id']='';self.assertEqual(evaluate(self.ref,self.obs)[0],'REVIEW')
 def test_missing_id_review(self):
  self.obs['detections']=self.obs['detections'][1:];self.assertEqual(evaluate(self.ref,self.obs)[0],'REVIEW')
 def test_roi_reject(self):
  with self.assertRaises(ValueError):parse_roi('[100,1,90,5]',200,200)
 def test_schema_reject(self):
  with self.assertRaises(ValueError):validate_observations({'detections':[{'type':'ferrule','text':'X','bbox_xyxy_px':[2,2,2,3]}]},100,100)
 def test_reference_hash_stable(self):self.assertEqual(reference_hash(self.ref),reference_hash(dict(reversed(list(self.ref.items())))))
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
  with TemporaryDirectory() as media,override_settings(MEDIA_ROOT=media):
   response=self.client.post(reverse('generate_reference'),{'project':self.project.pk,'device_type':'Contactor','device_id':'Q1','images':[upload]})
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
   response=self.client.post(reverse('inspect'),{'project':self.project.pk,'reference':reference.pk,'image':upload,'roi_json':'','notes':''})
   self.assertEqual(response.status_code,302)
   inspection=Inspection.objects.get(project=self.project,reference=reference)
   self.assertEqual(inspection.verdict,Inspection.Verdict.PENDING)
