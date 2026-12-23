"""One durable personal/shared editorial worker; no account, paid fallback or topic prose rules."""
import json,os,time,hashlib,fcntl
from pathlib import Path
from editorial_engine import read,save,now
from intelligence_store import Store
from general_reporting import Reporter,POLICY
from free_inference import Deferred
from safe_sources import public_url

def corpus(state):
 from safe_sources import parse
 a=read(Path(state).parent/'editorial/acquisition.json',{});documents=list(a.get('documents',{}).values())
 # Use original raw structured data rather than NEWS-002's intentionally sparse field projection.
 for i,d in enumerate(documents):
  if d.get('type') in {'fda-enforcement','rss-corpus'}:
   p=Path(state).parent/'editorial/captures'/(d['id']+'-'+d['capture_sha256']+'.bin')
   if p.exists():
    try:documents[i]={**d,**parse(p.read_bytes(),d['url'],'application/json' if d['type']=='fda-enforcement' else 'application/rss+xml'),'id':d['id']}
    except ValueError:pass
 live=read(state,{});counts={}
 for e in sorted(live.get('events',{}).values(),key=lambda e:e.get('published') or '',reverse=True):
  if e['source'] not in {'fed','plos','nasa','bls','nih','sec','energy','mit','ecb'} or counts.get(e['source'],0)>=int(os.environ.get('NEWS_LEADS_PER_SOURCE','20')) or not e.get('excerpt'):continue
  counts[e['source']]=counts.get(e['source'],0)+1
  documents.insert(0,{'id':'lead-'+e['id'],'title':e['title'],'url':e['url'],'institution':e.get('source_name',e['source']),'category':e['category'],'kind':'government announcement' if e['source']=='fed' else 'scientific publication' if e['source']=='plos' else 'research institution','published':e.get('published'),'acquired':e.get('first_seen'),'capture_sha256':e['capture_sha256'],'content_sha256':e['fingerprint'],'paragraphs':[e['title'],e['excerpt']],'links':[],'geography':e['geography']})
 return documents

def investigate(store,assignment,documents,reporter,wait=False,tenant='shared'):
 """Ask what is missing, retrieve supported reference candidates, then reassess scope."""
 enriched=[]
 for d in documents:
  if d['id'].startswith('lead-') or d.get('method')=='feed':
   try:enriched.append(store.capture(d['url'],tenant=tenant,source='evidence-expansion'))
   except Exception:enriched.append(d)
  else:enriched.append(d)
 documents=list({d['url']:d for d in enriched}.values())
 inquiry=reporter.inquiry(assignment,documents,wait)
 save(reporter.base/('inquiry-'+assignment['id']+'.json'),inquiry)
 assignment['evidence_ids']=inquiry.get('evidence_ids',[])
 if not inquiry.get('ready') and assignment['evidence_ids']:
  # Index openings locate passages; read the actual retained evidence before deciding
  # that another network source is necessary. Missing index detail is not missing data.
  from general_reporting import compact
  evidence_docs,units=compact(documents,4000,assignment['title'],assignment['evidence_ids'])
  passages=[{'id':k,'text':v['text'],'parent':v.get('metadata',{}),'preceding_context':v.get('preceding_context','')} for k,v in units.items()]
  inquiry=reporter.model.call('investigation assessment',json.dumps({'assignment':assignment,'inquiry':inquiry,'sources':evidence_docs,'full_selected_passages':passages},ensure_ascii=False)+'\nAssess these actual retained source passages, beyond the earlier index openings. Return {"ready":true/false,"report_source_ids":["source IDs with useful supported findings for the article"],"evidence_ids":["exact IDs"],"gaps":["material missing evidence"],"retrieve":["at most 2 supplied URLs or public search queries if required"],"scope":"supported reporting scope","relationships":[]}. Choose a narrower informative report when justified; absent causal explanations or one missing dataset do not prevent reporting what the other sources establish. Sources that supply only background without a relevant finding may be omitted from this report. Do not turn missing material from an unnecessary source into a mandatory article section. Do not invent missing findings or relationships. Under 450 words.',wait)
  assignment['evidence_ids']=inquiry.get('evidence_ids',assignment['evidence_ids'])
  save(reporter.base/('assessment-'+assignment['id']+'.json'),inquiry)
 if inquiry.get('ready') is True:
  ids=inquiry.get('report_source_ids',[])
  if ids and all(s in {d['id'] for d in documents} for s in ids):documents=[d for d in documents if d['id'] in ids]
  return documents,inquiry
 links={l['url']:l.get('title','') for d in documents for l in d.get('links',[]) if l.get('url')}
 links.update({d['url']:d['title'] for d in documents})
 requests=inquiry.get('retrieve',[])[:2]
 acquired=[]
 for target in requests:
  if not isinstance(target,str):continue
  if target in links:
   try:acquired.append(store.capture(target,tenant=tenant,source='investigation'))
   except Exception as e:save(reporter.base/('retrieval-'+hashlib.sha256(target.encode()).hexdigest()[:12]+'.json'),{'url':target,'status':'unavailable','error':str(e),'absence_of_developments':False})
  else:
   # Crossref metadata discovery is public; personal external search requires objective-hosted consent.
   query=target[:180]
   if query.startswith(('http://','https://')):continue
   if tenant!='shared':
    save(reporter.base/('private-search-held-'+hashlib.sha256(query.encode()).hexdigest()[:12]+'.json'),{'status':'held','reason':'Private objective-derived search is not sent to a public search index under hosted-model consent alone'})
    continue
   from urllib.parse import urlencode
   url='https://api.crossref.org/works?'+urlencode({'query':query,'rows':3})
   try:acquired.append(store.capture(url,tenant=tenant,source='public-metadata-discovery'))
   except Exception as e:save(reporter.base/('search-'+hashlib.sha256(query.encode()).hexdigest()[:12]+'.json'),{'status':'unavailable','error':str(e)})
 if not acquired and not inquiry.get('ready'):raise ValueError('Further investigation required; no additional accessible evidence acquired: '+json.dumps(inquiry.get('gaps',[])))
 combined={d['url']:d for d in documents}
 for d in acquired:combined[d['url']]=d
 return list(combined.values()),inquiry

