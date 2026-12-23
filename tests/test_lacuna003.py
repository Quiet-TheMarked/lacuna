import unittest,tempfile,io,json,os,time,hmac,hashlib
from pathlib import Path
from unittest.mock import patch
from reader_service import handle,dbstore,member,webhook,sync_subscription,ServiceError
from safe_sources import parse
from primary_reporting import prior_for_source
class ReaderServiceTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.state=Path(self.tmp.name)/'live-news.json';self.cookie='';self.csrf='';self.env=patch.dict(os.environ,{'NEWS_PUBLIC_BETA':'0','STRIPE_SECRET_KEY':'','NEWS_PREMIUM_ENABLED':'0'});self.env.start()
 def tearDown(self):self.env.stop();self.tmp.cleanup()
 def call(self,path='',data=None,cookie=None,csrf=None):
  body=json.dumps(data).encode() if data is not None else b''
  result=handle({'PATH_INFO':'/api/service'+path,'REQUEST_METHOD':'POST' if data is not None else 'GET','HTTP_HOST':'localhost','HTTP_ORIGIN':'http://localhost','HTTP_COOKIE':self.cookie if cookie is None else cookie,'HTTP_X_CSRF_TOKEN':self.csrf if csrf is None else csrf,'CONTENT_LENGTH':str(len(body)),'wsgi.input':io.BytesIO(body),'REMOTE_ADDR':'fixture-client'},self.state)
  for k,v in result[2]:
   if k=='Set-Cookie':self.cookie=v.split(';')[0]
  if result[1].get('csrf'):self.csrf=result[1]['csrf']
  return result
 def register(self):return self.call('/auth/register',{'email':'fixture@example.org','password':'a-long-test-password'})
 def test_auth_profile_restart_and_isolation(self):
  r=self.register();self.assertIn('recovery_code',r[1]);self.assertTrue(self.call()[1]['signed_in']);saved=self.cookie
  payload={'language':'Portuguese','structure':'table','length':'concise','technical_level':'new','traits':'Use clear analogies','critical_lens':'Evidence','comparison_criteria':'Methods','terminology':'Precise'}
  self.assertTrue(self.call('/profile',payload)[0].startswith('200'));self.assertEqual(self.call()[1]['profile']['language'],'Portuguese');self.assertFalse(self.call(cookie='')[1]['signed_in']);self.cookie=saved;self.assertEqual(self.call()[1]['profile']['structure'],'table')
 def test_csrf_required_and_client_premium_flag_ignored(self):
  self.register();self.assertTrue(self.call('/profile',{'structure':'brief'},csrf='wrong')[0].startswith('403'));self.assertTrue(self.call('/premium',{'feed_id':'x','premium':True})[0].startswith('402'))
 def test_empty_feed_is_honest_and_edit_pause_delete(self):
  self.register();r=self.call('/feeds',{'name':'São Paulo monitoring','include':'missing-subject','places':[{'id':'BR-SP-SAO','name':'São Paulo','level':'city'}]});fid=r[1]['id'];b=self.call('/briefing',{'feed_id':fid})[1];self.assertEqual(b['items'],[]);self.assertTrue(b['coverage_gaps']);self.call('/feeds',{'id':fid,'active':False,'name':'Changed'});self.assertFalse(self.call()[1]['feeds'][0]['active']);self.call('/feeds',{'id':fid,'delete':True});self.assertEqual(self.call()[1]['feeds'],[])
 def test_feedback_produces_review_or_suggestion_without_profile_mutation(self):
  self.register();p=self.call()[1]['profile'];self.call('/feedback',{'kind':'correction','article':'a','text':'Check the date against the original source'});self.call('/feedback',{'kind':'not_useful','article':'a','text':'Prefer concise explanations'});view=self.call()[1];self.assertEqual(view['profile'],p);self.assertEqual({f['status'] for f in view['feedback']},{'editorial_review','suggestion'})
 def test_payment_unconfigured_no_redirect_entitlement(self):
  self.register();self.assertTrue(self.call('/checkout',{})[0].startswith('503'));self.assertFalse(self.call()[1]['membership']['active'])
 def test_recovery_rotates_code_and_invalidates_previous_sessions(self):
  code=self.register()[1]['recovery_code'];old=self.cookie;self.call('/auth/recover',{'email':'fixture@example.org','recovery_code':code,'new_password':'another-long-password'});self.assertFalse(self.call(cookie=old)[1]['signed_in']);self.assertTrue(self.call('/auth/recover',{'email':'fixture@example.org','recovery_code':code,'new_password':'another-long-password'})[0].startswith('401'))
 def test_address_rejected(self):
  self.register();self.assertTrue(self.call('/feeds',{'places':[{'id':'address','name':'Rua Teste 123','level':'city'}]})[0].startswith('400'))
 def test_signed_webhook_canonical_state_idempotence_and_revocation(self):
  self.register();s=dbstore(self.state);aid=self.call()[1]['account']['id']
  with s.connect() as d:d.execute('INSERT INTO reader_memberships VALUES(?,?,?,?,?,?,?,?)',(aid,'cus_fixture','sub_fixture','free',0,0,time.time(),'test'))
  sub={'id':'sub_fixture','customer':'cus_fixture','metadata':{'lacuna_account':aid},'status':'active','current_period_end':time.time()+1000,'items':{'data':[{'price':{'id':'price_fixture'}}]},'livemode':False};event={'id':'evt_fixture','type':'customer.subscription.updated','data':{'object':sub}};raw=json.dumps(event).encode();stamp=str(int(time.time()));sig='t='+stamp+',v1='+hmac.new(b'whsec_fixture',stamp.encode()+b'.'+raw,hashlib.sha256).hexdigest()
  with patch.dict(os.environ,{'STRIPE_SECRET_KEY':'sk_test_fixture','STRIPE_PRICE_ID':'price_fixture','STRIPE_WEBHOOK_SECRET':'whsec_fixture'}),patch('reader_service.stripe',return_value=sub) as api:
   self.assertTrue(webhook(s,raw,sig)['received']);self.assertTrue(member(s,aid)['active']);self.assertTrue(webhook(s,raw,sig)['duplicate']);self.assertEqual(api.call_count,1)
   sub['status']='canceled';sync_subscription(s,sub);self.assertFalse(member(s,aid)['active'])
   with self.assertRaises(ServiceError):webhook(s,raw,'t='+stamp+',v1=invalid')
 def test_foreign_customer_cannot_bind_entitlement(self):
  self.register();s=dbstore(self.state)
  with self.assertRaises(ServiceError):sync_subscription(s,{'metadata':{'lacuna_account':'other'},'customer':'cus_other'})
