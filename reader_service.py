"""Persistent accounts, reader profiles, monitored editions and Stripe entitlements.
Public reading is independent. Paid/private inference fails closed without setup.
"""
import os,json,time,secrets,hashlib,hmac,sqlite3,urllib.request,urllib.parse,re
from pathlib import Path
from http.cookies import SimpleCookie
from intelligence_store import Store
from editorial_engine import read,now

class ServiceError(ValueError):
 def __init__(self,message,status=400):super().__init__(message);self.status=status

def dbstore(state):
 s=Store(Path(state).parent/'intelligence')
 with s.connect() as d:d.executescript('''
CREATE TABLE IF NOT EXISTS reader_accounts(id TEXT PRIMARY KEY,email TEXT UNIQUE NOT NULL,password TEXT NOT NULL,tenant TEXT UNIQUE NOT NULL,recovery TEXT,created REAL);
CREATE TABLE IF NOT EXISTS reader_sessions(token TEXT PRIMARY KEY,account TEXT,csrf TEXT,expires REAL);
CREATE TABLE IF NOT EXISTS reader_profiles(account TEXT PRIMARY KEY,data TEXT NOT NULL,version INT NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS reader_feeds(id TEXT PRIMARY KEY,account TEXT,name TEXT,data TEXT,active INT,next_run REAL,updated REAL);
CREATE TABLE IF NOT EXISTS reader_results(id TEXT PRIMARY KEY,account TEXT,feed TEXT,kind TEXT,data TEXT,created REAL);
CREATE TABLE IF NOT EXISTS reader_feedback(id TEXT PRIMARY KEY,account TEXT,article TEXT,kind TEXT,text TEXT,status TEXT,suggestion TEXT,created REAL);
CREATE TABLE IF NOT EXISTS reader_memberships(account TEXT PRIMARY KEY,customer TEXT UNIQUE,subscription TEXT UNIQUE,status TEXT,expires REAL,cancel_at_end INT,checked REAL,mode TEXT);
CREATE TABLE IF NOT EXISTS stripe_events(id TEXT PRIMARY KEY,status TEXT,at REAL);
CREATE TABLE IF NOT EXISTS reader_limits(bucket TEXT,window INT,n INT,PRIMARY KEY(bucket,window));
CREATE TABLE IF NOT EXISTS reader_tasks(id TEXT PRIMARY KEY,account TEXT,feed TEXT,status TEXT,error TEXT,created REAL,updated REAL);
CREATE TABLE IF NOT EXISTS premium_usage(id TEXT PRIMARY KEY,account TEXT,period TEXT,status TEXT,reserved REAL,cost REAL,created REAL);
''')
 return s

def cookie(environ,name):
 c=SimpleCookie()
 try:c.load(environ.get('HTTP_COOKIE',''));return c[name].value if name in c else ''
 except Exception:return ''

def account(s,environ):
 raw=cookie(environ,'lacuna_account')
 if not raw:return None
 with s.connect() as d:r=d.execute('SELECT a.*,s.csrf FROM reader_sessions s JOIN reader_accounts a ON a.id=s.account WHERE s.token=? AND s.expires>?',(hashlib.sha256(raw.encode()).hexdigest(),time.time())).fetchone()
 return dict(r) if r else None

def member(s,aid):
 with s.connect() as d:r=d.execute('SELECT * FROM reader_memberships WHERE account=?',(aid,)).fetchone()
 r=dict(r) if r else {'status':'free','expires':0,'cancel_at_end':0,'mode':'unconfigured'}
 r['active']=r['status'] in {'active','trialing'} and r['expires']>time.time();return r

def price():return {'currency':os.getenv('LACUNA_PRICE_CURRENCY','usd'),'monthly_amount':int(os.getenv('LACUNA_PRICE_CENTS','700')),'included_briefings':int(os.getenv('LACUNA_INCLUDED_BRIEFINGS','30')),'sources':int(os.getenv('LACUNA_PREMIUM_SOURCES','10')),'approved':os.getenv('LACUNA_LIVE_PRICE_APPROVED')=='1'}

