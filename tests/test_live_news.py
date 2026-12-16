import unittest, sys, json, tempfile
from pathlib import Path
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from news_live import select, normalize, SOURCES, payload, _collect, now, critical_assessment
from beta_service import application
class LiveNews(unittest.TestCase):
 def event(self,**kw):
  e=dict(id='x',source='nasa',title='Market update',url='https://example.org/',published=now(),source_updated=now(),event_time=None,excerpt='A routine positive Bitcoin price movement. Its future effect remains uncertain.',category='finance',geography=['global'],severity='ordinary',urgent=False,adverse=False,official=True,evidence_status='Single source; uncertain',capture_sha256='a',fingerprint='b',first_seen=now())
  e.update(kw);return e
 def state(self,event):return {'events':{event['id']:event},'sources':{'nasa':{'status':'ok','last_success':now()}}}
 def hazard(self,**kw):return self.event(severity='critical',urgent=True,adverse=True,scope='global',critical_basis='Structured severe adverse hazard',**kw)
 def test_positive_finance_cannot_override_science(self):self.assertEqual(select(self.state(self.event()),{'topics':['science']}),[])
 def test_negative_critical_has_explanation_but_no_notification(self):
  rows=select(self.state(self.hazard()),{'topics':['science']});self.assertTrue(rows[0]['exception_reason']);self.assertFalse(rows[0]['interrupt'])
 def test_regional_alert_does_not_override_wrong_geography(self):
  e=self.hazard();e.update(scope='regional',geography=['US','Florida'])
  self.assertEqual(select(self.state(e),{'topics':['science'],'geography':'Brazil'}),[])
 def test_disabled_and_stale_exceptions(self):
  s=self.state(self.hazard());self.assertEqual(select(s,{'topics':['science'],'exceptions':False}),[])
  s['sources']['nasa']['last_success']='2020-01-01T00:00:00+00:00';self.assertEqual(select(s,{'topics':['science']}),[])
 def test_unstructured_severity_is_insufficient(self):
  e=self.hazard();e.pop('critical_basis');self.assertEqual(select(self.state(e),{'topics':['science']}),[])
 def test_editorial_assessment_exact_version_expiry_and_harm(self):
  e=self.event();a={'x':dict(adverse=True,urgent=True,credible=True,serious_harm=True,fingerprint='b',expires=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),scope='global',reason='Verified systemic threat')}
  self.assertTrue(select(self.state(e),{'topics':['science']},a)[0]['exception'])
  a['x']['fingerprint']='old';self.assertEqual(select(self.state(e),{'topics':['science']},a),[])
 def test_formats_preserve_excerpt_uncertainty_identity(self):
  e=self.event();variants=[select(self.state(e),{'topics':['finance'],'format':f})[0] for f in ['brief','question','analytical','explanatory','narrative']]
  self.assertEqual(len(set(v['presentation'] for v in variants)),5)
  for v in variants:self.assertIn(e['excerpt'],v['presentation']);self.assertEqual(v['fingerprint'],e['fingerprint'])
 def test_broad_restores_filtered_content_and_source_filter(self):
  s=self.state(self.event());self.assertEqual(select(s,{'topics':['finance'],'sources':['who']}),[])
  self.assertEqual(len(select(s,{'topics':[],'sources':['who'],'geography':'Brazil','broad':True})),1)
 def test_keyword_industry_filter_is_reversible(self):
  s=self.state(self.event());self.assertEqual(select(s,{'topics':['finance'],'keywords':'energy'}),[])
  self.assertEqual(len(select(s,{'topics':['finance'],'keywords':'bitcoin'})),1)
  self.assertEqual(len(select(s,{'topics':['finance'],'keywords':'energy','broad':True})),1)
 def test_script_url_not_presented_as_source(self):
  self.assertEqual(normalize(SOURCES[0],b'<rss><channel><item><title>x</title><link>javascript:alert(1)</link></item></channel></rss>'),[])
 def test_earthquake_dates_are_not_conflated(self):
  data={'type':'FeatureCollection','features':[{'properties':{'time':1700000000000,'updated':1700000300000,'mag':5,'url':'https://example.org/quake'}}]}
  e=normalize(SOURCES[1],json.dumps(data).encode())[0];self.assertIsNone(e['published']);self.assertNotEqual(e['event_time'],e['source_updated'])
 def test_atom_and_headline_only_rights(self):
  source=next(s for s in SOURCES if s['type']=='atom');raw=b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>A finding</title><link href="https://example.org/study"/><published>2026-12-09T10:00:00Z</published><summary>Uncertain finding</summary></entry></feed>'
  self.assertEqual(normalize(source,raw)[0]['excerpt'],'Uncertain finding')
  source=next(s for s in SOURCES if s['id']=='who');raw=b'<rss><channel><item><title>News</title><link>https://example.org/</link><description>Restricted</description></item></channel></rss>'
  self.assertEqual(normalize(source,raw)[0]['excerpt'],'')
 def test_exact_url_duplicate_group_and_comparison(self):
  e=self.event();other=self.event(id='y',source='fed');s=self.state(e);s['events']['y']=other
  rows=select(s,{'broad':True});self.assertEqual(len(rows),1);self.assertNotEqual(rows[0]['related_accounts'][0]['source'],rows[0]['source'])
 def test_invalid_document_is_failure_not_empty_success(self):
  with self.assertRaises(ValueError):normalize(SOURCES[0],b'<html/>')
 def test_payload_empty_topics_remain_empty(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'state.json';p.write_text(json.dumps(self.state(self.event())))
   self.assertEqual(payload(p,'topics=&exceptions=false')['events'],[])
 def test_wsgi_routes_and_method(self):
  for path,method,want in [('/','GET','200'),('/healthz','GET','200'),('/state/live-news.json','GET','404'),('/api/feed','POST','405')]:
   out=[];body=application({'PATH_INFO':path,'REQUEST_METHOD':method},lambda s,h:out.append(s));self.assertTrue(out[0].startswith(want));self.assertTrue(body)
 def test_changed_versions_and_failed_checks_preserve_evidence(self):
  import news_live
  class Response:
   headers={}
   def __init__(self,title):self.raw=f'<rss><channel><item><title>{title}</title><link>https://example.org/news</link><pubDate>Wed, 09 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>'.encode()
   def __enter__(self):return self
   def __exit__(self,*args):pass
   def read(self,n):return self.raw
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'state.json'
   with patch('news_live.urllib.request.urlopen',return_value=Response('Original')):_collect(p)
   with patch('news_live.urllib.request.urlopen',return_value=Response('Revised')):_collect(p)
   before=json.loads(p.read_text());e=next(iter(before['events'].values()));self.assertEqual(e['version_history'][0]['title'],'Original')
   with patch('news_live.urllib.request.urlopen',side_effect=OSError('offline')):_collect(p)
   after=json.loads(p.read_text());self.assertEqual(before['events'],after['events']);self.assertTrue(list((p.parent/'captures').iterdir()));self.assertEqual(after['sources']['nasa']['status'],'unavailable')
if __name__=='__main__':unittest.main()
