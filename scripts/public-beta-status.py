#!/usr/bin/env python3
import json,urllib.request
from pathlib import Path
root=Path(__file__).resolve().parents[1]
url=json.loads((root/'.runtime/publication.json').read_text())['site_url']
print(url)
for path in ['/healthz','/api/publication-status']:
 try:
  req=urllib.request.Request(url+path,headers={'User-Agent':'NewsPlatformReleaseCheck/0.1'})
  with urllib.request.urlopen(req,timeout=15) as r:print(path,r.status,json.load(r))
 except Exception as e:print('Status check unavailable:',e)
