#!/usr/bin/env python3
"""Local owner command: no credentials or private profile contents printed."""
import subprocess
code="""import json,sqlite3,os,time
from reader_service import dbstore,stripe_ready
s=dbstore('/data/live-news.json')
with s.connect() as d:
 counts={t:d.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ['reader_accounts','reader_profiles','reader_feeds','reader_results']}
 tasks=[dict(x) for x in d.execute('SELECT status,count(*) n FROM reader_tasks GROUP BY status')]
 feedback=[dict(x) for x in d.execute('SELECT kind,status,count(*) n FROM reader_feedback GROUP BY kind,status')]
print(json.dumps({'counts':counts,'tasks':tasks,'feedback':feedback,'checkout_configured':stripe_ready()[0],'premium_generation_enabled':os.getenv('NEWS_PREMIUM_ENABLED')=='1','private_provider_approved':bool(os.getenv('NEWS_PREMIUM_APPROVED_URL'))},indent=2))"""
subprocess.run(['docker','exec','news-platform-public-beta','python','-c',code],check=True)