def shared_cycle(state,wait=False):
 root=Path(state).parent/'intelligence';store=Store(root);r=Reporter(root);docs=corpus(state);fingerprint=hashlib.sha256(json.dumps([(d['id'],d.get('content_sha256',d['capture_sha256'])) for d in docs],sort_keys=True).encode()).hexdigest();statusfile=root/'shared-status.json';status=read(statusfile,{})
 if status.get('fingerprint')==fingerprint and status.get('finished') and not status.get('held'):return status
 plan=r.select(docs,wait=wait);save(root/'shared-plan.json',plan);status={'fingerprint':fingerprint,'started':now(),'accepted':[],'held':[]};save(statusfile,status)
 edition=read(Path(state).parent/'editorial/edition.json',{'reports':{}})
 for assignment in plan.get('assignments',[])[:int(os.environ.get('NEWS_SHARED_REPORTS_PER_CYCLE','2'))]:
  selected=[d for d in docs if d['id'] in assignment.get('source_ids',[])];prior=next((x for x in edition['reports'].values() if x.get('topic_id')==assignment['id'] and x.get('policy')==POLICY),None)
  try:
   if not selected:raise ValueError('No acquired evidence selected')
   if assignment.get('investigate'):selected,inquiry=investigate(store,assignment,selected,r,wait)
   key=hashlib.sha256(json.dumps([(d['id'],d.get('content_sha256',d['capture_sha256'])) for d in selected]).encode()).hexdigest()
   if prior and prior.get('commission_key')==key:continue
   report=r.generate(assignment,selected,prior=prior,wait=wait);report['commission_key']=key;r.commit_shared(report,state);status['accepted'].append(report['id'])
  except Deferred:save(statusfile,status);raise
  except Exception as e:status['held'].append({'assignment':assignment,'reason':str(e)})
  save(statusfile,status)
 status['finished']=now();save(statusfile,status);return status

