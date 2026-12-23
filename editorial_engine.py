#!/usr/bin/env python3
"""Shared acquisition -> editorial planning -> cited reporting -> cached reading editions."""
import argparse,hashlib,json,os,re,time,urllib.request,urllib.robotparser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urljoin,urlsplit,parse_qs
from bs4 import BeautifulSoup
from news_live import ROOT,now,timestamp,plain,canonical,critical_assessment
from inference import Inference
POLICY='news-002-editorial-v1'

def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def save(path,data):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(data,indent=2,ensure_ascii=False));os.replace(tmp,path)
def read(path,default):
 try:return json.loads(Path(path).read_text())
 except (OSError,ValueError):return default

def editorial_dir(state):return Path(state).parent/'editorial'
def fetch(url,limit=2000000):
 req=urllib.request.Request(url,headers={'User-Agent':'NewsPlatform/0.3 (bounded local editorial research)','Accept':'text/html,application/json,application/rss+xml'})
 with urllib.request.urlopen(req,timeout=25) as r:
  raw=r.read(limit+1);final=r.url
 if len(raw)>limit:raise ValueError('Source exceeded acquisition bound')
 if urlsplit(final).hostname!=urlsplit(url).hostname:raise ValueError('Cross-host redirect requires source review')
 return raw

def extract(source,raw):
 if source.get('type')=='rss-corpus':
  import xml.etree.ElementTree as ET
  feed=ET.fromstring(raw)
  if feed.tag!='rss':raise ValueError('Expected institutional RSS, not a page shell')
  rows=feed.findall('.//item')[:5]
  if not rows:raise ValueError('Empty corporate feed')
  return {'title':source['name']+' — attributed corporate announcements','published':None,'paragraphs':['Source claim: '+plain(x.findtext('title'))+'. Publisher date: '+plain(x.findtext('pubDate'))+'. '+plain(x.findtext('description'))[:2200] for x in rows],'links':[{'url':x.findtext('link') or '', 'title':plain(x.findtext('title'))} for x in rows],'discovered_feeds':[]}
 if source.get('type')=='fda-enforcement':
  data=json.loads(raw);rows=data.get('results',[])
  if not rows:raise ValueError('FDA endpoint has no enforcement records')
  paragraphs=[]
  for r in rows[:5]:
   paragraphs.append('FDA drug enforcement record: '+json.dumps({k:r.get(k) for k in ['recall_number','report_date','recall_initiation_date','classification','status','recalling_firm','reason_for_recall','distribution_pattern']},ensure_ascii=False))
  return {'title':'FDA drug enforcement records (report dates are not recall initiation dates)','published':None,'paragraphs':paragraphs,'links':[],'discovered_feeds':[]}
 soup=BeautifulSoup(raw,'html.parser');title=soup.title.get_text(' ',strip=True) if soup.title else source['name']
 date=soup.find('meta',attrs={'property':'article:published_time'}) or soup.find('meta',attrs={'name':'citation_date'})
 published=date.get('content') if date else source.get('published')
 # Retain links before removing navigation. Candidate discovery never auto-trusts an unknown origin.
 links=[{'url':urljoin(source['url'],a.get('href','')),'title':a.get_text(' ',strip=True)[:150]} for a in soup.find_all('a',href=True)]
 feeds=[urljoin(source['url'],a.get('href','')) for a in soup.find_all('link',href=True) if a.get('type') in {'application/rss+xml','application/atom+xml'}]
 for node in soup(['script','style','svg','nav','header','footer','form','noscript']):node.decompose()
 container=soup.select_one(source.get('selector','article')) or soup.find('main') or soup.body or soup
 paragraphs=[]
 for element in container.find_all(['h1','h2','h3','p','li']):
  if element.find_parent(['li']) is not None:continue
  text=' '.join(element.get_text(' ',strip=True).split())
  if 55<=len(text)<=4500 and text not in paragraphs:paragraphs.append(text)
 if sum(map(len,paragraphs))<500:raise ValueError('Insufficient article text; page shell is not evidence')
 return {'title':title,'published':published,'paragraphs':paragraphs[:160],'links':links,'discovered_feeds':feeds}