def stripe_ready():
 key=os.getenv('STRIPE_SECRET_KEY','');live=key.startswith('sk_live_')
 if not key:return False,'Stripe test credentials are not configured'
 if live and (os.getenv('LACUNA_LIVE_PAYMENTS')!='1' or not price()['approved'] or not os.getenv('LACUNA_TERMS_URL')):return False,'Live checkout requires owner-approved price, terms and merchant activation'
 if not key.startswith(('sk_test_','sk_live_')):return False,'Unsupported Stripe key configuration'
 return bool(os.getenv('STRIPE_PRICE_ID') and os.getenv('STRIPE_WEBHOOK_SECRET')),'Stripe price and webhook configuration required'

def stripe(method,path,data=None,idempotency=None):
 key=os.getenv('STRIPE_SECRET_KEY','')
 if not key:raise ServiceError('Stripe is not configured',503)
 body=urllib.parse.urlencode(data or {}).encode() if method=='POST' else None
 headers={'Authorization':'Bearer '+key,'Stripe-Version':'2026-12-16.endive'}
 if idempotency:headers['Idempotency-Key']=idempotency
 try:
  with urllib.request.urlopen(urllib.request.Request('https://api.stripe.com/v1/'+path,body,headers,method=method),timeout=25) as r:return json.load(r)
 except Exception:raise ServiceError('Payment provider request failed; retry safely or use the customer portal',502)

