import io,json,tempfile,unittest,socket
from pathlib import Path
from unittest.mock import patch
from safe_sources import public_url,UnsafeURL,parse
from intelligence_store import Store
from general_reporting import validate
class PublicDestinations(unittest.TestCase):
 def resolver(self,ip):return lambda *a,**k:[(socket.AF_INET,socket.SOCK_STREAM,6,'',(ip,443))]
 def test_private_and_special_addresses_denied(self):
  for ip in ['127.0.0.1','10.1.2.3','192.168.1.1','169.254.169.254','0.0.0.0','224.0.0.1','::1','::ffff:127.0.0.1']:
   with self.subTest(ip=ip),self.assertRaises(UnsafeURL):public_url('https://example.org/x',self.resolver(ip))
 def test_credentials_schemes_and_ports_denied(self):
  for u in ['file:///etc/passwd','http://user:pw@example.org/','http://example.org:8080/','https://example.org/?api_key=secret','http://localhost/','https://x.internal/']:
   with self.subTest(url=u),self.assertRaises(UnsafeURL):public_url(u,self.resolver('8.8.8.8'))
 def test_mixed_dns_private_answer_denied(self):
  resolve=lambda *a,**k:[(socket.AF_INET,1,6,'',('8.8.8.8',443)),(socket.AF_INET,1,6,'',('10.0.0.1',443))]
  with self.assertRaises(UnsafeURL):public_url('https://example.org',resolve)
 def test_public_dns_returns_pinned_address(self):self.assertEqual(public_url('https://example.org/path',self.resolver('8.8.8.8'))[1],'8.8.8.8')
 def test_feed_and_json_autodetection(self):
  r=parse(b'<rss><channel><title>Lab</title><item><title>Result</title><description>A real result</description></item></channel></rss>','https://example.org/','application/rss+xml');self.assertEqual(r['method'],'feed')
  r=parse(b'{"results":[{"title":"Decision","date":"20261210"}]}','https://example.org/','application/json');self.assertEqual(r['method'],'json')
class Tenancy(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name));self.a,_=self.store.session();self.b,_=self.store.session()
 def tearDown(self):self.tmp.cleanup()
 def test_sessions_and_objectives_are_isolated(self):
  oid=self.store.create_objective(self.a['tenant'],{'objective':'Monitor evidence for metabolic regulation'})
  self.assertEqual(self.store.view(self.b['tenant'])['objectives'],[])
  with self.assertRaises(ValueError):self.store.objective(self.b['tenant'],oid)
 def test_cookie_roundtrip_and_unknown_cookie(self):
  s,token=self.store.session();again,fresh=self.store.session(token);self.assertEqual(s['tenant'],again['tenant']);self.assertIsNone(fresh);self.assertNotEqual(self.store.session('forged')[0]['tenant'],s['tenant'])
 def test_default_hosted_permission_is_off_and_revocation_versions(self):
  oid=self.store.create_objective(self.a['tenant'],{'objective':'Monitor studies without sharing private intent'})
  self.assertEqual(self.store.objective(self.a['tenant'],oid)['hosted'],0)
  self.store.revoke(self.a['tenant'],oid,False,False);o=self.store.objective(self.a['tenant'],oid);self.assertEqual(o['version'],2);self.assertEqual(o['active'],0)
 def test_jobs_are_durable_and_deduplicated(self):
  oid=self.store.create_objective(self.a['tenant'],{'objective':'Follow public institutions and evidence'})
  j=self.store.enqueue(self.a['tenant'],oid);self.assertEqual(j,self.store.enqueue(self.a['tenant'],oid));self.assertEqual(Store(Path(self.tmp.name)).view(self.a['tenant'])['jobs'][0]['id'],j)
 def test_shared_capture_reuse_does_not_expose_objectives(self):
  self.store.create_objective(self.a['tenant'],{'objective':'Private analytical commissioning details'})
  self.assertNotIn('Private analytical',json.dumps(self.store.view(self.b['tenant'])))