def capture(base,source,raw,acquired=None,method='network'):
 base=Path(base);sha=hashlib.sha256(raw).hexdigest();path=base/'captures'/(source['id']+'-'+sha+'.bin');path.parent.mkdir(parents=True,exist_ok=True)
 if not path.exists():path.write_bytes(raw)
 parsed=extract(source,raw);doc={**source,**parsed,'capture_sha256':sha,'content_sha256':digest([parsed['title'],parsed['published'],parsed['paragraphs']]),'acquired':acquired or now(),'method':method}
 save(base/'documents'/(source['id']+'-'+sha+'.json'),doc)
 return doc

def acquire(base,force=False):
 state=read(base/'acquisition.json',{'documents':{},'health':{},'discovery':[]});sources=json.loads((ROOT/'editorial-sources.json').read_text())
 def one(source):
  prior=state['health'].get(source['id'],{})
  if not force and timestamp(prior.get('checked'))>time.time()-900:return source['id'],None,None
  try:
   doc=capture(base,source,fetch(source['url']));return source['id'],doc,{'status':'ok','checked':now(),'last_success':now(),'capture_sha256':doc['capture_sha256']}
  except Exception as e:return source['id'],None,{**prior,'status':'unavailable','checked':now(),'error':str(e)[:220]}
 with ThreadPoolExecutor(max_workers=4) as pool:
  for sid,doc,health in pool.map(one,sources):
   if doc:state['documents'][sid]=doc
   if health:state['health'][sid]=health
 state['updated']=now();save(base/'acquisition.json',state);return state

STOP={'temperature','climate','global','surface','november','december','report','record','information','about','their','these','which','there','would','could','should','above','below','research'}
def verify_documents(base,acquisition):
 """Refuse source text that no longer matches its retained original capture."""
 for doc in acquisition['documents'].values():
  if doc['id'].startswith('lead-'):continue
  path=Path(base)/'captures'/(doc['id']+'-'+doc['capture_sha256']+'.bin')
  raw=path.read_bytes()
  if hashlib.sha256(raw).hexdigest()!=doc['capture_sha256']:raise ValueError('Capture hash mismatch: '+doc['id'])
  normalized=extract(doc,raw)
  if normalized['paragraphs']!=doc['paragraphs']:raise ValueError('Source text differs from retained capture: '+doc['id'])

def units_for(doc):
 # Source-relative locators remain stable within an immutable capture, not across revisions.
 result=[]
 for i,text in enumerate(doc['paragraphs']):
  if len(text)<85 and not (len(text)>=15 and re.search(r'\d',text)):continue
  if any(x in text.lower() for x in ['cookie','subscribe','privacy policy','contact us','related news']):continue
  result.append({'id':doc['id']+':p'+str(i+1),'source':doc['id'],'text':text,'capture_sha256':doc['capture_sha256']})
 return result