def authenticate(s,a):
 token=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(24)
 with s.connect() as d:d.execute('INSERT INTO reader_sessions VALUES(?,?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),a['id'],csrf,time.time()+30*86400))
 return token,csrf

def password(text,salt=None):
 if not 12<=len(text)<=200:raise ServiceError('Use a password of 12–200 characters')
 salt=salt or secrets.token_hex(16);value=hashlib.scrypt(text.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex();return salt+':'+value

def profile(s,aid):
 with s.connect() as d:r=d.execute('SELECT * FROM reader_profiles WHERE account=?',(aid,)).fetchone()
 return {'language':'English','length':'standard','technical_level':'familiar','structure':'brief','traits':'Direct, precise, explicit uncertainty','critical_lens':'Evidence strength','comparison_criteria':'','terminology':'','allow_paid_processing':False,**(json.loads(r['data']) if r else {}),'version':r['version'] if r else 0}

def reports(state):return [r for r in read(Path(state).parent/'editorial/edition.json',{'reports':{}})['reports'].values() if r.get('review',{}).get('approved') and not r.get('private') and all('/aeronautics-stem/' not in d.get('url','') for d in r.get('documents',[]))]

def select_reports(rows,feed):
 include=[x.strip().lower() for x in str(feed.get('include','')).split(',') if x.strip()];exclude=[x.strip().lower() for x in str(feed.get('exclude','')).split(',') if x.strip()];places=feed.get('places',[]);subjects=feed.get('subjects',[]);selected=[]
 for r in rows:
  text=json.dumps([r['title'],r['standfirst'],r['sections']],ensure_ascii=False).lower();why=[]
  if include and not any(x in text for x in include):continue
  if any(x in text for x in exclude):continue
  if subjects and r.get('category') not in subjects:continue
  if feed.get('preferred_sources') and not any(d.get('institution') in feed['preferred_sources'] for d in r['documents']):continue
  if include:why.append('Matches: '+', '.join(x for x in include if x in text))
  location_ids=[x.get('id') if isinstance(x,dict) else x for x in r.get('locations',[])]
  direct=[p.get('name',p.get('id')) for p in places if p.get('id') in location_ids]
  if direct:why.append('Direct locality coverage: '+', '.join(direct))
  elif places:why.append('Broader context; no direct locality match established')
  selected.append({'id':r['id'],'title':r['title'],'url':'/article/'+r['id'],'published':r.get('created'),'updated':r.get('updated'),'category':r.get('category'),'locations':r.get('locations',[]),'reason':'; '.join(why) or 'Within the selected broad coverage','summary':' '.join(b['text'] for b in r.get('variants',{}).get('concise',r['sections'][:1])),'sources':[{'title':d['title'],'url':d['url'],'institution':d.get('institution')} for d in r['documents']]})
 selected.sort(key=lambda r:r.get('updated') or '',reverse=True);selected.sort(key=lambda r:0 if 'Direct locality' in r['reason'] else 1)
 return selected[:30]

def briefing(s,aid,fid,state):
 with s.connect() as d:f=d.execute('SELECT * FROM reader_feeds WHERE account=? AND id=?',(aid,fid)).fetchone()
 if not f:raise ServiceError('Feed not found',404)
 p=profile(s,aid);items=select_reports(reports(state),json.loads(f['data']));result={'title':f['name'],'method':'Deterministic selection of existing verified reporting; no new AI analysis or translation','source_observations':[], 'profile':{k:p[k] for k in ['language','length','structure','technical_level']},'language_note':'Original article language retained; this preview does not translate.','items':items[:3 if p['length']=='concise' else 12],'created':now(),'coverage_gaps':[] if items else ['No verified articles match the current criteria. Broaden the feed or add permitted sources; no local stories were invented.']}
 for url in json.loads(f['data']).get('source_urls',[]):
  try:
   doc=s.capture(url,frequency=int(json.loads(f['data']).get('cadence',3600)),tenant=aid,source='reader-feed:'+fid)
   result['source_observations'].append({'url':url,'title':doc['title'],'published':doc.get('published'),'excerpt':' '.join(doc['paragraphs'][:2])[:1000],'method':'Retained public-source observation; not a newly written report'})
  except Exception as exc:result['source_observations'].append({'url':url,'status':'unavailable','reason':str(exc)[:250]})
 rid=secrets.token_hex(16)
 with s.connect() as d:
  d.execute('INSERT INTO reader_results VALUES(?,?,?,?,?,?)',(rid,aid,fid,'monitored-feed',json.dumps(result,ensure_ascii=False),time.time()));d.execute('UPDATE reader_feeds SET next_run=? WHERE account=? AND id=?',(time.time()+int(json.loads(f['data']).get('cadence',3600)),aid,fid))
 return {'id':rid,**result}

def sync_subscription(s,sub,expected_account=None):
 aid=sub.get('metadata',{}).get('lacuna_account');customer=sub.get('customer');customer=customer.get('id') if isinstance(customer,dict) else customer
 with s.connect() as d:bound=d.execute('SELECT account FROM reader_memberships WHERE customer=?',(customer,)).fetchone()
 if not aid or (expected_account and aid!=expected_account) or not bound or bound['account']!=aid:raise ServiceError('Subscription account binding failed',400)
 items=sub.get('items',{}).get('data',[])
 if not any((i.get('price',{}).get('id')==os.getenv('STRIPE_PRICE_ID')) for i in items):raise ServiceError('Subscription price mismatch')
 expires=sub.get('current_period_end') or max((i.get('current_period_end',0) for i in items),default=0)
 mode='live' if sub.get('livemode') else 'test'
 if (mode=='live')!=os.getenv('STRIPE_SECRET_KEY','').startswith('sk_live_'):raise ServiceError('Payment mode mismatch')
 with s.connect() as d:d.execute('UPDATE reader_memberships SET subscription=?,status=?,expires=?,cancel_at_end=?,checked=?,mode=? WHERE account=?',(sub['id'],sub['status'],expires,int(sub.get('cancel_at_period_end',False)),time.time(),mode,aid))
 return member(s,aid)

def webhook(s,raw,signature):
 secret=os.getenv('STRIPE_WEBHOOK_SECRET','')
 if not secret:raise ServiceError('Webhook is unconfigured',503)
 try:
  parts=signature.split(',');timestamp=int(next(p[2:] for p in parts if p.startswith('t=')));values=[p[3:] for p in parts if p.startswith('v1=')]
 except Exception:raise ServiceError('Invalid Stripe signature')
 expected=hmac.new(secret.encode(),str(timestamp).encode()+b'.'+raw,hashlib.sha256).hexdigest()
 if abs(time.time()-timestamp)>300 or not any(hmac.compare_digest(expected,v) for v in values):raise ServiceError('Invalid Stripe signature')
 event=json.loads(raw)
 if not re.fullmatch(r'evt_[A-Za-z0-9_]+',event.get('id','')):raise ServiceError('Invalid event')
 with s.connect() as d:
  prior=d.execute('SELECT status FROM stripe_events WHERE id=?',(event['id'],)).fetchone()
  if prior and prior['status']=='complete':return {'received':True,'duplicate':True}
  d.execute('INSERT OR REPLACE INTO stripe_events VALUES(?,?,?)',(event['id'],'processing',time.time()))
 obj=event['data']['object'];sid=obj.get('subscription') if event['type'].startswith(('invoice.','checkout.')) else obj.get('id')
 if isinstance(sid,dict):sid=sid.get('id')
 if not sid and event['type'].startswith('invoice.'):sid=obj.get('parent',{}).get('subscription_details',{}).get('subscription')
 if event['type'].startswith(('customer.subscription.','invoice.','checkout.session.completed')) and sid:
  sub=stripe('GET','subscriptions/'+urllib.parse.quote(sid,safe=''));sync_subscription(s,sub)
 with s.connect() as d:d.execute('UPDATE stripe_events SET status=? WHERE id=?',('complete',event['id']))
 return {'received':True}

def handle(environ,state):
 s=dbstore(state);path=environ.get('PATH_INFO','');method=environ.get('REQUEST_METHOD','GET');a=account(s,environ);headers=[]
 def response(obj,status=200):return str(status)+' '+{200:'OK',201:'Created',400:'Bad Request',401:'Unauthorized',402:'Payment Required',403:'Forbidden',404:'Not Found',409:'Conflict',429:'Too Many Requests',502:'Bad Gateway',503:'Service Unavailable',202:'Accepted'}.get(status,'Error'),obj,headers
 try:
  if method=='POST':
   length=int(environ.get('CONTENT_LENGTH','0'))
   if length<=0 or length>30000:raise ServiceError('Request body must be 1–30000 bytes')
   raw=environ['wsgi.input'].read(length)
   if path=='/api/stripe/webhook':return response(webhook(s,raw,environ.get('HTTP_STRIPE_SIGNATURE','')))
   if environ.get('HTTP_ORIGIN') not in {'http://'+environ.get('HTTP_HOST',''),'https://'+environ.get('HTTP_HOST','')}:raise ServiceError('Same-origin request required',403)
   data=json.loads(raw)
   # Bound authentication and all authenticated mutations; no client entitlement flags.
   bucket=hashlib.sha256((environ.get('REMOTE_ADDR','')+'|'+(a['id'] if a else '')).encode()).hexdigest();window=int(time.time()//60)
   with s.connect() as d:
    d.execute('DELETE FROM reader_limits WHERE window<?',(window-2,));d.execute('INSERT INTO reader_limits VALUES(?,?,1) ON CONFLICT(bucket,window) DO UPDATE SET n=n+1',(bucket,window));n=d.execute('SELECT n FROM reader_limits WHERE bucket=? AND window=?',(bucket,window)).fetchone()[0]
   if n>15:raise ServiceError('Please wait before trying again',429)
   auth=path.rsplit('/',1)[-1]
   if path.startswith('/api/service/auth/'):
    email=str(data.get('email','')).strip().lower()
    if not re.fullmatch(r'[^\s@]{1,100}@[^\s@]{1,120}\.[^\s@]{2,30}',email) and auth!='logout':raise ServiceError('Enter a valid email')
    with s.connect() as d:existing=d.execute('SELECT * FROM reader_accounts WHERE email=?',(email,)).fetchone()
    if auth=='register':
     if existing:raise ServiceError('Unable to register this account; use sign in or recovery',409)
     legacy,_=s.session(cookie(environ,'news_session'));recovery=secrets.token_urlsafe(32);aid=secrets.token_hex(16)
     try:
      with s.connect() as d:d.execute('INSERT INTO reader_accounts VALUES(?,?,?,?,?,?)',(aid,email,password(str(data.get('password',''))),legacy['tenant'],hashlib.sha256(recovery.encode()).hexdigest(),time.time()))
     except sqlite3.IntegrityError:raise ServiceError('Unable to register account',409)
     a={'id':aid};result={'recovery_code':recovery,'message':'Save this recovery code securely. It is shown once; email recovery is not configured.'}
    elif auth in {'login','recover'}:
     if auth=='login':
      stored=existing['password'] if existing else password('dummy-password-not-valid')
      try:valid=hmac.compare_digest(stored,password(str(data.get('password','')),stored.split(':')[0]))
      except ValueError:valid=False
     else:valid=bool(existing and hmac.compare_digest(existing['recovery'],hashlib.sha256(str(data.get('recovery_code','')).encode()).hexdigest()))
     if not existing or not valid:raise ServiceError('Invalid credentials',401)
     a=dict(existing);result={}
     if auth=='recover':
      recovery=secrets.token_urlsafe(32)
      with s.connect() as d:d.execute('UPDATE reader_accounts SET password=?,recovery=? WHERE id=?',(password(str(data.get('new_password',''))),hashlib.sha256(recovery.encode()).hexdigest(),a['id']));d.execute('DELETE FROM reader_sessions WHERE account=?',(a['id'],))
      result['recovery_code']=recovery
    elif auth=='logout':
     if not a or not secrets.compare_digest(environ.get('HTTP_X_CSRF_TOKEN',''),a['csrf']):raise ServiceError('CSRF token required',403)
     with s.connect() as d:d.execute('DELETE FROM reader_sessions WHERE token=?',(hashlib.sha256(cookie(environ,'lacuna_account').encode()).hexdigest(),))
     headers.append(('Set-Cookie','lacuna_account=; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=0'));return response({'signed_out':True})
    else:raise ServiceError('Not found',404)
    token,csrf=authenticate(s,a);headers.append(('Set-Cookie','lacuna_account='+token+'; Path=/; HttpOnly; '+('Secure; ' if os.getenv('NEWS_PUBLIC_BETA')=='1' else '')+'SameSite=Lax; Max-Age=2592000'));return response({**result,'csrf':csrf,'signed_in':True})
   if not a:raise ServiceError('Sign in to use your persistent intelligence account',401)
   if not secrets.compare_digest(environ.get('HTTP_X_CSRF_TOKEN',''),a['csrf']):raise ServiceError('CSRF token required',403)
   aid=a['id']
   if path=='/api/service/profile':
    fields=['language','length','technical_level','structure','traits','critical_lens','comparison_criteria','terminology'];p={k:str(data.get(k,''))[:1500] for k in fields};p['allow_paid_processing']=data.get('allow_paid_processing') is True
    if p['structure'] not in {'brief','essay','timeline','table','structured analysis'}:raise ServiceError('Unknown briefing structure')
    with s.connect() as d:d.execute('INSERT INTO reader_profiles VALUES(?,?,1) ON CONFLICT(account) DO UPDATE SET data=excluded.data,version=version+1',(aid,json.dumps(p)))
    return response({'profile':profile(s,aid)})
   if path=='/api/service/feeds':
    with s.connect() as d:old=d.execute('SELECT * FROM reader_feeds WHERE id=? AND account=?',(data.get('id',''),aid)).fetchone();count=d.execute('SELECT count(*) FROM reader_feeds WHERE account=?',(aid,)).fetchone()[0]
    if data.get('id') and not old:raise ServiceError('Feed not found',404)
    if data.get('delete'):
     with s.connect() as d:d.execute('DELETE FROM reader_results WHERE account=? AND feed=?',(aid,old['id']));d.execute('DELETE FROM reader_feeds WHERE account=? AND id=?',(aid,old['id']))
     return response({'deleted':True})
    if not old and count>=(10 if member(s,aid)['active'] else 2):raise ServiceError('Feed allowance reached',402)
    cadence=int(data.get('cadence',3600));cadence=max(3600,cadence) if member(s,aid)['active'] else max(21600,cadence)
    places=data.get('places',[])
    if not isinstance(places,list) or any(not isinstance(p,dict) or re.search(r'\d',str(p.get('name',''))) or p.get('level') not in {'country','region','city','neighborhood'} for p in places):raise ServiceError('Use coarse country, region, city or neighborhood names; no street addresses')
    from safe_sources import public_url
    source_urls=data.get('source_urls',[])
    if isinstance(source_urls,str):source_urls=[x.strip() for x in source_urls.splitlines() if x.strip()]
    if not isinstance(source_urls,list) or len(source_urls)>(price()['sources'] if member(s,aid)['active'] else 2):raise ServiceError('Custom source allowance exceeded',402)
    source_urls=[public_url(x)[0] for x in source_urls]
    with s.connect() as d:other=[json.loads(row['data']).get('source_urls',[]) for row in d.execute('SELECT data FROM reader_feeds WHERE account=? AND id<>?',(aid,data.get('id','')))]
    if len(set(source_urls+[u for group in other for u in group]))>(price()['sources'] if member(s,aid)['active'] else 2):raise ServiceError('Account-wide custom source allowance reached',402)
    clean={k:str(data.get(k,''))[:2000] for k in ['include','exclude','questions','entities','delivery_style']};clean.update(source_urls=source_urls,cadence=min(cadence,604800),places=data.get('places',[])[:8],subjects=data.get('subjects',[])[:20],preferred_sources=data.get('preferred_sources',[])[:20]);fid=old['id'] if old else secrets.token_hex(16)
    with s.connect() as d:d.execute('INSERT INTO reader_feeds VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,data=excluded.data,active=excluded.active,next_run=excluded.next_run,updated=excluded.updated',(fid,aid,str(data.get('name','My intelligence feed'))[:160],json.dumps(clean),int(data.get('active',True)),0,time.time()))
    return response({'id':fid})
   if path=='/api/service/briefing':return response(briefing(s,aid,data['feed_id'],state))
   if path=='/api/service/feedback':
    kind=data.get('kind');text=str(data.get('text',''))[:2000]
    if kind not in {'useful','not_useful','correction','coverage_request','irrelevant','profile_feedback'}:raise ServiceError('Unknown feedback kind')
    suggestion='Editorial review required; factual changes require supporting evidence.' if kind in {'correction','coverage_request'} else 'Preference suggestion: '+(text or 'Review the matching criteria for this article.')+' No profile changes have been applied.'
    fid=secrets.token_hex(16)
    with s.connect() as d:d.execute('INSERT INTO reader_feedback VALUES(?,?,?,?,?,?,?,?)',(fid,aid,str(data.get('article',''))[:100],kind,text,'editorial_review' if kind in {'correction','coverage_request'} else 'suggestion',suggestion,time.time()))
    return response({'id':fid,'suggestion':suggestion})
   if path=='/api/service/premium':
    m=member(s,aid)
    if not m['active']:raise ServiceError('An active membership is required',402)
    if os.getenv('NEWS_PREMIUM_ENABLED')!='1':raise ServiceError('Approved paid inference is not activated',503)
    if not profile(s,aid)['allow_paid_processing']:raise ServiceError('Explicit approved-provider consent is required',403)
    with s.connect() as d:
     f=d.execute('SELECT id FROM reader_feeds WHERE account=? AND id=?',(aid,data.get('feed_id'))).fetchone()
     if not f:raise ServiceError('Feed not found',404)
     job=d.execute("SELECT id FROM reader_tasks WHERE account=? AND feed=? AND status IN ('queued','running')",(aid,f['id'])).fetchone()
     jid=job['id'] if job else secrets.token_hex(16)
     if not job:d.execute('INSERT INTO reader_tasks VALUES(?,?,?,?,?,?,?)',(jid,aid,f['id'],'queued',None,time.time(),time.time()))
    return response({'job':jid,'status':'queued'},202)
   if path=='/api/service/checkout':
    if member(s,aid)['active']:raise ServiceError('A membership is already active; use the customer portal',409)
    ready,reason=stripe_ready()
    if not ready:raise ServiceError(reason,503)
    customer=None
    with s.connect() as d:r=d.execute('SELECT customer FROM reader_memberships WHERE account=?',(aid,)).fetchone()
    if r:customer=r['customer']
    if not customer:
     c=stripe('POST','customers',{'email':a['email'],'metadata[lacuna_account]':aid},'lacuna-customer-'+aid);customer=c['id']
     with s.connect() as d:d.execute('INSERT INTO reader_memberships VALUES(?,?,?,?,?,?,?,?)',(aid,customer,None,'free',0,0,time.time(),'live' if os.getenv('STRIPE_SECRET_KEY','').startswith('sk_live_') else 'test'))
    origin=os.environ.get('LACUNA_PUBLIC_ORIGIN','https://news-platform-beta.viniguicoelho.chatgpt.site').rstrip('/')
    configured=stripe('GET','prices/'+urllib.parse.quote(os.environ['STRIPE_PRICE_ID'],safe=''))
    if configured.get('unit_amount')!=price()['monthly_amount'] or configured.get('currency')!=price()['currency'] or configured.get('recurring',{}).get('interval')!='month':raise ServiceError('Configured Stripe price does not match the displayed monthly offer',503)
    session=stripe('POST','checkout/sessions',{'customer':customer,'mode':'subscription','line_items[0][price]':os.environ['STRIPE_PRICE_ID'],'line_items[0][quantity]':'1','client_reference_id':aid,'subscription_data[metadata][lacuna_account]':aid,'success_url':origin+'/?membership=return','cancel_url':origin+'/?membership=cancelled'},'lacuna-checkout-'+aid+'-'+str(int(time.time()//300)))
    return response({'url':session['url'],'mode':'live' if session.get('livemode') else 'test'})
   if path=='/api/service/portal':
    with s.connect() as d:r=d.execute('SELECT customer FROM reader_memberships WHERE account=?',(aid,)).fetchone()
    if not r:raise ServiceError('No customer portal is available yet')
    session=stripe('POST','billing_portal/sessions',{'customer':r['customer'],'return_url':os.getenv('LACUNA_PUBLIC_ORIGIN','https://news-platform-beta.viniguicoelho.chatgpt.site')});return response({'url':session['url']})
   raise ServiceError('Not found',404)
  if method!='GET':raise ServiceError('Method not supported')
  ready,reason=stripe_ready();base={'signed_in':bool(a),'checkout':{'available':ready,'reason':None if ready else reason,'mode':'live' if os.getenv('STRIPE_SECRET_KEY','').startswith('sk_live_') else 'test' if ready else 'unconfigured','price':price()},'premium_generation_available':os.getenv('NEWS_PREMIUM_ENABLED')=='1','sponsor':None if a and member(s,a['id'])['active'] else ({'label':'Sponsored placement','text':os.getenv('LACUNA_SPONSOR_TEXT',''),'url':os.getenv('LACUNA_SPONSOR_URL','')} if os.getenv('LACUNA_SPONSOR_TEXT') else None)}
  if not a:return response(base)
  aid=a['id']
  with s.connect() as d:
   feeds=[dict(x) for x in d.execute('SELECT * FROM reader_feeds WHERE account=? ORDER BY updated DESC',(aid,))];results=[dict(x) for x in d.execute('SELECT id,feed,kind,data,created FROM reader_results WHERE account=? ORDER BY created DESC LIMIT 20',(aid,))];feedback=[dict(x) for x in d.execute('SELECT * FROM reader_feedback WHERE account=? ORDER BY created DESC LIMIT 20',(aid,))];usage=[dict(x) for x in d.execute('SELECT period,count(*) jobs,sum(cost) cost_usd,sum(reserved) reserved_usd FROM premium_usage WHERE account=? GROUP BY period',(aid,))]
  with s.connect() as d:tasks=[dict(x) for x in d.execute('SELECT id,feed,status,error,updated FROM reader_tasks WHERE account=? ORDER BY created DESC LIMIT 20',(aid,))]
  for f in feeds:f['settings']=json.loads(f.pop('data'))
  for r in results:r['result']=json.loads(r.pop('data'))
  return response({**base,'account':{'id':aid,'email':a['email']},'csrf':a['csrf'],'membership':member(s,aid),'profile':profile(s,aid),'feeds':feeds,'results':results,'feedback':feedback,'usage':usage,'tasks':tasks})
 except ServiceError as e:return response({'error':str(e)},e.status)
 except (ValueError,KeyError,TypeError):return response({'error':'Invalid request or unavailable record'},400)

def schedule(state,stop):
 s=dbstore(state)
 with s.connect() as d:d.execute("UPDATE reader_tasks SET status='queued',error='Resumed after restart' WHERE status='running'")
 while not stop.is_set():
  try:
   s=dbstore(state)
   with s.connect() as d:due=d.execute('SELECT id,account FROM reader_feeds WHERE active=1 AND next_run<=? LIMIT 10',(time.time(),)).fetchall()
   for f in due:briefing(s,f['account'],f['id'],state)
   with s.connect() as d:
    job=d.execute("SELECT * FROM reader_tasks WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
    if job:d.execute("UPDATE reader_tasks SET status='running',updated=? WHERE id=?",(time.time(),job['id']))
   if job:
    with s.connect() as d:a=dict(d.execute('SELECT * FROM reader_accounts WHERE id=?',(job['account'],)).fetchone())
    try:
     from premium_reporting import premium_task
     premium_task(s,a,{'feed_id':job['feed']},state);status='completed';error=None
    except Exception as e:status='held';error=str(e)[:600]
    with s.connect() as d:d.execute('UPDATE reader_tasks SET status=?,error=?,updated=? WHERE id=?',(status,error,time.time(),job['id']))
  except Exception as exc:
   from editorial_engine import save
   save(Path(state).parent/'intelligence/reader-service-status.json',{'at':now(),'status':'deferred','error':type(exc).__name__+': '+str(exc)[:300]})
  stop.wait(60)
