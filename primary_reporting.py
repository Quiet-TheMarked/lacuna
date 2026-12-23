"""Two-call primary-source news: one factual draft and one whole-report check."""
import hashlib,json,time,re,os,fcntl
from pathlib import Path
from urllib.parse import urlsplit
from editorial_engine import read,save,digest,now,units_for,timestamp
from general_reporting import validate,POLICY
from free_inference import FreeModel,Deferred
from reporting_model import ReportingModel

def prior_for_source(reports,url,event_key=None):
 # A primary-source bulletin is not a revision of an earlier multi-source analysis.
 return next((r for r in reports.values() if {d['url'] for d in r.get('documents',[])}=={url} and r.get('event_key')==event_key),None)

def primary_evidence(doc,budget=8500):
 units={};remaining=budget
 for u in units_for(doc):
  if doc.get('focus_paragraphs') and u['id'] not in doc['focus_paragraphs']:continue
  # Source boilerplate is not news; retain complete paragraphs, never clipped claims.
  if re.match(r'Official websites|Secure .gov|Stay Connected|Citation:|Academic Editor:|Received:|Copyright:|Data Availability:|Funding:|Competing interests:|Abbreviations:|References|Read More',u['text'],re.I):continue
  cost=len(u['text'])+180
  if len(u['text'])>4000 or cost>remaining:continue
  units[u['id']]={**u,'metadata':{'title':doc['title'],'published':doc.get('published')},'preceding_context':'','heading_context':next((x.get('heading','') for x in doc.get('structure',[]) if x.get('paragraph_index')==int(u['id'].rsplit(':p',1)[1])-1),''),'sampled':False};remaining-=cost
  if len(units)>=24:break
 if not units:raise ValueError('No substantial primary evidence')
 return units

