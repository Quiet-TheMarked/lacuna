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
  # Startup announcements age out of --tail after sustained traffic. Read only
  # the first five minutes of this container, then retain its restart-bound URL.
  from datetime import datetime
  cutoff=int(datetime.fromisoformat(started.replace('Z','+00:00')).timestamp())+300
  logs=subprocess.run(['docker','logs','--until',str(cutoff),'news-platform-public-tunnel'],capture_output=True,text=True,check=True)
  urls=re.findall(r'https://[a-z0-9-]+\.trycloudflare\.com',logs.stdout+logs.stderr)
  if urls:
   relayfile.write_text(json.dumps({'started':started,'url':urls[-1]}));relayfile.chmod(0o600)
 if not urls:raise ValueError('No active public relay recorded')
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
