#!/usr/bin/env python3
"""One collector scheduler plus Gunicorn reader workers for hosted beta."""
import json, os, signal, subprocess, sys, threading
from urllib.parse import urlsplit
from news_live import ROOT, payload, scheduler
from editorial_engine import cycle, edition_payload
STATE=os.environ.get('NEWS_STATE',str(ROOT/'state/live-news.json'))

def application(environ,start_response):
 path=environ.get('PATH_INFO','/');status='200 OK'
 extra=[]
 if path.startswith(('/api/service','/api/stripe/')):
  from reader_service import handle
  status,result,extra=handle(environ,STATE);body=json.dumps(result).encode();mime='application/json'
 elif path.startswith('/api/personal'):
  try:
   from personal_api import handle
   status,result,extra=handle(environ,STATE);body=json.dumps(result).encode();mime='application/json'
  except (ValueError,KeyError,TypeError) as exc:status='400 Bad Request';body=json.dumps({'error':str(exc)}).encode();mime='application/json'
 elif path=='/api/measure':status='204 No Content';body=b'';mime='text/plain'
 elif environ.get('REQUEST_METHOD')!='GET':status='405 Method Not Allowed';body=b'Method not allowed';mime='text/plain'
 elif path=='/' or (path.startswith('/article/') and len(path.split('/'))==3):
  html=(ROOT/'editorial-news.html').read_text()
  if os.environ.get('NEWS_PUBLIC_BETA')=='1':html=html.replace('Local editorial evaluation · Unpublished','Public beta · limited coverage')
  body=html.encode();mime='text/html; charset=utf-8'
 elif path=='/live-news.html':body=(ROOT/'live-news.html').read_bytes();mime='text/html; charset=utf-8'
 elif path.startswith('/assets/') and path[8:] in {'editorial.css','editorial-ui.js','intelligence-ui.js','geography.js','editorial-modes.js','reader-tools.js','service-ui.js','climate-photo.jpg','ocean-sunset.jpg','temperature-map.png','storm-cyclones.jpg','artemis-kazakhstan.jpg'}:
  asset=ROOT/'assets'/path[8:]
  if not asset.is_file():status='404 Not Found';body=b'Asset unavailable';mime='text/plain'
  else:body=asset.read_bytes();mime={'.css':'text/css','.js':'text/javascript','.jpg':'image/jpeg','.png':'image/png'}[asset.suffix]
 elif path=='/api/edition':
  try:body=json.dumps(edition_payload(STATE,environ.get('QUERY_STRING',''))).encode();mime='application/json'
  except (ValueError,TypeError):status='400 Bad Request';body=b'Invalid preferences';mime='text/plain'
 elif path=='/api/feed':
  try:body=json.dumps(payload(STATE,environ.get('QUERY_STRING',''))).encode();mime='application/json'
  except (ValueError,TypeError):status='400 Bad Request';body=b'Invalid preferences';mime='text/plain'
 elif path=='/healthz':body=b'{"status":"ok"}';mime='application/json'
 else:status='404 Not Found';body=b'Not found';mime='text/plain'
 start_response(status,extra+[('Content-Type',mime),('Content-Length',str(len(body))),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),('Referrer-Policy','no-referrer'),('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")]);return [body]

def main():
 stop=threading.Event()
 threading.Thread(target=scheduler,args=(STATE,300,stop),daemon=True).start()
 if os.environ.get('NEWS_NO_EDITORIAL')!='1':threading.Thread(target=cycle,args=(STATE,stop),daemon=True).start()
 from reader_service import schedule as service_schedule
 threading.Thread(target=service_schedule,args=(STATE,stop),daemon=True).start()
 from intelligence_worker import loop
 threading.Thread(target=loop,args=(STATE,stop),daemon=True).start()
 if os.environ.get('NEWS_PRIMARY_DESK')=='1':
  from primary_reporting import primary_schedule
  threading.Thread(target=primary_schedule,args=(STATE,stop),daemon=True).start()
 process=subprocess.Popen([sys.executable,'-m','gunicorn','--bind',os.environ.get('BIND_HOST','127.0.0.1')+':'+os.environ.get('PORT','8080'),'--workers','2','--threads','4','--timeout','30','--access-logfile','/dev/null','beta_service:application'],cwd=ROOT)
 def shutdown(*args):stop.set();process.terminate()
 signal.signal(signal.SIGTERM,shutdown);signal.signal(signal.SIGINT,shutdown)
 try:return process.wait()
 finally:stop.set()
if __name__=='__main__':sys.exit(main())
