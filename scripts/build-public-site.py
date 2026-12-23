from pathlib import Path
import json,base64,urllib.request
ROOT=Path(__file__).resolve().parents[1];site=ROOT/'public-site'
with urllib.request.urlopen('http://127.0.0.1:8882/api/edition?broad=true&style=full',timeout=15) as r:edition=json.load(r)
with urllib.request.urlopen('http://127.0.0.1:8882/api/feed?broad=true&topics=all',timeout=15) as r:feed=json.load(r)
edition['reports']=[r for r in edition['reports'] if all('/aeronautics-stem/' not in d['url'] for d in r['documents'])]
edition['archive']=[];edition['discovery']={};edition['editorial_runs']=[];edition['worker']={};edition['processing']={'limitations':edition['processing']['limitations']}
edition['processing']['limitations']=[s.replace('No interruptive notifications or public publication.','Interruptive notifications are disabled. Publication coverage is limited.') for s in edition['processing']['limitations']]
assert len(edition['reports'])>=7 and all(not r.get('private') for r in edition['reports'])
assets={}
files={'/':('editorial-news.html','text/html; charset=utf-8'),'/assets/geography.js':('assets/geography.js','application/javascript'),'/assets/editorial-modes.js':('assets/editorial-modes.js','application/javascript'),'/assets/reader-tools.js':('assets/reader-tools.js','application/javascript'),'/assets/service-ui.js':('assets/service-ui.js','application/javascript'),'/assets/editorial.css':('assets/editorial.css','text/css'),'/assets/editorial-ui.js':('assets/editorial-ui.js','application/javascript'),'/assets/intelligence-ui.js':('assets/intelligence-ui.js','application/javascript'),'/assets/artemis-kazakhstan.jpg':('assets/artemis-kazakhstan.jpg','image/jpeg'),'/assets/ocean-sunset.jpg':('assets/ocean-sunset.jpg','image/jpeg'),'/assets/storm-cyclones.jpg':('assets/storm-cyclones.jpg','image/jpeg'),'/assets/temperature-map.png':('assets/temperature-map.png','image/png')}
for path,(name,mime) in files.items():
 data=(ROOT/name).read_bytes()
 if path=='/':data=data.replace('Local editorial evaluation · Unpublished'.encode(),'Public beta · limited coverage'.encode())
 assets[path]={'mime':mime,'data':base64.b64encode(data).decode()}
header='const ASSETS='+json.dumps(assets,separators=(',',':'))+';\nconst INITIAL_EDITION='+json.dumps(edition,separators=(',',':'),ensure_ascii=False)+';\nconst INITIAL_FEED='+json.dumps(feed,separators=(',',':'),ensure_ascii=False)+';\n'
worker=(ROOT/'assets/geography.js').read_text()+'\n'+(site/'worker/handler.js.txt').read_text();(site/'worker/index.js').write_text(header+worker)
manifest={'project_id':json.loads((site/'.openai/hosting.json').read_text())['project_id'],'d1':'DB'};(site/'.openai/hosting.json').write_text(json.dumps(manifest,indent=2))
print('Embedded',len(edition['reports']),'public articles and',len(assets),'existing UI/assets; no owner state or secrets')
