#!/usr/bin/env python3
"""Owner-only aggregate measurement; publication credential stays local."""
import json,urllib.request
from pathlib import Path
root=Path(__file__).resolve().parents[1];config=json.loads((root/'.runtime/publication.json').read_text());req=urllib.request.Request(config['site_url']+'/api/metrics',headers={'Authorization':'Bearer '+config['publish_token'],'User-Agent':'LacunaPublicationMetrics/1.0'})
with urllib.request.urlopen(req,timeout=20) as r:print(json.dumps(json.load(r),indent=2))