class ExtractionAndIdentityTests(unittest.TestCase):
 def test_contradictory_and_future_notice_dates_are_held(self):
  from regional_reporting import notice_chronology
  from datetime import datetime,timezone
  at=datetime(2026,12,23,tzinfo=timezone.utc)
  for text in ['Data da Publicação: 01/07/2027 Data da Abertura: 17/07/2026','Data da Publicação: 20/12/2026 Data da Abertura: 17/07/2026']:
   with self.assertRaises(ValueError):notice_chronology(text,at)
  self.assertEqual(notice_chronology('Data da Publicação: 21/12/2026 Data da Abertura: 08/01/2027',at)['scheduled_opening'],'2027-01-08')
 def test_caption_is_not_current_event_and_short_prize_and_tables_retained(self):
  raw=b'<html><title>Challenge</title><article><figure><img src="historic-2021.jpg"><figcaption>Old harvest in 2021</figcaption></figure><h2>Prize</h2><p>Award: $380,000 in prizes</p><p>Source text explaining a new challenge using retained experiment data and the distinction between a proposed analysis and an observed outcome.</p><table><tr><th>Stage</th><th>Date</th></tr><tr><td>Submission deadline</td><td>2027-02-23</td></tr></table></article></html>'
  d=parse(raw,'https://example.org/news','text/html');self.assertNotIn('Old harvest',' '.join(d['paragraphs']));self.assertIn('Award: $380,000 in prizes',d['paragraphs']);self.assertEqual(d['media'][0]['role'],'illustration');self.assertIsNone(d['chronology']['event_date']);self.assertTrue(any(x['type']=='table' and x['rows'] for x in d['structure']))
 def test_same_page_distinct_procurement_events_not_merged(self):
  a={'id':'a','event_key':'notice-a','documents':[{'url':'https://example.org/index'}]};b={'id':'b','event_key':'notice-b','documents':[{'url':'https://example.org/index'}]};self.assertIs(prior_for_source({'a':a,'b':b},'https://example.org/index','notice-b'),b);self.assertIsNone(prior_for_source({'a':a},'https://example.org/index'))