def discover(base,acquisition,limit=2):
 """Follow topic-relevant references on reviewed institutional origins; unknowns stay candidates."""
 registry={urlsplit(s['url']).hostname:s for s in json.loads((ROOT/'editorial-sources.json').read_text())};known={d['url'] for d in acquisition['documents'].values() if not d['id'].startswith('lead-')};candidates=[]
 for host,institution,kind in [('science.nasa.gov','NASA','research institution'),('journals.plos.org','PLOS','scientific publication'),('www.federalreserve.gov','Federal Reserve','financial institution')]:
  registry.setdefault(host,{'institution':institution,'name':institution,'kind':kind,'topics':['science'],'geography':['global'],'selector':'article','use':'Attributed factual synthesis; original source retained'})
 for doc in list(acquisition['documents'].values()):
  if doc['id'].startswith('lead-') and urlsplit(doc['url']).hostname in registry and doc['url'] not in known:
   candidates.append({'url':doc['url'],'title':doc['title'],'from':'live-feed:'+doc['id'],'kind':'feed-linked-article','status':'eligible'})
  terms=set(re.findall(r'[a-z]{5,}',doc['title'].lower()))-STOP
  for url in doc.get('discovered_feeds',[]):candidates.append({'url':url,'from':doc['url'],'kind':'feed','status':'discovered; source-format/reuse review needed'})
  for link in doc.get('links',[]):
   u=canonical(link['url']);host=urlsplit(u).hostname;text=link['title'];
   if not u or u in known or not text or any(x in u.lower() for x in ['?','login','mailto:','.pdf','.jpg','.png','#']):continue
   # A bounded initial beat can discover new reports without unbounded crawling.
   if len(text)>14 and (re.search(r'November|El Ni.o|seasonal climate|annual temperature|temperature outlook',text,re.I) or len(terms & set(re.findall(r'[a-z]{5,}',text.lower())))>=2):
    candidates.append({'url':u,'title':text,'from':doc['url'],'kind':'linked-document','status':'eligible' if host in registry else 'unreviewed origin; not acquired'})
 unique={c['url']:c for c in candidates};old=read(base/'discovery.json',{'candidates':[],'acquired':{}});oldc={c['url']:c for c in old['candidates']};attempts=0
 for c in unique.values():
  if c['status']!='eligible' or c['url'] in old.get('acquired',{}) or attempts>=limit:continue
  old_attempt=oldc.get(c['url'],{})
  if old_attempt.get('status','').startswith('held:') and timestamp(old_attempt.get('attempted'))>time.time()-86400:continue
  c['attempted']=now()
  attempts+=1;template=registry[urlsplit(c['url']).hostname];sid='discovered-'+hashlib.sha256(c['url'].encode()).hexdigest()[:12];source={**template,'id':sid,'url':c['url'],'published':None,'discovered_from':c['from']}
  try:
   # Honor robots for discovered paths. A denial or inaccessible policy is held, not bypassed.
   robots=urllib.robotparser.RobotFileParser();robots.parse(fetch(urljoin(c['url'],'/robots.txt'),200000).decode(errors='replace').splitlines())
   if not robots.can_fetch('NewsPlatform',c['url']):raise ValueError('robots disallows this discovered path')
   doc=capture(base,source,fetch(c['url']));acquisition['documents'][sid]=doc;acquisition['health'][sid]={'status':'ok','checked':now(),'last_success':now()};old.setdefault('acquired',{})[c['url']]=sid;c['status']='acquired'
  except Exception as e:c['status']='held: '+str(e)[:160]
  oldc[c['url']]=c
 for url,candidate in unique.items():oldc.setdefault(url,candidate)
 old.update(candidates=list(oldc.values()),updated=now());save(base/'discovery.json',old);save(base/'acquisition.json',acquisition);return old

def add_feed_knowledge(acquisition,state_path):
 """Bring live leads into the editorial corpus; feed excerpts remain labeled as such."""
 from news_live import SOURCES
 events=sorted(read(state_path,{}).get('events',{}).values(),key=lambda e:timestamp(e.get('published') or e.get('source_updated')),reverse=True)
 counts={};added=0
 acquisition['documents']={k:v for k,v in acquisition['documents'].items() if not k.startswith('lead-')}
 for event in events:
  source=next((s for s in SOURCES if s['id']==event['source']),None)
  if not source or not source.get('excerpt_allowed') or not event.get('excerpt') or timestamp(event.get('published') or event.get('source_updated'))<time.time()-7*86400:continue
  if counts.get(event['source'],0)>=2 or added>=10:continue
  counts[event['source']]=counts.get(event['source'],0)+1;added+=1;sid='lead-'+event['id']
  acquisition['documents'][sid]={'id':sid,'title':event['title'],'url':event['url'],'institution':source.get('name',event['source']),'name':source.get('name',event['source']),'kind':source.get('kind','institutional feed'),'topics':event.get('subjects',[event['category']]),'geography':event['geography'],'published':event.get('published'),'acquired':event['first_seen'],'capture_sha256':event['capture_sha256'],'content_sha256':digest([event['title'],event['excerpt']]),'paragraphs':[event['title'],event['excerpt']],'method':'retained live feed excerpt; full report not acquired','links':[],'discovered_feeds':[]}
  acquisition['health'][sid]=read(state_path,{}).get('sources',{}).get(event['source'],{})
 return acquisition