def generate_primary(root,doc,prior=None,wait=True,model=None,depth="auto",repair_remaining=1):
 rmodel=model or ReportingModel(Path(root)/'provider','shared');units=primary_evidence(doc,budget=getattr(rmodel,'evidence_budget',8500));evidence_key=digest([(doc['id'],doc.get('content_sha256',doc['capture_sha256']))])
 if prior and prior.get('evidence_key')==evidence_key and depth!='detailed':return prior
 if hasattr(rmodel,'operations'):rmodel.operations=[]
 source={k:doc.get(k) for k in ['id','title','url','institution','kind','published','chronology','media']}
 evidence=[{'id':k,'text':u['text'],'heading':u.get('heading_context','')} for k,u in units.items()]
 prompt=json.dumps({'primary_source':source,'evidence':evidence},ensure_ascii=False)+'\nWrite an original readable LACUNA primary-source report: direct, skeptical, precise and information-dense. Select the consequential development and explain what remains unestablished. Do not manufacture a connection, antagonist, quote, allegation or a joke. Commentary must be labeled. Report the actual development, why it matters within the evidence, and material limits. Attribute institutional assessments, scientific findings and forecasts. Research associations or laboratory assays are not treatment outcomes or established causation. Do not copy source prose, invent effects, comparisons, quotes or numbers, or infer events from publication time. Do not write about internal processing. Keep quantities and reference periods only when explicitly present in the cited passage; omit unnecessary quantities. One source is proportionate here. Return {"title":"accurate headline","standfirst":"one sentence","sections":[{"heading":"natural heading","kind":"reported_fact|reported_claim|interpretation|uncertainty","text":"original paragraph","citations":["exact evidence IDs"]}],"brief":[same block shape]}. Choose editorial depth from the actual evidence: a simple factual update may need 80–200 words; a standard report usually 300–650; a detailed research or policy report 650–1200; analysis can be longer when warranted and the model capacity permits. These are guides, never quotas. Do not pad, repeat the standfirst, use generic openings/conclusions, or invent context. For research explain the question, design/methods, findings, limitations and what the result does and does not establish. For legislation distinguish proposal, enactment, implementation and enforcement. Use natural sections, each with precise citations. Separately provide one short edition preserving central facts and material uncertainty. Stay within this response capacity: ' + str(getattr(rmodel,'writing_tokens',1450)) + ' tokens including JSON. If capacity limits detail, narrow scope honestly rather than truncate JSON.'
 if depth=='detailed' and getattr(rmodel,'writing_tokens',1450)<=1500:
  # Only evidence-rich detailed commissions need multiple reply-sized writing operations.
  # Every operation receives the same full evidence set, not one excerpt to paraphrase.
  report=None;sections=[];outline=['The development and principal findings','Methods, comparison groups and what was measured','Interpretation, uncertainty and practical significance within these passages']
  for index,focus in enumerate(outline):
   continuation=json.dumps({'part':index+1,'focus':focus,'already_covered':[{'heading':b['heading'],'summary':b['text'][:150]} for b in sections]},ensure_ascii=False)
   instruction='\nThis is a detailed research commission, written in reply-sized parts. Write only this part: '+continuation+'. Produce 2–3 substantive paragraphs for this part where evidence supports it, usually 200–350 words, never filler or repeating earlier parts. Keep the same JSON schema. Brief is needed only in part one. Do not infer clinical efficacy from laboratory assays or turn correlations into mechanisms. Absence of a demonstrated result in these passages must be scoped to these passages. Under 1450 tokens including JSON.'
   part=rmodel.call('primary detailed writing part '+str(index+1),prompt+instruction,wait)
   if report is None:report=part;brief=part.get('brief',[])
   sections+=part.get('sections',[])
  report['sections']=sections;report['brief']=brief
 else:report=rmodel.call('primary news writing',prompt,wait)
 report.update(category=doc.get('category','general'),connections=[],variants={})
 brief=report.pop('brief',[])
 validate(report,units,[doc['id']])
 if len(report['sections'])>30:raise ValueError('Oversized report held for bounded processing')
 if len(brief)==1:
  try:validate({**report,'variants':{'concise':brief}},units,[doc['id']]);report['variants']={'concise':brief}
  except ValueError:pass
 claims=[{'key':'headline','text':report['title']+'. '+report['standfirst'],'citations':list(dict.fromkeys(c for b in report['sections'] for c in b['citations']))}]+[{'key':'sections/'+str(i),**b} for i,b in enumerate(report['sections'])]+[{'key':'brief',**b} for b in report['variants'].get('concise',[])]
 proof=[{'id':k,'text':units[k]['text']} for k in sorted({c for b in claims for c in b['citations']})]
 check=json.dumps({'source':source,'claims':claims,'evidence':proof},ensure_ascii=False)+'\nVerify each claim against its cited full passages. Check headline, dates, quantities/reference periods, source attribution, scientific methods and material uncertainty. Attributed institutional claims are not independently established outcomes. Do not invent objections or read a stronger claim into a headline. A statement limited to these passages is not a claim about all possible evidence. Return {"verdicts":[{"key":"every exact claim key","supported":true/false,"reason":"material support or defect"}],"limitations":"bounds of this review"}. Every supplied key must receive a verdict. No rewrites; no optional stages.'
 batches=[];current=[]
 for claim in claims:
  trial=current+[claim];refs={c for b in trial for c in b['citations']}
  if current and len(json.dumps({'claims':trial,'evidence':[{'id':k,'text':units[k]['text']} for k in refs]},ensure_ascii=False))>getattr(rmodel,'review_budget',10500):batches.append(current);current=[]
  current.append(claim)
 if current:batches.append(current)
 reviews=[]
 for batch in batches:
  refs={c for b in batch for c in b['citations']};payload={'source':source,'claims':[{k:v for k,v in b.items() if k in {'key','text','citations'}} for b in batch],'evidence':[{'id':k,'text':units[k]['text']} for k in sorted(refs)]}
  instruction=check[check.index('\nVerify each claim'):]
  reviews.append(rmodel.call('primary news evidence check',json.dumps(payload,ensure_ascii=False)+instruction,wait))
 review={'verdicts':[v for part in reviews for v in part.get('verdicts',[])],'limitations':' '.join(part.get('limitations','') for part in reviews),'batches':len(reviews)};verdicts={v['key']:v for v in review['verdicts']}
 required={c['key'] for c in claims if c['key']!='brief'}
 if not all(verdicts.get(k,{}).get('supported') is True for k in required):
  failures=[verdicts.get(k,{'key':k,'reason':'No verdict'}) for k in required if verdicts.get(k,{}).get('supported') is not True]
  repair_payload=json.dumps({'source':source,'draft':report,'review_defects':failures,'evidence':proof},ensure_ascii=False)
  if repair_remaining and len(repair_payload)<12000:
   repaired=rmodel.call('primary news evidence repair',repair_payload+'\nRepair only the cited support defects. Preserve exact notice/legislative status, dates, source attribution and uncertainty. Formal records can support reporting, but do not turn a solicitation into an award or payment. Do not add claims to overcome a review. Return the complete title,standfirst,sections and brief JSON schema; every block has kind,text,heading,citations. Within 1450 output tokens.',wait)
   class RepairedDraft:
    def __getattr__(self,key):return getattr(rmodel,key)
    def call(self,task,prompt,wait=False):return repaired if task=='primary news writing' else rmodel.call(task,prompt,wait)
   return generate_primary(root,doc,prior,wait,RepairedDraft(),'auto',0)
  raise ValueError('Primary evidence review held: '+json.dumps(failures,ensure_ascii=False))

 if verdicts.get('brief',{}).get('supported') is not True:report['variants']={}
 rid=prior['id'] if prior else hashlib.sha256(('primary|'+doc.get('event_key',doc['url'])).encode()).hexdigest()[:20];stamp=now();version=prior['version']+1 if prior else 1
 report.update(id=rid,event_key=doc.get('event_key'),topic_id='primary-'+hashlib.sha256(doc['url'].encode()).hexdigest()[:16],version=version,source_ids=[doc['id']],documents=[{k:doc.get(k) for k in ['id','title','url','institution','kind','published','acquired','capture_sha256','authors','license_url','chronology','media']}],units=units,created=prior['created'] if prior else stamp,updated=stamp,history=(prior.get('history',[])+[{k:prior.get(k) for k in ['version','updated','title','evidence_key']}]) if prior else [],evidence_key=evidence_key,commission_context=digest(None),policy=POLICY,model={'provider':rmodel.provider,'name':rmodel.model,'operations':getattr(rmodel,'operations',[])},review={'approved':True,'issues':[],'primary_verdicts':review,'limitations':'Automated source-support check; not independent human editorial approval'},selection_reason='A current development reported by its original institutional or research publisher.',geography=doc.get('geography',['global']),locations=doc.get('locations',[]),editorial_depth=depth,status='AI-assisted primary-source reporting · LACUNA',method='AI-assisted primary-source reporting with claim-by-claim evidence verification; large reviews are batched without dropping evidence. Shared concise edition generated with the article. No autonomous cross-source synthesis claimed.',update_reason='New primary evidence incorporated' if prior else 'First verified primary-source edition',critical={'adverse':False,'serious_harm':False,'severity':0,'urgency':0,'credibility':0,'scope':'global','reason':'No exceptional adverse-event assessment made by this primary-source desk','citations':[],'expires':None},critical_verified=False)
 save(Path(root)/'public-history'/(rid+'-v'+str(version)+'.json'),report)
 return report

