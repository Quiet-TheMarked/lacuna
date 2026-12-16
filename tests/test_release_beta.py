import io,json,os,tempfile,unittest,copy
from pathlib import Path
from unittest.mock import patch
from primary_reporting import generate_primary
from general_reporting import numbers
from personal_api import handle
class PrimaryDesk(unittest.TestCase):
 def doc(self):return {'id':'A','title':'Institutional development','url':'https://example.org/decision','published':'2026-12-11','institution':'Institution','category':'science','paragraphs':['The institution announced a new observing programme. It will measure a public phenomenon; its eventual benefits have not yet been demonstrated.'],'capture_sha256':'raw','content_sha256':'facts'}
 def model(self,fail=None):
  b={'heading':'Development','kind':'reported_claim','text':self.doc()['paragraphs'][0],'citations':['A:p1']}
  class Model:
   provider='fixture';model='fixture'
   def __init__(self):self.tasks=[]
   def call(self,task,prompt,wait=False):
    self.tasks.append(task)
    if task=='primary news writing':return {'title':'Institution announces an observing programme','standfirst':'The institution describes plans for new observations.','sections':[copy.deepcopy(b) for _ in range(3)],'brief':[copy.deepcopy(b)]}
    return {'verdicts':[{'key':k,'supported':k!=fail,'reason':'fixture'} for k in ['headline','sections/0','sections/1','sections/2','brief']]}
  return Model()
 def test_primary_report_needs_only_two_operations_and_keeps_brief(self):
  with tempfile.TemporaryDirectory() as d:
   m=self.model();r=generate_primary(d,self.doc(),model=m);self.assertEqual(len(m.tasks),2);self.assertTrue(r['review']['approved']);self.assertIn('concise',r['variants'])
 def test_false_primary_claim_is_held(self):
  with tempfile.TemporaryDirectory() as d,self.assertRaises(ValueError):generate_primary(d,self.doc(),model=self.model('sections/1'))
 def test_failed_optional_brief_is_not_served(self):
  with tempfile.TemporaryDirectory() as d:
   r=generate_primary(d,self.doc(),model=self.model('brief'));self.assertEqual(r['variants'],{});self.assertTrue(r['review']['approved'])
 def test_spelled_quantity_is_not_a_reason_for_an_extra_repair_call(self):
  self.assertIn('30',numbers('Thirty papers'));self.assertNotIn('31',numbers('Thirty papers'))
class PublicPrivacy(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.state=Path(self.tmp.name)/'live-news.json';self.env=patch.dict(os.environ,{'NEWS_PUBLIC_BETA':'1'});self.env.start()
 def tearDown(self):self.env.stop();self.tmp.cleanup()
 def call(self,path,method='GET',data=None,cookie='',csrf=''):
  b=json.dumps(data or {}).encode();return handle({'PATH_INFO':path,'REQUEST_METHOD':method,'HTTP_HOST':'news.example','HTTP_ORIGIN':'https://news.example','HTTP_COOKIE':cookie,'HTTP_X_CSRF_TOKEN':csrf,'CONTENT_LENGTH':str(len(b)),'wsgi.input':io.BytesIO(b),'QUERY_STRING':'','REMOTE_ADDR':'127.0.0.1'},self.state)
 def test_public_cookie_is_secure_and_private_ai_is_explicitly_unavailable(self):
  _,p,h=self.call('/api/personal');cookie=h[0][1].split(';')[0];self.assertIn('; Secure',h[0][1]);self.assertFalse(p['capabilities']['hosted_analysis'])
  status,_,_=self.call('/api/personal/objectives','POST',{'objective':'A private medical monitoring objective','allow_hosted':True},cookie,p['csrf']);self.assertTrue(status.startswith('503'))
  _,other,_=self.call('/api/personal');self.assertEqual(other['objectives'],[])
 def test_public_objective_capacity_and_csrf_are_enforced(self):
  _,p,h=self.call('/api/personal');cookie=h[0][1].split(';')[0]
  status,_,_=self.call('/api/personal/objectives','POST',{'objective':'A public science objective'},cookie,'wrong');self.assertTrue(status.startswith('403'))
  for i in range(4):self.assertTrue(self.call('/api/personal/objectives','POST',{'objective':'Independent monitoring question '+str(i)},cookie,p['csrf'])[0].startswith('200'))
  self.assertTrue(self.call('/api/personal/objectives','POST',{'objective':'Another monitoring objective'},cookie,p['csrf'])[0].startswith('429'))
class PrimaryLineage(unittest.TestCase):
 def test_new_primary_bulletin_does_not_replace_existing_comparative_article(self):
  from primary_reporting import prior_for_source
  comparison={'id':'analysis','documents':[{'url':'https://a.example/report'},{'url':'https://b.example/report'}]}
  single={'id':'bulletin','documents':[{'url':'https://a.example/report'}]}
  self.assertIsNone(prior_for_source({'analysis':comparison},'https://a.example/report'))
  self.assertIs(prior_for_source({'analysis':comparison,'bulletin':single},'https://a.example/report'),single)