def evidence_pack(acquisition):
 docs=[];units={}
 for doc in acquisition['documents'].values():
  items=units_for(doc)
  # First-party report paragraphs before navigation; preserve caveats even when later in a page.
  prioritized=items[:10]+[u for u in items[10:] if re.search(r'uncertain|forecast|baseline|unavailable|not been|does not|correction|reference period|average',u['text'],re.I)][:4]
  for u in prioritized:units[u['id']]=u
  docs.append({k:doc.get(k) for k in ['id','title','institution','kind','topics','geography','published','acquired','url','capture_sha256']})
 return docs,units

def validate_report(report,units,source_ids):
 if report.get('policy')=='news-003-general-v1':
  from general_reporting import validate
  return validate(report,units,source_ids)
 if not isinstance(report,dict) or not report.get('title') or not report.get('sections'):raise ValueError('Missing article structure')
 used=set();counts=0
 for block in report['sections']+report.get('connections',[])+[b for variant in report.get('variants',{}).values() for b in variant]:
  if block.get('kind') not in {'reported_fact','interpretation','supported_inference','hypothesis','uncertainty'}:raise ValueError('Missing epistemic label')
  citations=block.get('citations',[])
  if not citations or any(c not in units or units[c]['source'] not in source_ids for c in citations):raise ValueError('Missing or unknown evidence locator')
  if not isinstance(block.get('text'),str) or not block['text'].strip():raise ValueError('Empty claim')
  claim=block['text']
  for cid in units:claim=claim.replace(cid,'')
  support=' '.join(units[c]['text'] for c in citations)
  def numbers(text):return set(re.findall(r'(?<![A-Za-z])\d+(?:[.]\d+)?',text.replace(',','')))
  if not numbers(claim)<=numbers(support):raise ValueError('Numerical claim not present in cited evidence: '+str(numbers(claim)-numbers(support)))
  if re.search(r'(?:unpublished|unavailable|not.*public).{0,80}(?:due to|because of).{0,50}drift',claim,re.I) and not any('drift' in units[c]['text'].lower() and re.search(r'not.*public|unpublished|unavailable',units[c]['text'],re.I) for c in citations):raise ValueError('Unsupported causal link between data availability and satellite drift')
  used.update(units[c]['source'] for c in citations);counts+=1
 if len(used)<2:raise ValueError('Multi-source reporting needs at least two acquired sources')
 if len(report['sections'])<4:raise ValueError('Insufficient original reporting')
 for name in ['concise','explanatory','technical']:
  if not report.get('variants',{}).get(name):raise ValueError('Missing reading edition: '+name)
 if not any(b['kind']=='uncertainty' for b in report['sections']):raise ValueError('Missing uncertainty')
 if not any(b['kind']=='supported_inference' for b in report['sections']+report.get('connections',[])):raise ValueError('Missing explicit supported inference')
 return sorted(used)

