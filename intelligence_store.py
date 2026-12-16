"""Small local tenant store, shared public capture cache, durable jobs and usage."""
import hashlib,json,secrets,sqlite3,time,uuid,fcntl,os
from pathlib import Path
from news_live import now
from safe_sources import public_url,request,allowed,parse
class Store:
 def __init__(self,root):
  self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True);self.db=self.root/'intelligence.sqlite3'
  os.chmod(self.root,0o700)
  with self.connect() as d:d.executescript('''
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,tenant TEXT,csrf TEXT);
CREATE TABLE IF NOT EXISTS objectives(id TEXT PRIMARY KEY,tenant TEXT,title TEXT,objective TEXT,depth TEXT,hosted INT,version INT,active INT,created TEXT);
CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY,tenant TEXT,objective_id TEXT,url TEXT,frequency INT,changes TEXT,subjects TEXT,relationships TEXT,active INT,last_check REAL,status TEXT,error TEXT);
CREATE TABLE IF NOT EXISTS captures(url TEXT PRIMARY KEY,source_id TEXT,sha TEXT,doc TEXT,checked REAL,etag TEXT,modified TEXT);
CREATE TABLE IF NOT EXISTS observations(id INTEGER PRIMARY KEY,tenant TEXT,source TEXT,at REAL,seconds REAL,bytes INT,method TEXT,changed INT,status TEXT,error TEXT,cache_hit INT);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,tenant TEXT,objective_id TEXT,kind TEXT,status TEXT,created REAL,updated REAL,error TEXT);
CREATE TABLE IF NOT EXISTS private_reports(id TEXT PRIMARY KEY,tenant TEXT,objective_id TEXT,report TEXT,created REAL);
''')
 def connect(self):
  d=sqlite3.connect(self.db,timeout=20);os.chmod(self.db,0o600);d.row_factory=sqlite3.Row;return d
 def session(self,token=None):
  if token and len(token)<=100:
   with self.connect() as d:r=d.execute('SELECT * FROM sessions WHERE token=?',(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
   if r:return dict(r),None
  raw=secrets.token_urlsafe(32);r={'token':hashlib.sha256(raw.encode()).hexdigest(),'tenant':uuid.uuid4().hex,'csrf':secrets.token_urlsafe(24)}
  with self.connect() as d:d.execute('INSERT INTO sessions VALUES(?,?,?)',tuple(r.values()))
  return r,raw
 def objective(self,tenant,id):
  with self.connect() as d:r=d.execute('SELECT * FROM objectives WHERE tenant=? AND id=?',(tenant,id)).fetchone()
  if not r:raise ValueError('Objective not found')
  return dict(r)
 def create_objective(self,tenant,data):
  objective=str(data.get('objective','')).strip();title=str(data.get('title','')).strip() or objective[:70]
  if not 10<=len(objective)<=3000 or len(title)>160:raise ValueError('Describe an objective in 10–3000 characters')
  oid=uuid.uuid4().hex
  with self.connect() as d:d.execute('INSERT INTO objectives VALUES(?,?,?,?,?,?,?,?,?)',(oid,tenant,title,objective,str(data.get('depth','standard'))[:50],int(data.get('allow_hosted') is True),1,1,now()))
  return oid
 def add_source(self,tenant,data):
  oid=data['objective_id'];self.objective(tenant,oid);url,_,_=public_url(data.get('url',''));freq=int(data.get('frequency',900))
  if not 300<=freq<=604800:raise ValueError('Choose a frequency from 5 minutes to 7 days')
  sid=uuid.uuid4().hex
  with self.connect() as d:
   existing=d.execute('SELECT id FROM sources WHERE tenant=? AND objective_id=? AND url=?',(tenant,oid,url)).fetchone()
   if existing:return existing['id']
   d.execute('UPDATE objectives SET version=version+1 WHERE tenant=? AND id=?',(tenant,oid))
   d.execute('INSERT INTO sources VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(sid,tenant,oid,url,freq,str(data.get('changes','Meaningful new findings, announcements or corrections'))[:1000],str(data.get('subjects',''))[:500],str(data.get('relationships',''))[:1000],1,0,'waiting',None))
  return sid
 def revoke(self,tenant,oid,active,hosted):
  self.objective(tenant,oid)
  with self.connect() as d:d.execute('UPDATE objectives SET active=?,hosted=?,version=version+1 WHERE tenant=? AND id=?',(int(active),int(hosted),tenant,oid))
 def enqueue(self,tenant,oid,kind='personal'):
  o=self.objective(tenant,oid)
  if not o['active']:raise ValueError('Objective paused')
  with self.connect() as d:
   r=d.execute("SELECT id FROM jobs WHERE tenant=? AND objective_id=? AND status IN ('queued','running','deferred')",(tenant,oid)).fetchone()
   if r:return r['id']
   jid=uuid.uuid4().hex;t=time.time();d.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?)',(jid,tenant,oid,kind,'queued',t,t,None));return jid
 def view(self,tenant):
  with self.connect() as d:
   objs=[dict(r) for r in d.execute('SELECT * FROM objectives WHERE tenant=?',(tenant,))]
   sources=[dict(r) for r in d.execute('SELECT * FROM sources WHERE tenant=?',(tenant,))]
   jobs=[dict(r) for r in d.execute('SELECT * FROM jobs WHERE tenant=? ORDER BY created DESC LIMIT 30',(tenant,))]
   reports=[json.loads(r['report']) for r in d.execute('SELECT report FROM private_reports WHERE tenant=? ORDER BY created DESC LIMIT 30',(tenant,))]
   observations=[dict(r) for r in d.execute('SELECT * FROM observations WHERE tenant=? ORDER BY at DESC LIMIT 100',(tenant,))]
   for source in sources:
    row=d.execute('SELECT doc,checked FROM captures WHERE url=?',(source['url'],)).fetchone()
    if row:
     doc=json.loads(row['doc']);source['observation']={'title':doc.get('title'),'published':doc.get('published'),'checked':row['checked'],'excerpt':' '.join(doc.get('paragraphs',[])[:1])[:500],'content_sha256':doc.get('content_sha256'),'method':'Automatic source extraction; not a generated intelligence report'}
  return {'objectives':objs,'sources':sources,'jobs':jobs,'reports':reports,'usage':{'custom_source_count':len({s['url'] for s in sources if s['active']}),'source_configurations':sum(s['active'] for s in sources),'acquisitions':observations,'bytes':sum(x['bytes'] for x in observations),'seconds':round(sum(x['seconds'] for x in observations),3),'cache_hits':sum(x['cache_hit'] for x in observations)}}
 def capture(self,url,frequency=900,tenant='shared',source='shared',force=False):
  lockdir=self.root/'capture-locks';lockdir.mkdir(exist_ok=True)
  key=hashlib.sha256(str(url).encode()).hexdigest()
  with (lockdir/key).open('a') as lock:
   fcntl.flock(lock,fcntl.LOCK_EX)
   return self._capture(url,frequency,tenant,source,force)
 def _capture(self,url,frequency=900,tenant='shared',source='shared',force=False):
  url,_,_=public_url(url);start=time.monotonic();size=0;method='unknown';changed=0;hit=0
  with self.connect() as d:prior=d.execute('SELECT * FROM captures WHERE url=?',(url,)).fetchone()
  try:
   if prior and not force and prior['checked']>time.time()-frequency:
    hit=1;doc=json.loads(prior['doc']);method=doc['method'];return doc
   ok,note=allowed(url,self.root/'policies')
   if not ok:raise ValueError('Acquisition held: '+note)
   headers={}
   if prior and prior['etag']:headers['If-None-Match']=prior['etag']
   if prior and prior['modified']:headers['If-Modified-Since']=prior['modified']
   raw,h,status,final=request(url,headers)
   if status==304 and prior:
    doc=json.loads(prior['doc']);method=doc['method']
    original=self.root/'captures'/prior['source_id']/(prior['sha']+'.raw')
    if doc.get('parser_version')!=2 and original.exists():raw=original.read_bytes()
    else:
     with self.connect() as d:d.execute('UPDATE captures SET checked=? WHERE url=?',(time.time(),url))
     return doc
   size=len(raw);doc=parse(raw,final,h.get('content-type',''))
   if doc['method']=='feed-discovery':
    target=doc['feeds'][0]
    if __import__('urllib.parse',fromlist=['urlsplit']).urlsplit(target).hostname!=__import__('urllib.parse',fromlist=['urlsplit']).urlsplit(url).hostname:raise ValueError('Discovered feed on another origin requires explicit introduction')
    ok,_=allowed(target,self.root/'policies')
    if not ok:raise ValueError('Discovered feed is restricted')
    raw,h,status,final=request(target);size+=len(raw);doc=parse(raw,final,h.get('content-type',''))
   doc['parser_version']=2
   method=doc['method'];sha=hashlib.sha256(raw).hexdigest();sid='public-'+hashlib.sha256(url.encode()).hexdigest()[:16]
   path=self.root/'captures'/sid;path.mkdir(parents=True,exist_ok=True);rawpath=path/(sha+'.raw')
   if not rawpath.exists():rawpath.write_bytes(raw)
   changed=int(not prior or json.loads(prior['doc'])['content_sha256']!=hashlib.sha256(json.dumps(doc['paragraphs'],ensure_ascii=False).encode()).hexdigest())
   doc.update(id=sid,url=final,configured_url=url,name=doc['title'],institution=__import__('urllib.parse',fromlist=['urlsplit']).urlsplit(final).hostname,kind='government announcements' if __import__('urllib.parse',fromlist=['urlsplit']).urlsplit(final).hostname.endswith(('.gov','.gov.br','.gov.uk')) else 'international organization' if __import__('urllib.parse',fromlist=['urlsplit']).urlsplit(final).hostname in {'www.who.int','who.int','wmo.int','public.wmo.int'} else 'user-introduced public source',geography=['global'],topics=[],acquired=now(),capture_sha256=sha,content_sha256=hashlib.sha256(json.dumps(doc['paragraphs'],ensure_ascii=False).encode()).hexdigest(),rights=note+'; factual synthesis only, no unrestricted republication',raw_path=str(rawpath))
   (path/(sha+'.json')).write_text(json.dumps(doc,ensure_ascii=False,indent=2))
   with self.connect() as d:d.execute('INSERT OR REPLACE INTO captures VALUES(?,?,?,?,?,?,?)',(url,sid,sha,json.dumps(doc,ensure_ascii=False),time.time(),h.get('etag'),h.get('last-modified')))
   return doc
  except Exception as e:
   with self.connect() as d:d.execute('INSERT INTO observations(tenant,source,at,seconds,bytes,method,changed,status,error,cache_hit) VALUES(?,?,?,?,?,?,?,?,?,?)',(tenant,source,time.time(),time.monotonic()-start,size,method,changed,'unavailable',str(e)[:300],hit))
   raise
  finally:
   if 'doc' in locals() and doc.get('id'):
    with self.connect() as d:d.execute('INSERT INTO observations(tenant,source,at,seconds,bytes,method,changed,status,error,cache_hit) VALUES(?,?,?,?,?,?,?,?,?,?)',(tenant,source,time.time(),time.monotonic()-start,size,method,changed,'ok',None,hit))