def personal_job(store,job,wait=True):
 tenant=job['tenant'];oid=job['objective_id'];objective=store.objective(tenant,oid);version=objective['version']
 if not objective['active']:return {'status':'paused','message':'Objective paused before processing'}
 with store.connect() as d:sources=[dict(s) for s in d.execute('SELECT * FROM sources WHERE tenant=? AND objective_id=? AND active=1',(tenant,oid))]
 if not sources:raise ValueError('Introduce at least one public source')
 documents=[]
 for s in sources:
  try:
   doc=store.capture(s['url'],s['frequency'],tenant,s['id']);documents.append(doc)
   with store.connect() as d:d.execute('UPDATE sources SET last_check=?,status=?,error=NULL WHERE id=?',(time.time(),'ok',s['id']))
  except Exception as e:
   with store.connect() as d:d.execute('UPDATE sources SET last_check=?,status=?,error=? WHERE id=?',(time.time(),'unavailable',str(e)[:300],s['id']))
 if not objective['hosted']:return {'status':'monitored','message':'Public sources monitored. Private objective remains local; hosted analysis is disabled.'}
 if not documents:raise ValueError('No accessible evidence; failures are not absence of developments')
 commission=objective['objective']+'\nDesired depth: '+objective['depth']+'\nMonitoring instructions (questions, not established facts): '+json.dumps([{k:s[k] for k in ['url','changes','subjects','relationships']} for s in sources],ensure_ascii=False)
 from editorial_engine import digest
 monitoring_key=digest([commission,sorted((d['id'],d.get('content_sha256',d['capture_sha256'])) for d in documents)])
 with store.connect() as d:row=d.execute('SELECT report FROM private_reports WHERE tenant=? AND objective_id=? ORDER BY created DESC LIMIT 1',(tenant,oid)).fetchone()
 previous=json.loads(row['report']) if row else None
 if previous and previous.get('monitoring_key')==monitoring_key:return {'status':'unchanged','report':previous['id'],'message':'Evidence and objective unchanged; no inference requested'}
 r=Reporter(store.root,'private:'+tenant+':'+oid)
 def guard():
  current=store.objective(tenant,oid)
  if current['version']!=version or not current['hosted'] or not current['active']:raise ValueError('Objective or consent changed; no further hosted request sent')
 r.model.guard=guard
 plan=r.select(documents,commission,wait);assignment=next(iter(plan.get('assignments',[])),None)
 if not assignment:raise ValueError('No useful report supported: '+json.dumps(plan.get('held',[])))
 selected=[d for d in documents if d['id'] in assignment['source_ids']]
 if assignment.get('investigate'):selected,inquiry=investigate(store,assignment,selected,r,wait,tenant)
 prior=previous
 if prior and prior.get('topic_id')!=assignment['id']:prior=None
 report=r.generate(assignment,selected,prior=prior,objective=commission,wait=wait)
 current=store.objective(tenant,oid)
 if current['version']!=version or not current['hosted'] or not current['active']:raise ValueError('Objective/consent changed during processing; result not adopted')
 report.update(objective_id=oid,private=True,monitoring_key=monitoring_key)
 with store.connect() as d:d.execute('INSERT OR REPLACE INTO private_reports VALUES(?,?,?,?,?)',(report['id'],tenant,oid,json.dumps(report,ensure_ascii=False),time.time()))
 return {'status':'completed','report':report['id']}

def loop(state,stop):
 store=Store(Path(state).parent/'intelligence');lock=(store.root/'worker.lock').open('a')
 try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:lock.close();return
 with store.connect() as db:db.execute("UPDATE jobs SET status='queued',updated=?,error='Resumed after worker interruption' WHERE status='running'",(time.time(),))
 next_shared=0
 while not stop.is_set():
  try:
   # Schedule due personal monitoring from each objective's actual frequency.
   with store.connect() as d:
    due=d.execute('SELECT DISTINCT s.tenant,s.objective_id FROM sources s JOIN objectives o ON o.id=s.objective_id AND o.tenant=s.tenant WHERE s.active=1 AND o.active=1 AND s.last_check+s.frequency<=?',(time.time(),)).fetchall()
   for row in due:store.enqueue(row['tenant'],row['objective_id'],'monitor')
   with store.connect() as d:
    job=d.execute("SELECT * FROM jobs WHERE status IN ('queued','deferred') AND updated<=? ORDER BY created LIMIT 1",(time.time(),)).fetchone()
    if job:d.execute("UPDATE jobs SET status='running',updated=? WHERE id=?",(time.time(),job['id']))
   if job:
    try:
     result=personal_job(store,dict(job));status=result['status'];error=None
    except Deferred as e:status='deferred';error=str(e)
    except Exception as e:status='held';error=str(e)
    with store.connect() as d:d.execute('UPDATE jobs SET status=?,updated=?,error=? WHERE id=?',(status,time.time()+(120 if status=='deferred' else 0),error,job['id']))
   if time.time()>=next_shared and os.environ.get('NEWS_AUTONOMOUS_SHARED','1')=='1':
    try:shared_cycle(state,wait=True)
    except Exception as e:save(store.root/'worker-status.json',{'at':now(),'error':str(e)})
    next_shared=time.time()+900
  except Exception as e:save(store.root/'worker-status.json',{'at':now(),'error':str(e)})
  stop.wait(10)