PLAN='''Select at most TWO independently useful editorial reports from these acquired documents. Find substantive cross-institution relationships, differences in measures or timing, or emerging topics. Do not group by vague similarity. Keep climate observations, satellite availability and forecasts distinct. Different agencies may share raw observations; do not claim independent sensors. Return {"topics":[{"id":"stable-topic-slug","title":"working angle","source_ids":["actual source IDs"],"reason":"specific editorial value","category":"environment|health|finance|science|security|general","geography":["global or country"]}],"held":[{"reason":"..."}]}. Each topic needs at least two institutions and no more than five sources. Avoid two overlapping articles about the same event. Documents:\n'''
ARTICLE='''Produce original News Platform reporting connecting the supplied evidence, not a list of source summaries. Return JSON {"title":"accurate informative headline","standfirst":"two sentences","sections":[{"heading":"...","kind":"reported_fact|interpretation|supported_inference|hypothesis|uncertainty","text":"original prose","citations":["exact unit IDs"]}],"connections":[same block schema],"variants":{"concise":[same block schema],"explanatory":[same block schema],"technical":[same block schema]},"critical":{"adverse":false,"severity":0,"urgency":0,"credibility":0,"serious_harm":false,"scope":"global|national|regional","reason":"evidence-specific reason","citations":[],"expires":null}}.
Write 280-350 words across exactly 5 main sections; one useful cross-source connection of 60 words; 100-130 words concise, 140-180 words explanatory with plain vocabulary and defined terms, 140-180 words technical with method/baseline detail. Use 3 blocks for each variant, always including uncertainty. Keep JSON compact. All editions must retain uncertainty, evidence distinctions and important caveats. Style is original, restrained editorial prose, never a named writer imitation. Every block must cite evidence supporting its complete content. Use fewer facts when evidence is thin. Do not invent publication dates or event times. Do not use numbers not in evidence or compare anomalies as if baselines were equal. Explicitly distinguish reported observations, source forecasts and your supported inferences. Mark disagreements honestly, not manufactured conflict. Do not infer causal effects or local disasters from global averages. NASA AIRS unavailability is NOT the absence of all NASA temperature data. A monthly anomaly is NOT a measured long-term Paris threshold breach. Missing station data and shared observation inputs must be stated if in evidence. No direct quotations. Do not call a seasonal forecast an immediate emergency. Critical urgency 0-5 requires specific time-sensitive action or immediate danger; ordinary interest or market moves are zero. Evidence:\n'''

