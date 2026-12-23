"""Local private intelligence API: server-owned tenant session and same-origin CSRF."""
import hashlib,json,os,secrets
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs
from intelligence_store import Store
from free_inference import FreeModel

def handle(environ,state):
 store=Store(Path(state).parent/'intelligence');cookies=SimpleCookie()
 try:cookies.load(environ.get('HTTP_COOKIE',''))
 except Exception:raise ValueError('Invalid session cookie')
 session,fresh=store.session(cookies['news_session'].value if 'news_session' in cookies else None);tenant=session['tenant'];path=environ['PATH_INFO'];method=environ.get('REQUEST_METHOD','GET');headers=[]
 if fresh:headers.append(('Set-Cookie','news_session='+fresh+'; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000'))
 public=os.environ.get('NEWS_PUBLIC_BETA')=='1'
 from reader_service import account
 signed_in=account(store,environ)
 if signed_in:tenant=signed_in['tenant']
 if public:headers=[(k,v+'; Secure') if k=='Set-Cookie' else (k,v) for k,v in headers]
 bundles=json.loads((Path(__file__).parent/'intelligence-bundles.json').read_text())
 with store.connect() as d:
  d.execute('CREATE TABLE IF NOT EXISTS private_bundles(id TEXT PRIMARY KEY,tenant TEXT,data TEXT)')
  bundles += [json.loads(r['data']) for r in d.execute('SELECT data FROM private_bundles WHERE tenant=?',(tenant,))]
 if method=='GET':
  if path=='/api/personal':
   result=store.view(tenant);result.update(csrf=session['csrf'],bundles=bundles,privacy='This browser session owns this intelligence space. Public captures may be reused; objectives and reports are private. Hosted analysis is opt-in per objective. This local session mechanism is not a deployed account/login system.')
   if public:result['privacy']='Your objectives and source settings are private to this browser session. Keep its cookies to retain access; this beta has no account recovery. Objectives stay on this instance: personalized hosted AI analysis is unavailable. Public source captures may be reused. Monitoring schedules are best effort.'
   result['capabilities']={'hosted_analysis':not public,'experimental':True,'message':'Public-source monitoring and objective configuration are available. Personalized AI reporting is experimental and unavailable in this public beta.' if public else 'Experimental personal intelligence; hosted analysis requires explicit consent.'}
   result['usage']['model']={o['id']:FreeModel(store.root/'provider','private:'+tenant+':'+o['id']).metrics('private:'+tenant+':'+o['id']) for o in result['objectives']}
  elif path=='/api/personal/preview':
   oid=parse_qs(environ.get('QUERY_STRING','')).get('objective_id',[''])[0];obj=store.objective(tenant,oid);view=store.view(tenant)
   result={'objective':obj['objective'],'sources':[{'url':s['url'],'changes':s['changes'],'frequency':s['frequency'],'subjects':s['subjects'],'relationships':s['relationships']} for s in view['sources'] if s['objective_id']==oid],'transmission':'If explicitly enabled: this objective, monitoring instructions and bounded excerpts from current/future public sources may go to the anonymous free provider. No images, session token, other objectives or other users are sent. You may revoke consent or pause the objective.'}
  else:return '404 Not Found',{'error':'Not found'},headers
 elif method=='POST':
  expected='http://'+environ.get('HTTP_HOST','');origin=environ.get('HTTP_ORIGIN','')
  if origin!=expected and origin!='https://'+environ.get('HTTP_HOST',''):return '403 Forbidden',{'error':'Same-origin request required'},headers
  if not secrets.compare_digest(environ.get('HTTP_X_CSRF_TOKEN',''),session['csrf']):return '403 Forbidden',{'error':'CSRF token required'},headers
  try:length=int(environ.get('CONTENT_LENGTH','0'))
  except ValueError:raise ValueError('Invalid request length')
  if length<=0 or length>20000:raise ValueError('Request must be 1–20000 bytes')
  data=json.loads(environ['wsgi.input'].read(length))
  if not isinstance(data,dict):raise ValueError('Expected an object')
  if public:
   if data.get('allow_hosted') is True:return '503 Service Unavailable',{'error':'Personalized AI reporting is unavailable in the public beta. Source monitoring remains available.'},headers
   # Small, explicit beta capacity bounds; no commercial allowance or payment.
   import time
   client=environ.get('HTTP_CF_CONNECTING_IP') or environ.get('REMOTE_ADDR','unknown');bucket=hashlib.sha256(client.encode()).hexdigest();window=int(time.time()//60)
   with store.connect() as db:
    db.execute('CREATE TABLE IF NOT EXISTS beta_limits(bucket TEXT,window INT,n INT,PRIMARY KEY(bucket,window))')
    db.execute('DELETE FROM beta_limits WHERE window<?',(window-2,));db.execute('INSERT INTO beta_limits VALUES(?,?,1) ON CONFLICT(bucket,window) DO UPDATE SET n=n+1',(bucket,window))
    if db.execute('SELECT n FROM beta_limits WHERE bucket=? AND window=?',(bucket,window)).fetchone()[0]>20:return '429 Too Many Requests',{'error':'Please wait a minute before more monitoring changes.'},headers
    own=db.execute('SELECT count(*) FROM objectives WHERE tenant=?',(tenant,)).fetchone()[0];sources=db.execute('SELECT count(*) FROM sources WHERE tenant=?',(tenant,)).fetchone()[0];total=db.execute('SELECT count(*) FROM sources WHERE active=1').fetchone()[0]
   if path.endswith('/objectives') and own>=4:return '429 Too Many Requests',{'error':'This beta supports four objectives per browser session.'},headers
   from reader_service import member,price
   source_limit=price()['sources'] if signed_in and member(store,signed_in['id'])['active'] else 8
   if path.endswith(('/sources','/bundle')) and (sources>=source_limit or total>=100):return '503 Service Unavailable',{'error':'Beta monitoring capacity reached. Existing monitoring continues.'},headers
  if path=='/api/personal/objectives':result={'id':store.create_objective(tenant,data)}
  elif path=='/api/personal/sources':result={'id':store.add_source(tenant,data)}
  elif path=='/api/personal/delete':
   obj=store.objective(tenant,data['objective_id'])
   with store.connect() as d:
    for table in ['sources','jobs','private_reports']:d.execute('DELETE FROM '+table+' WHERE tenant=? AND objective_id=?',(tenant,obj['id']))
    d.execute('DELETE FROM objectives WHERE tenant=? AND id=?',(tenant,obj['id']))
   result={'deleted':True}
  elif path=='/api/personal/run':result={'job':store.enqueue(tenant,data['objective_id'])}
  elif path=='/api/personal/consent':store.revoke(tenant,data['objective_id'],data.get('active',True),data.get('allow_hosted',False));result={'updated':True}
  elif path=='/api/personal/update':
   obj=store.objective(tenant,data['objective_id']);text=str(data.get('objective',obj['objective'])).strip()
   if not 10<=len(text)<=3000:raise ValueError('Objective must be 10–3000 characters')
   with store.connect() as d:d.execute('UPDATE objectives SET title=?,objective=?,depth=?,version=version+1 WHERE tenant=? AND id=?',(str(data.get('title',obj['title']))[:160],text,str(data.get('depth',obj['depth']))[:50],tenant,obj['id']))
   result={'updated':True}
  elif path=='/api/personal/source-update':
   freq=int(data.get('frequency',900))
   if not 300<=freq<=604800:raise ValueError('Invalid monitoring frequency')
   with store.connect() as d:
    row=d.execute('SELECT * FROM sources WHERE tenant=? AND id=?',(tenant,data['source_id'])).fetchone()
    if not row:raise ValueError('Source not found')
    d.execute('UPDATE sources SET frequency=?,active=?,changes=?,subjects=?,relationships=? WHERE tenant=? AND id=?',(freq,int(data.get('active',True)),str(data.get('changes',row['changes']))[:1000],str(data.get('subjects',row['subjects']))[:500],str(data.get('relationships',row['relationships']))[:1000],tenant,row['id']))
    d.execute('UPDATE objectives SET version=version+1 WHERE tenant=? AND id=?',(tenant,row['objective_id']))
   result={'updated':True}
  elif path=='/api/personal/bundle':
   bundle=next((b for b in bundles if b['id']==data['bundle_id']),None)
   if not bundle:raise ValueError('Bundle not found')
   oid=data.get('objective_id') or store.create_objective(tenant,{'title':bundle['title'],'objective':bundle['objective'],'depth':'standard','allow_hosted':False})
   store.objective(tenant,oid)
   for url in bundle['sources']:store.add_source(tenant,{'objective_id':oid,'url':url,'frequency':900,'subjects':', '.join(bundle.get('terminology',[])),'changes':'; '.join(bundle.get('priorities',[])),'relationships':bundle.get('evidence_standards','')})
   result={'objective_id':oid,'message':'Editable bundle applied. Hosted analysis remains unchanged; no consent inferred.'}
  elif path=='/api/personal/save-bundle':
   obj=store.objective(tenant,data['objective_id']);view=store.view(tenant);bid=secrets.token_hex(12)
   bundle={'id':bid,'title':str(data.get('title',obj['title']))[:160],'objective':obj['objective'],'sources':[s['url'] for s in view['sources'] if s['objective_id']==obj['id']],'priorities':[s['changes'] for s in view['sources'] if s['objective_id']==obj['id']],'terminology':[],'evidence_standards':'Private reusable configuration. Objective and source access conditions still apply.','private':True}
   with store.connect() as d:d.execute('INSERT INTO private_bundles VALUES(?,?,?)',(bid,tenant,json.dumps(bundle,ensure_ascii=False)))
   result={'id':bid}
  else:return '404 Not Found',{'error':'Not found'},headers
 else:return '405 Method Not Allowed',{'error':'Method not allowed'},headers
 return '200 OK',result,headers