class GeneralEvidence(unittest.TestCase):
 def block(self):return {'heading':'Decision','kind':'reported_claim','text':'The regulator reports a new decision in 2026.','citations':['S:p1']}
 def units(self):return {'S:p1':{'source':'S','text':'An institutional decision was announced.','metadata':{'title':'Decision in 2026','published':'2026-12-10'}}}
 def test_one_primary_source_without_inference_is_valid(self):
  self.assertEqual(validate({'title':'Institution announces decision','standfirst':'A new decision was announced.','sections':[self.block()],'connections':[]},self.units(),['S']),['S'])
 def test_invented_number_is_rejected(self):
  b=self.block();b['text']='The decision covers 999 cases.'
  with self.assertRaises(ValueError):validate({'title':'Decision','standfirst':'A decision','sections':[b]},self.units(),['S'])
 def test_false_cross_source_connection_is_rejected(self):
  b=self.block();b['kind']='supported_inference'
  with self.assertRaises(ValueError):validate({'title':'Decision','standfirst':'A decision','sections':[self.block()],'connections':[b]},self.units(),['S'])
if __name__=='__main__':unittest.main()

class PersonalAPI(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.state=Path(self.tmp.name)/'live-news.json'
 def tearDown(self):self.tmp.cleanup()
 def call(self,path,method='GET',data=None,cookie='',csrf='',origin='http://localhost:8880'):
  from personal_api import handle
  body=json.dumps(data or {}).encode();env={'PATH_INFO':path,'REQUEST_METHOD':method,'HTTP_HOST':'localhost:8880','HTTP_ORIGIN':origin,'HTTP_COOKIE':cookie,'HTTP_X_CSRF_TOKEN':csrf,'CONTENT_LENGTH':str(len(body)),'wsgi.input':io.BytesIO(body),'QUERY_STRING':''}
  return handle(env,self.state)
 def test_csrf_and_origin_reject_unapproved_writes(self):
  status,d,h=self.call('/api/personal');cookie=h[0][1].split(';')[0]
  status,_,_=self.call('/api/personal/objectives','POST',{'objective':'A private scientific objective'},cookie,csrf='wrong');self.assertTrue(status.startswith('403'))
  status,_,_=self.call('/api/personal/objectives','POST',{'objective':'A private scientific objective'},cookie,d['csrf'],'https://evil.example');self.assertTrue(status.startswith('403'))
 def test_private_objectives_do_not_cross_cookie_boundary(self):
  _,a,h=self.call('/api/personal');cookie=h[0][1].split(';')[0]
  _,r,_=self.call('/api/personal/objectives','POST',{'objective':'Private cognitive research interest'},cookie,a['csrf'])
  _,b,_=self.call('/api/personal');self.assertEqual(b['objectives'],[])
  _,own,_=self.call('/api/personal',cookie=cookie);self.assertEqual(own['objectives'][0]['id'],r['id'])
 def test_bundle_is_editable_and_not_consent(self):
  _,a,h=self.call('/api/personal');cookie=h[0][1].split(';')[0]
  with patch('intelligence_store.public_url',side_effect=lambda u:(u,'8.8.8.8',443)):
   _,r,_=self.call('/api/personal/bundle','POST',{'bundle_id':'research-evidence'},cookie,a['csrf'])
  _,own,_=self.call('/api/personal',cookie=cookie);o=own['objectives'][0];self.assertEqual(o['hosted'],0);self.assertEqual(len(own['sources']),2)
  self.call('/api/personal/update','POST',{'objective_id':r['objective_id'],'objective':'A completely independent custom scientific question'},cookie,a['csrf'])
  _,own,_=self.call('/api/personal',cookie=cookie);self.assertIn('independent custom',own['objectives'][0]['objective'])

class NumericAndCacheRegressions(unittest.TestCase):
 def test_fraction_and_decimal_representations_match(self):
  from general_reporting import numbers
  self.assertIn('0.25',numbers('an increase of 1/4 percentage point'))
  self.assertIn('4.25',numbers('a target range of 4 to 4-1/4 percent'))
 def test_a_reporting_year_can_come_from_parent_context(self):
  units={'A:p1':{'source':'A','text':'The institutional dataset is described here.','metadata':{'title':'Methods'}},'B:p1':{'source':'B','text':'November 2026 is the period under review.','metadata':{'title':'Monthly report'}}}
  report={'title':'Comparison of monthly evidence','standfirst':'The sources describe different measures.','sections':[{'heading':'Methods','kind':'uncertainty','text':'The methods description does not give a November 2026 estimate.','citations':['A:p1']}]}
  self.assertEqual(validate(report,units,['A','B']),['A'])
  report['sections'][0]['text']='A 2099 estimate was reported.'
  with self.assertRaises(ValueError):validate(report,units,['A','B'])
 def test_unchanged_factual_version_skips_inference(self):
  from general_reporting import Reporter
  from editorial_engine import digest
  doc={'id':'A','url':'https://example.org/report','capture_sha256':'raw','content_sha256':'facts','paragraphs':['A sufficient passage for this test.']}
  prior={'evidence_key':digest([('A','facts')]),'commission_context':digest(None)}
  with tempfile.TemporaryDirectory() as d,patch('free_inference.FreeModel.call') as model:
   r=Reporter(Path(d)).generate({'id':'event','title':'A development'},[doc],prior=prior)
   self.assertIs(r,prior);model.assert_not_called()
 def test_public_capture_is_acquired_once_across_tenants(self):
  text=('<html><title>Institutional report</title><main><p>'+('A public institutional observation with enough source detail for extraction. '*8)+'</p></main></html>').encode()
  with tempfile.TemporaryDirectory() as d:
   s=Store(Path(d))
   with patch('intelligence_store.public_url',side_effect=lambda u:(u,'8.8.8.8',443)),patch('intelligence_store.allowed',return_value=(True,'fixture public access')),patch('intelligence_store.request',return_value=(text,{'content-type':'text/html'},200,'https://example.org/report')) as get:
    a=s.capture('https://example.org/report',tenant='A');b=s.capture('https://example.org/report',tenant='B')
    self.assertEqual(a['capture_sha256'],b['capture_sha256']);self.assertEqual(get.call_count,1)
    self.assertEqual(s.view('B')['usage']['cache_hits'],1)

class AdmissionAndConsentRegressions(unittest.TestCase):
 def test_publication_date_uses_labelled_page_date_not_url(self):
  html=('<html><title>Announcement</title><p class="article__time">December 09, 2026</p><main><p>'+('Public institutional announcement and details. '*6)+'</p></main></html>').encode()
  self.assertEqual(parse(html,'https://example.org/2027','text/html')['published'],'2026-12-09')
 def test_paused_job_never_calls_hosted_model(self):
  from intelligence_worker import personal_job
  with tempfile.TemporaryDirectory() as d:
   s=Store(d);o=s.create_objective('A',{'objective':'Understand independent public evidence','allow_hosted':True});s.revoke('A',o,False,True)
   with patch('free_inference.FreeModel.call') as model:
    self.assertEqual(personal_job(s,{'tenant':'A','objective_id':o})['status'],'paused');model.assert_not_called()
 def test_revocation_guard_is_checked_even_for_cache(self):
  from free_inference import FreeModel
  with tempfile.TemporaryDirectory() as d:
   m=FreeModel(d)
   def revoked():raise ValueError('revoked')
   m.guard=revoked
   with self.assertRaisesRegex(ValueError,'revoked'):m.call('test','no private data')
 def test_model_severity_alone_cannot_enable_exception(self):
  from editorial_engine import critical_policy,now
  from datetime import datetime,timedelta,timezone
  r={'policy':'news-003-general-v1','geography':['global'],'critical':{'adverse':True,'serious_harm':True,'severity':5,'urgency':5,'credibility':5,'citations':['A:p1'],'scope':'global','expires':(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()},'units':{'A:p1':{'source':'A'}},'documents':[{'id':'A','kind':'government announcements','capture_sha256':'same'}]}
  a={'documents':{'A':{'capture_sha256':'same'}},'health':{'A':{'status':'ok','last_success':now()}}}
  self.assertFalse(critical_policy(r,a,'global')['eligible']);r['critical_verified']=True;self.assertTrue(critical_policy(r,a,'global')['eligible'])

class SampledEvidenceRegression(unittest.TestCase):
 def test_numeric_check_reads_retained_end_of_cited_paragraph(self):
  from general_reporting import Reporter
  doc={'id':'A','capture_sha256':'raw','title':'Institutional data','url':'https://example.org/data','paragraphs':['The institution reports that the observed change was 1.45 degrees relative to the 20th-century average.']}
  units={'A:p1':{'source':'A','text':'The change was 1.45 degrees','sampled':True,'metadata':{'title':doc['title']}}}
  block={'heading':'Finding','kind':'reported_claim','text':'The institution reports a 1.45-degree change relative to the 20th-century average.','citations':['A:p1']}
  report={'title':'Institution reports a change','standfirst':'The institutional data describe a temperature departure.','sections':[block],'connections':[]}
  with tempfile.TemporaryDirectory() as d,patch('free_inference.FreeModel.call') as model:
   Reporter(d).mechanical(report,units,[doc],False);model.assert_not_called();self.assertIn('20th',units['A:p1']['text'])

class EditionAdmissionRegression(unittest.TestCase):
 def test_failed_optional_style_does_not_admit_its_text_or_block_reviewed_article(self):
  import copy
  from general_reporting import Reporter
  text='The institution announced a decision and described its operational scope. Further outcomes remain uncertain.'
  block={'heading':'Decision','kind':'reported_claim','text':text,'citations':['A:p1']}
  article={'title':'An institutional decision','standfirst':'The institution has announced its decision.','category':'general','sections':[dict(block) for _ in range(3)],'connections':[],'critical':{'adverse':False}}
  class Model:
   provider='fixture';model='fixture'
   def __init__(self):self.reviews=0
   def call(self,task,prompt,wait=False):
    if task=='original reporting':return copy.deepcopy(article)
    if task=='shared writing adaptations':return {k:[dict(block)] for k in ['concise','explanatory','technical']}
    if task=='claim support review':
     self.reviews+=1
     return {'approved':self.reviews==1,'issues':[] if self.reviews==1 else [{'key':'variants/technical/0','reason':'Fixture unsupported detail'}]}
    raise AssertionError('Unexpected generation or repair: '+task)
  doc={'id':'A','url':'https://example.org/decision','title':'Institutional announcement','paragraphs':[text],'capture_sha256':'raw','content_sha256':'facts'}
  with tempfile.TemporaryDirectory() as d:
   report=Reporter(d,model=Model()).generate({'id':'decision','title':'Institutional decision','reason':'A documented development'},[doc])
   self.assertTrue(report['review']['approved']);self.assertEqual(set(report['variants']),{'concise','explanatory'});self.assertIn('technical',report['held_editions'])
 def test_evidence_order_can_reuse_identical_scoped_cache_but_claim_order_cannot(self):
  import hashlib
  from free_inference import FreeModel,SYSTEM
  a=json.dumps({'claims':[{'key':'one'},{'key':'two'}],'evidence':[{'id':'B','text':'B'},{'id':'A','text':'A'}]})+'\nVerify factual support.'
  b=json.dumps({'claims':[{'key':'one'},{'key':'two'}],'evidence':[{'id':'A','text':'A'},{'id':'B','text':'B'}]})+'\nVerify factual support.'
  with tempfile.TemporaryDirectory() as d:
   m=FreeModel(d);key=hashlib.sha256(json.dumps([SYSTEM,m.model,'review',a,m.scope],ensure_ascii=False).encode()).hexdigest()
   (m.cache/(key+'.json')).write_text(json.dumps({'key':key,'scope':m.scope,'task':'review','prompt':a,'result':{'approved':True},'error':None}))
   with patch('urllib.request.urlopen') as network:self.assertTrue(m.call('review',b)['approved']);network.assert_not_called()
  from free_inference import prompt_identity
  self.assertNotEqual(prompt_identity(a),prompt_identity(a.replace('[{"key": "one"}, {"key": "two"}]','[{"key": "two"}, {"key": "one"}]')))

class SharedWorkerRegression(unittest.TestCase):
 def test_background_selection_runs_without_interpreting_wait_as_private_objective(self):
  from intelligence_worker import shared_cycle
  doc={'id':'A','title':'Public development','url':'https://example.org/announcement','paragraphs':['The institution announced a public development with relevant details.'],'capture_sha256':'raw','content_sha256':'facts'}
  with tempfile.TemporaryDirectory() as d,patch('intelligence_worker.corpus',return_value=[doc]),patch('free_inference.FreeModel.call',return_value={'assignments':[]}) as model:
   status=shared_cycle(Path(d)/'live-news.json',wait=True)
   self.assertIn('finished',status);self.assertEqual(status['accepted'],[]);self.assertEqual(model.call_args.args[0],'editorial selection');self.assertIs(model.call_args.args[2],True)