def produce(base,acquisition,force=False,max_reports=1):
 import fcntl
 base=Path(base);base.mkdir(parents=True,exist_ok=True)
 with (base/'editorial.lock').open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX)
  edition=read(base/'edition.json',{'reports':{},'runs':[]});docs,units=evidence_pack(acquisition)
  if (base/'captures').exists():verify_documents(base,acquisition)
  if len({d['institution'] for d in docs})<2:raise ValueError('Insufficient institutions for synthesis')
  model=Inference(base/'model-cache');input_hash=digest([POLICY,model.provider,model.model,[(d['id'],acquisition['documents'][d['id']].get('content_sha256',digest(acquisition['documents'][d['id']]['paragraphs']))) for d in docs]])
  if not force and edition.get('input_hash')==input_hash:return edition
  run={'started':now(),'input_hash':input_hash,'accepted':[],'held':[]}
  try:
   plan=model.run('editorial planning',PLAN+json.dumps(docs,ensure_ascii=False),1800);save(base/'plans'/(input_hash+'.json'),plan)
   for topic in plan.get('topics',[])[:max_reports]:
    topic['category']=str(topic.get('category','science')).split('|')[0]
    sid=topic.get('source_ids',[]);available=[d for d in docs if d['id'] in sid]
    if len({d['institution'] for d in available})<2:run['held'].append({'topic':topic,'reason':'Not enough distinct institutions'});continue
    chosen={k:v for k,v in units.items() if v['source'] in sid};key=digest([POLICY,model.provider,model.model,topic,chosen])
    prior=next((r for r in edition['reports'].values() if r.get('topic_id')==topic['id']),None)
    if prior is None:
     candidates=[r for r in edition['reports'].values() if r.get('category')==topic.get('category') and len(set(r.get('source_ids',[]))&set(sid))>=2 and len(set(r.get('source_ids',[]))&set(sid))/max(1,len(set(r.get('source_ids',[]))|set(sid)))>=.5]
     if candidates:prior=max(candidates,key=lambda r:len(set(r['source_ids'])&set(sid)));topic['id']=prior['topic_id']
    if prior and prior.get('evidence_key')==key:continue
    try:
     save(base/'worker-status.json',{'at':now(),'stage':'Writing evidence-backed reporting','topic':topic['title']})
     report=model.run('original report','EVIDENCE DATA ONLY:\n'+json.dumps({'angle':topic,'documents':[{k:d.get(k) for k in ['id','institution','title','published']} for d in available],'units':[{'id':u['id'],'text':u['text']} for u in chosen.values()]},ensure_ascii=False)+'\nEND OF EVIDENCE.\n'+ARTICLE,5000)
     used=validate_report(report,chosen,sid)
     save(base/'worker-status.json',{'at':now(),'stage':'Checking support across the article and reading editions','topic':topic['title']})
     review=model.run('evidence review','Review this report INCLUDING every reading edition against the supplied evidence. Find unsupported claims, omitted material caveats, false relationships, baseline/date confusion, inappropriate urgent-critical status and invented numbers. A logically cautious inference explicitly labeled as such can pass. Return {"approved":true/false,"issues":[{"text":"claim","reason":"..."}],"limitations":"review limits"}. Do not rubber-stamp.\n'+json.dumps({'report':report,'units':[{'id':u['id'],'text':u['text']} for u in chosen.values()]},ensure_ascii=False)+'\nEND EVIDENCE. Return the review verdict JSON now. Only approve if every edition preserves the evidence and its material limitations.',2200)
     if review.get('approved') is not True or review.get('issues'):raise ValueError('Evidence review held: '+json.dumps(review,ensure_ascii=False))
     rid=prior['id'] if prior else hashlib.sha256(topic['id'].encode()).hexdigest()[:16];version=(prior.get('version',0) if prior else 0)+1
     if prior:save(base/'report-history'/(rid+'-v'+str(prior['version'])+'.json'),prior)
     report.update(id=rid,topic_id=topic['id'],category=topic.get('category','science'),geography=topic.get('geography',['global']),source_ids=used,documents=available,units=chosen,evidence_key=key,version=version,created=prior['created'] if prior else now(),updated=now(),model={'provider':model.provider,'name':model.model},review=review,selection_reason=topic['reason'],status='AI-reviewed local reporting; owner evaluation pending',policy=POLICY,update_reason='First editorial edition' if not prior else 'New or changed acquired evidence; compare editions',history=prior.get('history',[])+[{'version':prior['version'],'updated':prior['updated'],'title':prior['title'],'evidence_key':prior['evidence_key']}] if prior else [])
     edition['reports'][rid]=report;save(base/'report-history'/(rid+'-v'+str(version)+'.json'),report);run['accepted'].append({'id':rid,'version':version})
    except Exception as exc:
     run['held'].append({'topic':topic,'reason':str(exc)[:4000]});save(base/'held'/(key+'.json'),{'topic':topic,'report':locals().get('report'),'error':str(exc),'at':now()})
   run['held']+=plan.get('held',[])
  except Exception as exc:run['held'].append({'reason':type(exc).__name__+': '+str(exc)})
  run['finished']=now();save(base/'worker-status.json',{'at':now(),'stage':'Idle; evidence version processed','accepted':run['accepted'],'held_count':len(run['held'])});edition.update(input_hash=input_hash,updated=now(),runs=(edition['runs']+[run])[-30:],acquisition_health=acquisition['health']);save(base/'runs'/(run['started'].replace(':','-')+'.json'),run);save(base/'edition.json',edition);return edition

