"""Account-scoped premium generation with prepaid allowance reservation and evidence checks."""
import os,json,time,secrets,hashlib,fcntl
from pathlib import Path
from reader_service import ServiceError,member,profile,reports,select_reports
from reporting_model import ReportingModel
from general_reporting import validate
from editorial_engine import units_for

def premium_task(s,a,data,state):
 aid=a['id'];p=profile(s,aid);m=member(s,aid)
 if not m['active']:raise ServiceError('An active account-bound membership is required',402)
 if os.getenv('NEWS_PREMIUM_ENABLED')!='1' or os.getenv('NEWS_ALLOW_PAID_REPORTING')!='1':raise ServiceError('Paid inference is not activated by the owner',503)
 if not p['allow_paid_processing']:raise ServiceError('Enable the explicit approved-provider processing consent in your profile',403)
 if not os.getenv('NEWS_PREMIUM_APPROVED_URL') or os.getenv('NEWS_PREMIUM_APPROVED_URL')!=os.getenv('NEWS_REPORT_API_URL'):raise ServiceError('An approved private-data provider is not configured',503)
 fid=data.get('feed_id','')
 with s.connect() as d:f=d.execute('SELECT * FROM reader_feeds WHERE account=? AND id=?',(aid,fid)).fetchone()
 if not f:raise ServiceError('Feed not found',404)
 selected=select_reports(reports(state),json.loads(f['data']))[:3];rows=[r for r in reports(state) if r['id'] in {x['id'] for x in selected}]
 if not rows and not json.loads(f['data']).get('source_urls'):raise ServiceError('No checked evidence matches this feed; no invented briefing will be generated')
 lock=s.root/('premium-'+aid+'.lock')
 with lock.open('a') as stream:
  fcntl.flock(stream,fcntl.LOCK_EX)
  period=time.strftime('%Y-%m',time.gmtime());cap=float(os.getenv('LACUNA_ACCOUNT_MONTHLY_USD','0'));included=int(os.getenv('LACUNA_INCLUDED_BRIEFINGS','30'));units={};documents={};remaining=10000
  for r in rows:
   documents.update({d['id']:d for d in r['documents']})
   for key,u in r['units'].items():
    if len(u['text'])+100>remaining:continue
    units[key]=u;remaining-=len(u['text'])+100
  for url in json.loads(f['data']).get('source_urls',[]):
   doc=s.capture(url,frequency=int(json.loads(f['data']).get('cadence',3600)),tenant=aid,source='reader-feed:'+fid)
   documents[doc['id']]={k:doc.get(k) for k in ['id','title','url','institution','published','capture_sha256','acquired']}
   for u in units_for(doc):
    if len(u['text'])+100>remaining:continue
    units[u['id']]={**u,'metadata':{'title':doc['title'],'published':doc.get('published')}};remaining-=len(u['text'])+100
  if not units:raise ServiceError('No sufficient retained source evidence')
  # Refresh permitted captures before looking up a private result: changed custom
  # evidence must invalidate the cache, even if the feed/profile is unchanged.
  fingerprint=hashlib.sha256(json.dumps([p,f['data'],[(r['id'],r['version']) for r in rows],[(k,documents[k].get('capture_sha256')) for k in sorted(documents)],units],sort_keys=True).encode()).hexdigest()
  with s.connect() as d:previous=d.execute('SELECT id,data FROM reader_results WHERE account=? AND kind=?',(aid,'premium-'+fingerprint)).fetchone()
  if previous:return {'id':previous['id'],'cached':True,**json.loads(previous['data'])}
  ratein=float(os.getenv('NEWS_REPORT_INPUT_USD_M','0'));rateout=float(os.getenv('NEWS_REPORT_OUTPUT_USD_M','0'))
  if min(ratein,rateout)<=0 or cap<=0:raise ServiceError('Explicit token prices and a per-account budget are required',503)
  reserve=(50000*ratein+12000*rateout)/1000000;jid=secrets.token_hex(16)
  model=ReportingModel(s.root/'provider','private:'+aid+':'+fid,provider='openai-compatible',model=os.environ['NEWS_PREMIUM_MODEL']);model.provider='openai-compatible';model.model=os.environ['NEWS_PREMIUM_MODEL'];model.writing_tokens=5000
  with s.connect() as d:
   d.execute('BEGIN IMMEDIATE');usage=d.execute('SELECT count(*) n,coalesce(sum(max(reserved,cost)),0) spent FROM premium_usage WHERE account=? AND period=?',(aid,period)).fetchone()
   if usage['n']>=included or usage['spent']+reserve>cap:raise ServiceError('Your included generation or inference budget is exhausted for this month',402)
   d.execute('INSERT INTO premium_usage VALUES(?,?,?,?,?,?,?)',(jid,aid,period,'reserved',reserve,0,time.time()))
  baseline=model.free.metrics(model.scope)['cost_usd']
  try:
   evidence=[{'id':k,'text':v['text'],'published':v.get('metadata',{}).get('published')} for k,v in units.items()]
   payload={'profile':{k:v for k,v in p.items() if k not in {'allow_paid_processing','version'}},'question':json.loads(f['data']).get('questions',''),'documents':list(documents.values()),'evidence':evidence}
   report=model.call('premium briefing writing',json.dumps(payload,ensure_ascii=False)+'\nWrite a reader-directed evidence-backed briefing. Apply the requested language, depth, vocabulary, structure and comparison criteria. No false authorship. Do not add facts during translation. Distinguish facts, claims, interpretations and uncertainty. Never treat user preference as evidence. Return JSON {title,standfirst,sections:[{heading,kind:reported_fact|reported_claim|interpretation|uncertainty,text,citations:[exact evidence IDs]}],connections:[],variants:{}}. Every factual assertion needs supporting evidence. No invented dates, numbers, source connections or implied wrongdoing.',True)
   validate(report,units,list(documents))
   review=model.call('premium evidence verification',json.dumps({'report':report,'evidence':evidence},ensure_ascii=False)+'\nVerify the headline, standfirst and each section against cited evidence, including translated assertions, numbers, chronology, causal claims and limitations. Return {approved:true/false,issues:[{text,reason}],limitations}. Approve only if all material claims are supported; no edits.',True)
   if review.get('approved') is not True or review.get('issues'):raise ServiceError('The generated briefing was held by evidence verification. Existing results remain available.',409)
   if not member(s,aid)['active'] or profile(s,aid)['version']!=p['version']:raise ServiceError('Membership or profile changed during processing; result not adopted',409)
   result={**report,'units':units,'documents':list(documents.values()),'review':review,'private':True,'method':'Approved paid provider; account-scoped generation and evidence verification. Translation/style adaptation is not independent factual evidence.','created':time.time()}
   with s.connect() as d:d.execute('INSERT INTO reader_results VALUES(?,?,?,?,?,?)',(jid,aid,fid,'premium-'+fingerprint,json.dumps(result,ensure_ascii=False),time.time()))
   return {'id':jid,**result}
  finally:
   actual=max(0,model.free.metrics(model.scope)['cost_usd']-baseline)
   with s.connect() as d:d.execute('UPDATE premium_usage SET status=?,cost=?,reserved=? WHERE id=?',('completed' if 'result' in locals() else 'held',actual,0 if actual else reserve,jid))
