#!/usr/bin/env python3
"""Publish only the public HTTP projection; refresh relay after tunnel address changes."""
import json,re,subprocess,time,urllib.request,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def get(url):
 with urllib.request.urlopen(url,timeout=20) as r:return json.load(r)
def publish():
 config=json.loads((ROOT/'.runtime/publication.json').read_text())
 started=subprocess.run(['docker','inspect','--format','{{.State.StartedAt}}','news-platform-public-tunnel'],capture_output=True,text=True,check=True).stdout.strip()
 relayfile=ROOT/'.runtime/relay.json'
 relay=json.loads(relayfile.read_text()) if relayfile.exists() else {}
 if relay.get('started')==started:urls=[relay['url']]
 else:
  # Retain the address per container start. Log timestamps can use a different
  # clock from inspect timestamps, so do not filter startup records by date.
  logs=subprocess.run(['docker','logs','--tail','1000','news-platform-public-tunnel'],capture_output=True,text=True,check=True)
  urls=re.findall(r'https://[a-z0-9-]+\.trycloudflare\.com',logs.stdout+logs.stderr)
  if not urls:
   # One-time streaming fallback when startup has aged out of recent logs.
   proc=subprocess.Popen(['docker','logs','news-platform-public-tunnel'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
   for line in proc.stdout:
    found=re.findall(r'https://[a-z0-9-]+\.trycloudflare\.com',line)
    if found:urls=found[-1:]
   if proc.wait(timeout=30):raise ValueError('Unable to read relay startup records')
  if urls:relay={'started':started,'url':urls[-1],'failures':0}
 if not urls:raise ValueError('No active public relay recorded')
 try:
  health=get(urls[-1]+'/healthz')
  if health.get('status')!='ok':raise ValueError('Relay health response invalid')
 except Exception:
  # Only recover this dedicated relay when the local application is healthy;
  # transient backend restarts must not rotate a working public tunnel.
  if get('http://127.0.0.1:8882/healthz').get('status')=='ok':
   relay['failures']=relay.get('failures',0)+1
   relayfile.write_text(json.dumps(relay));relayfile.chmod(0o600)
   if relay['failures']>=3:subprocess.run(['docker','restart','news-platform-public-tunnel'],capture_output=True,check=True)
  raise ValueError('Public relay unavailable; saved public articles remain available; bounded recovery scheduled')
 relay.update(failures=0,healthy_at=time.time());relayfile.write_text(json.dumps(relay));relayfile.chmod(0o600)
 edition=get('http://127.0.0.1:8882/api/edition?broad=true&style=full');feed=get('http://127.0.0.1:8882/api/feed?broad=true&topics=all')
 edition['reports']=[r for r in edition['reports'] if not r.get('private') and not r.get('objective_id') and r.get('review',{}).get('approved') and all('/aeronautics-stem/' not in d['url'] for d in r['documents'])]
 edition['archive']=[];edition['discovery']={};edition['editorial_runs']=[];edition['worker']={};edition['processing']={'limitations':edition['processing']['limitations']}
 edition['processing']['limitations']=[s.replace('No interruptive notifications or public publication.','Interruptive notifications are disabled. Publication coverage is limited.') for s in edition['processing']['limitations']]
 assert len(edition['reports'])>=7,'Do not replace the publication with an empty/partial feed'
 body=json.dumps({'backend':urls[-1],'edition':edition,'feed':feed}).encode();request=urllib.request.Request(config['site_url']+'/api/publish',body,headers={'Authorization':'Bearer '+config['publish_token'],'Content-Type':'application/json','User-Agent':'NewsPlatformPublisher/0.1'})
 with urllib.request.urlopen(request,timeout=25) as r:result=json.load(r)
 receipt={'site_url':config['site_url'],'backend':urls[-1],**result};(ROOT/'qa/news-003.1/latest-publication.json').write_text(json.dumps(receipt,indent=2));print(json.dumps(receipt),flush=True)
if __name__=='__main__':
 if '--loop' not in sys.argv:publish()
 else:
  while True:
   try:publish()
   except Exception as e:print('Publication update deferred: '+type(e).__name__+': '+str(e),flush=True)
   time.sleep(300)