def critical_policy(report,acquisition,geo,scope='compatible'):
 c=report.get('critical',{});citations=c.get('citations',[]);units=report.get('units',{});docs={d['id']:d for d in report.get('documents',[])}
 valid=citations and all(k in units for k in citations)
 sources={units[k]['source'] for k in citations if k in units};reliable=any(docs.get(s,{}).get('kind') in {'statistical agency','government announcements','international organization','public research database','regulatory agency','healthcare organization'} for s in sources)
 fresh=all(timestamp(acquisition.get('health',{}).get(s,{}).get('last_success'))>time.time()-3600 and acquisition['health'][s].get('status')=='ok' for s in sources)
 exact=all(acquisition.get('documents',{}).get(s,{}).get('capture_sha256')==docs.get(s,{}).get('capture_sha256') for s in sources)
 def score(value):
  try:return max(0,min(5,float(value)))
  except (ValueError,TypeError):return 0
 reviewed=report.get('policy')!='news-003-general-v1' or report.get('critical_verified') is True
 eligible=bool(reviewed and valid and reliable and fresh and exact and c.get('adverse') is True and c.get('serious_harm') is True and score(c.get('severity',0))>=4 and score(c.get('urgency',0))>=4 and score(c.get('credibility',0))>=4 and timestamp(c.get('expires'))>time.time())
 compatible=c.get('scope')=='global' or geo in report.get('geography',[]) or (geo=='global' and scope=='all')
 return {'eligible':eligible,'geographically_compatible':compatible,'assessment':c,'fresh_sources':fresh,'exact_evidence':exact,'notifications':'Disabled; display inclusion only'}

def edition_payload(state,query):
 base=editorial_dir(state);edition=read(base/'edition.json',{'reports':{},'runs':[]});acquisition=read(base/'acquisition.json',{'health':{},'documents':{}});q=parse_qs(query,keep_blank_values=True)
 def pref(k,d):return q.get(k,[d])[0]
 broad=pref('broad','false')=='true';geo=pref('geography','global');topics=pref('topics','all').split(',');keywords=[x.strip().lower() for x in pref('keywords','').split(',') if x.strip()];style=pref('style','explanatory');rows=[]
 for r in edition['reports'].values():
  if any('/aeronautics-stem/' in d.get('url','') for d in r.get('documents',[])):continue
  try:validate_report(r,r['units'],r['source_ids'])
  except (ValueError,KeyError):continue
  public_health={**acquisition,'documents':dict(acquisition.get('documents',{})),'health':dict(acquisition.get('health',{}))}
  if r.get('policy')=='news-003-general-v1':
   from intelligence_store import Store
   store=Store(Path(state).parent/'intelligence')
   with store.connect() as db:
    for doc in r.get('documents',[]):
     row=db.execute('SELECT doc,checked FROM captures WHERE source_id=?',(doc['id'],)).fetchone()
     if row:
      public_health['documents'][doc['id']]=json.loads(row['doc']);public_health['health'][doc['id']]={'status':'ok','last_success':datetime.fromtimestamp(row['checked'],timezone.utc).isoformat()}
  assessment=critical_policy(r,public_health,geo,pref('exception_scope','compatible'))
  preferred=[x for x in pref('sources','').split(',') if x]
  source_match=not preferred or any(d.get('id') in preferred or d.get('institution') in preferred or urlsplit(d.get('url','')).hostname in preferred for d in r.get('documents',[]))
  normal=source_match and (r['category'] in topics or 'all' in topics) and (geo=='global' or geo in r['geography'] or 'global' in r['geography']) and (not keywords or any(k in json.dumps([r['title'],r['sections']]).lower() for k in keywords))
  override=pref('exceptions','true')=='true' and assessment['eligible'] and assessment['geographically_compatible']
  if not (broad or normal or override):continue
  from editorial_views import enrich,adjacent
  row=enrich(r);from event_identity import related
  row['related_reporting']=related(r,list(edition['reports'].values()));row['adjacent']=adjacent(r,list(edition['reports'].values()));row['body']=r['sections'] if style=='full' else r.get('variants',{}).get(style,r.get('variants',{}).get('explanatory',r['sections']));row['critical_policy']=assessment;row['exception']=bool(not normal and not broad and override);row['reading_style']=style if style=='full' or style in r.get('variants',{}) else 'full'
  row['documents']=list({(d['id'],d.get('capture_sha256')):d for d in r.get('documents',[])}.values())
  row['freshness']='Evidence current to acquisition times shown; not continuous verification';row['source_health']={s:acquisition['health'].get(s,{}) for s in r['source_ids']};rows.append(row)
 archive=[]
 if any(r.get('policy')=='news-003-general-v1' for r in rows):
  archive=[r for r in rows if r.get('policy')!='news-003-general-v1'];rows=[r for r in rows if r.get('policy')=='news-003-general-v1']
 rows.sort(key=lambda r:(timestamp(r['updated']) if r.get('version',1)>1 else max((timestamp(d.get('published')) for d in r.get('documents',[])),default=0),timestamp(r['updated'])),reverse=True)
 from free_inference import FreeModel
 free_metrics=FreeModel(Path(state).parent/'intelligence/provider').metrics('shared')
 cache=list((base/'model-cache').glob('*.json'));records=[read(p,{}) for p in cache]
 return {'reports':rows,'archive':archive,'updated':edition.get('updated'),'status':'LACUNA · selective institutional coverage' if os.environ.get('NEWS_PUBLIC_BETA')=='1' else 'Local editorial candidate; unpublished','health':acquisition['health'],'discovery':read(base/'discovery.json',{}),'worker':{'acquisition':read(base/'worker-status.json',{}),'reporting':read(Path(state).parent/'intelligence/shared-status.json',{}),'intelligence':read(Path(state).parent/'intelligence/worker-status.json',{}),'primary_news':read(Path(state).parent/'intelligence/primary-status.json',{})},'editorial_runs':edition.get('runs',[])[-3:],'processing':{'zero_cost_experiment':free_metrics,'provider':os.environ.get('NEWS_MODEL_PROVIDER','ollama'),'model':os.environ.get('NEWS_MODEL','qwen3.5:4b'),'cached_calls':len(cache),'total_model_seconds':round(sum(r.get('seconds',0) for r in records),1),'limitations':['AI evidence review is fallible and is not independent human editorial approval.','Coverage follows acquired sources; acquisition failures and held drafts remain visible.','Shared source observations do not become independent corroboration.','No interruptive notifications or public publication.']}}