def commit_primary(report,state):
 lockpath=Path(state).parent/'editorial/commit.lock';lockpath.parent.mkdir(parents=True,exist_ok=True)
 with lockpath.open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX)
  path=Path(state).parent/'editorial/edition.json';edition=read(path,{'reports':{},'runs':[]});old=edition['reports'].get(report['id'])
  if old and old!=report and report['version']<=old['version']:
   save(Path(state).parent/'intelligence/public-history'/(old['id']+'-v'+str(old['version'])+'-previous.json'),old)
   report.update(version=old['version']+1,created=old['created'],history=old.get('history',[])+[{k:old.get(k) for k in ['version','updated','title','evidence_key']}])
  edition['reports'][report['id']]=report;edition['updated']=now();save(path,edition)

def primary_cycle(state,limit=None):
 from intelligence_worker import corpus
 from intelligence_store import Store
 root=Path(state).parent/'intelligence';root.mkdir(parents=True,exist_ok=True)
 with (root/'primary.lock').open('a') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:return {'status':'already running'}
  store=Store(root);status={'started':now(),'accepted':[],'held':[],'skipped_unchanged':0,'deferred_backoff':0,'duplicates_in_cycle':0,'candidates_considered':0};edition=read(Path(state).parent/'editorial/edition.json',{'reports':{}});jobs=read(root/'primary-jobs.json',{})
  model=ReportingModel(root/'provider','shared');candidates=[d for d in corpus(state) if d['id'].startswith('lead-') and urlsplit(d['url']).hostname in set(os.environ.get('NEWS_PRIMARY_HOSTS','www.nasa.gov,science.nasa.gov,www.federalreserve.gov,journals.plos.org,www.sec.gov,www.ncei.noaa.gov,news.mit.edu,www.ecb.europa.eu').split(',')) and not any(x in d['url'] for x in ['/image-article/apod-','/aeronautics-stem/']) and (not d.get('published') or timestamp(d['published'])>time.time()-30*86400)]
  for lead in read(root/'regional-status.json',{}).get('leads',[]):
   if timestamp(lead.get('published'))<time.time()-30*86400:continue
   candidates.append({'id':'regional-'+lead['fingerprint'][:16],'url':lead['url'],'title':lead['notice'],'category':'finance','geography':['Brazil','São Paulo'],'published':lead['published'],'locations':lead['locations'],'event_key':lead['source']+'|'+lead['notice'],'notice':lead['notice']})
  candidates.sort(key=lambda d:d.get('published') or '',reverse=True)
  # Round-robin subject queues prevent a high-volume publisher dominating the desk.
  groups={}
  for d in candidates:groups.setdefault(d.get('category','general'),[]).append(d)
  candidates=[]
  while any(groups.values()):
   for group in groups.values():
    if group:candidates.append(group.pop(0))
  status['queue_candidates']=len(candidates);attempts=0;seen=set();limit=limit or int(os.environ.get('NEWS_REPORTS_PER_CYCLE','4'));target=int(os.environ.get('NEWS_REPORTS_DAILY_TARGET','50'))
  today=time.strftime('%Y-%m-%d',time.gmtime());published=sum(r.get('created','').startswith(today) for r in edition['reports'].values());status['published_today']=published;status['daily_target']=target
  for lead in candidates:
   status['candidates_considered']+=1
   if published>=target:break
   lead_key=lead.get('event_key',lead['url'])
   if lead_key in seen:status['duplicates_in_cycle']+=1;continue
   seen.add(lead_key);fingerprint=None;prior=prior_for_source(edition['reports'],lead['url'],lead.get('event_key'));job=jobs.get(lead_key,{})
   if job.get('retry_at',0)>time.time():status['deferred_backoff']+=1;continue
   try:
    doc=store.capture(lead['url']);doc=dict(doc)
    if lead.get('event_key'):
     chosen=[u for u in units_for(doc) if lead['notice'] in u['text'] and 'OBJETO:' in u['text']]
     if len(chosen)!=1:raise ValueError('Notice identity ambiguous or no longer present; held')
     from regional_reporting import notice_chronology
     notice_chronology(chosen[0]['text'])
     doc.update(event_key=lead['event_key'],focus_paragraphs=[chosen[0]['id']],content_sha256=digest(chosen[0]['text']),locations=lead['locations'])
    doc['published']=doc.get('published') or lead.get('published');doc['geography']=lead.get('geography',['global']);doc['category']='health' if re.search(r'lymphoma|clinical|disease|cancer|vaccine|health',doc['title'],re.I) else 'environment' if re.search(r'cyclone|climate|temperature',doc['title'],re.I) else lead.get('category','science')
    if prior and doc.get('event_key') and prior.get('evidence_key')==digest([doc['event_key'],next(u['text'] for u in units_for(doc) if u['id'] in doc['focus_paragraphs'])]):status['skipped_unchanged']+=1;continue
    if prior and (prior.get('evidence_key')==digest([(doc['id'],doc.get('content_sha256',doc['capture_sha256']))]) or any(x.get('url')==doc['url'] and x.get('capture_sha256')==doc['capture_sha256'] for x in prior.get('documents',[]))):status['skipped_unchanged']+=1;continue
    # Refrain from repeatedly retrying the same held evidence after restart.
    fingerprint=doc.get('content_sha256',doc['capture_sha256'])
    if job.get('fingerprint')==fingerprint and job.get('retry_at',0)>time.time():continue
    attempts+=1;detailed_today=sum(r.get('editorial_depth')=='detailed' and r.get('created','').startswith(today) for r in edition['reports'].values());depth='detailed' if 'journals.plos.org' in doc['url'] and sum(map(len,doc.get('paragraphs',[])))>25000 and detailed_today<int(os.environ.get('NEWS_DETAILED_DAILY_TARGET','1')) else 'auto';report=__import__('regional_reporting').report_notice(doc,prior) if doc.get('event_key') else generate_primary(root,doc,prior,model=model,depth=depth);commit_primary(report,state);edition['reports'][report['id']]=report;status['accepted'].append(report['id']);published+=not bool(prior);jobs[lead_key]={'status':'published','fingerprint':fingerprint,'at':now()}
   except Deferred as exc:
    status['deferred']=str(exc);break
   except Exception as exc:
    status['held'].append({'url':lead['url'],'reason':str(exc)});jobs[lead_key]={'status':'held','reason':str(exc),'retry_at':time.time()+21600,'fingerprint':locals().get('fingerprint')}
   save(root/'primary-jobs.json',jobs);save(root/'primary-status.json',status)
   if attempts>=limit:break
  status['finished']=now();status['attempted_articles']=attempts;save(root/'primary-status.json',status);save(root/'primary-jobs.json',jobs);save(root/'production-runs'/(status['started'].replace(':','-')+'.json'),status);return status

def primary_schedule(state,stop):
 while not stop.is_set():
  try:
   from regional_acquisition import collect_regional
   collect_regional(state)
   primary_cycle(state)
  except Exception as exc:save(Path(state).parent/'intelligence/primary-status.json',{'at':now(),'status':'deferred','reason':str(exc)})
  stop.wait(int(os.environ.get('NEWS_PRODUCTION_INTERVAL','900')))