class ProviderAndCapacityTests(unittest.TestCase):
 def test_freeai_private_scope_forbidden(self):
  from reporting_model import ReportingModel
  with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{'NEWS_REPORT_PROVIDER':'freeai','FREEAI_TERMS_ACK':'1','FREEAI_PUBLIC_EVIDENCE_ONLY':'1'}):
   with self.assertRaises(ValueError):ReportingModel(root,'private:test')
 def test_unapproved_paid_provider_forbidden(self):
  from reporting_model import ReportingModel
  with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{'NEWS_ALLOW_PAID_REPORTING':'0'}):
   with self.assertRaises(ValueError):ReportingModel(root,provider='openai-compatible')
 def test_compound_quantity_is_not_false_number_thirty(self):
  from general_reporting import numbers
  self.assertIn('36',numbers('thirty-six months'));self.assertNotIn('30',numbers('thirty-six months'))
 def test_stream_usage_reasoning_and_reported_model_recorded(self):
  from reporting_model import ReportingModel
  chunks=[{'model':'actual-free-model','choices':[{'delta':{'content':'{"answer":'},'finish_reason':None}]},{'choices':[{'delta':{'content':'true}'},'finish_reason':'stop'}],'usage':{'prompt_tokens':10,'completion_tokens':30,'completion_tokens_details':{'reasoning_tokens':20}}}]
  class Response:
   headers={'Content-Type':'text/event-stream'}
   def __enter__(self):return self
   def __exit__(self,*args):pass
   def __iter__(self):return iter([('data: '+json.dumps(c)+'\n').encode() for c in chunks]+[b'data: [DONE]\n'])
  with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{'NEWS_REPORT_PROVIDER':'freeai','FREEAI_TERMS_ACK':'1','FREEAI_PUBLIC_EVIDENCE_ONLY':'1','FREEAI_API_KEY':'fixture-only','NEWS_REPORT_STREAM':'1','NEWS_PROVIDER_MIN_INTERVAL':'0'}),patch('urllib.request.urlopen',return_value=Response()):
   m=ReportingModel(root);self.assertTrue(m.call('public test','Use only this fixture')['answer']);rows=[json.loads(p.read_text()) for p in (Path(root)/'configured-cache').glob('*.attempt-*.json')];self.assertEqual(rows[0]['reasoning_tokens'],20);self.assertEqual(rows[0]['visible_tokens'],10);self.assertEqual(rows[0]['reported_model'],'actual-free-model')
class PremiumContractTests(unittest.TestCase):
 setUp=ReaderServiceTests.setUp
 tearDown=ReaderServiceTests.tearDown
 call=ReaderServiceTests.call
 register=ReaderServiceTests.register
 def test_entitled_private_task_budget_cache_and_revoke_contract(self):
  from premium_reporting import premium_task
  self.register();view=self.call()[1];aid=view['account']['id'];s=dbstore(self.state);fid=self.call('/feeds',{'name':'Fixture research','include':''})[1]['id'];self.call('/profile',{'language':'English','structure':'brief','allow_paid_processing':True})
  section={'heading':'Finding','kind':'reported_claim','text':'The institution announced a programme, but the eventual benefits have not been demonstrated.','citations':['source:p1']}
  report={'id':'fixture-public','title':'Institution announces programme','standfirst':'The source describes plans.','category':'science','sections':[section],'variants':{},'units':{'source:p1':{'id':'source:p1','source':'source','text':section['text']}},'documents':[{'id':'source','url':'https://example.org/news','title':'Institution announcement'}],'review':{'approved':True},'created':'2026-12-23','updated':'2026-12-23','version':1}
  directory=self.state.parent/'editorial';directory.mkdir();(directory/'edition.json').write_text(json.dumps({'reports':{'fixture-public':report}}))
  with s.connect() as d:d.execute('INSERT INTO reader_memberships VALUES(?,?,?,?,?,?,?,?)',(aid,'cus_fixture','sub_fixture','active',time.time()+1000,0,time.time(),'test'))
  class Model:
   def __init__(self,*args,**kw):self.scope=args[1];self.free=self;self.cost=0
   def metrics(self,scope):return {'cost_usd':self.cost}
   def call(self,task,prompt,wait=False):
    self.cost+=.001
    if 'writing' in task:return {'title':report['title'],'standfirst':report['standfirst'],'sections':[section],'connections':[],'variants':{}}
    return {'approved':True,'issues':[],'limitations':'Synthetic contract verification only'}
  env={'NEWS_PREMIUM_ENABLED':'1','NEWS_ALLOW_PAID_REPORTING':'1','NEWS_PREMIUM_APPROVED_URL':'https://example.org/v1','NEWS_REPORT_API_URL':'https://example.org/v1','NEWS_PREMIUM_MODEL':'fixture','NEWS_REPORT_INPUT_USD_M':'0.15','NEWS_REPORT_OUTPUT_USD_M':'0.47','LACUNA_ACCOUNT_MONTHLY_USD':'1'}
  with patch.dict(os.environ,env),patch('premium_reporting.ReportingModel',Model):
   a={'id':aid};result=premium_task(s,a,{'feed_id':fid},self.state);self.assertTrue(result['private']);self.assertTrue(premium_task(s,a,{'feed_id':fid},self.state)['cached'])
   with s.connect() as d:d.execute("UPDATE reader_memberships SET status='canceled' WHERE account=?",(aid,))
   with self.assertRaises(ServiceError):premium_task(s,a,{'feed_id':fid},self.state)