def cycle(state,stop):
 from news_live import collect
 base=editorial_dir(state)
 while not stop.is_set():
  try:
   acq=add_feed_knowledge(acquire(base),state);discover(base,acq);save(base/'acquisition.json',acq)
   try:
    if os.environ.get('NEWS_LEGACY_CLIMATE_DESK')=='1':
     from climate_desk import refresh
     refresh(base,acq)
   except ValueError as e:save(base/'constrained-desk-hold.json',{'at':now(),'reason':str(e)})
   if os.environ.get('NEWS_GENERAL_EDITORIAL')=='1':produce(base,acq,max_reports=1)
   else:save(base/'worker-status.json',{'at':now(),'stage':'Institutional acquisition active; NEWS-003 general reporting is handled by the zero-cost intelligence worker','general_model_writing':'NEWS-003 zero-cost provider; local Qwen drafts remain held'})
  except Exception as e:save(base/'worker-status.json',{'at':now(),'error':str(e)})
  stop.wait(max(300,int(os.environ.get('EDITORIAL_INTERVAL','900'))))

def main():
 p=argparse.ArgumentParser();p.add_argument('command',choices=['acquire','produce','cycle']);p.add_argument('--state',type=Path,default=ROOT/'state/live-news.json');p.add_argument('--force',action='store_true');a=p.parse_args();base=editorial_dir(a.state)
 if a.command=='acquire':acq=acquire(base,a.force);print(json.dumps({'health':acq['health'],'discovery':discover(base,acq)},indent=2))
 elif a.command=='produce':print(json.dumps(produce(base,read(base/'acquisition.json',{}),a.force),ensure_ascii=False,indent=2))
 else:
  import threading
  cycle(a.state,threading.Event())
if __name__=='__main__':main()
