#!/usr/bin/env python3
"""News Platform: source-bound arrival feed. No credentials or paid APIs required."""
import argparse, hashlib, html, json, os, re, threading, time, urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, urlunsplit, parse_qs, urlencode, parse_qsl
ROOT = Path(__file__).resolve().parent
SOURCES = json.loads((ROOT/'live-sources.json').read_text())
LIMITATIONS = ['Selected sources only; source statements are attributed, not independently verified reporting.',
 'Cross-source groups are candidate associations, never automatic corroboration.',
 'Writing is deterministic and source-bound; no model or named writer authorship is claimed.',
 'Critical detection currently uses structured USGS/NWS hazards and exact-version editorial assessments. Other crises may be missed.',
 'No push, email, OS or sound notifications are sent. Browser preferences stay on this device.']

def now(): return datetime.now(timezone.utc).isoformat()
def plain(s): return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))).strip()
def stamp(s):
 if not s: return None
 try: return datetime.fromisoformat(s.replace('Z','+00:00')).astimezone(timezone.utc).isoformat()
 except ValueError:
  try: return parsedate_to_datetime(s).astimezone(timezone.utc).isoformat()
  except (ValueError, TypeError): return None

def timestamp(s):
 if not s: return 0
 try: return datetime.fromisoformat(s.replace('Z','+00:00')).timestamp()
 except (ValueError, TypeError): return 0

def canonical(url):
 u=urlsplit(url.strip())
 if u.scheme not in {'https','http'} or not u.hostname or u.username: return ''
 return urlunsplit((u.scheme,u.netloc.lower(),u.path,urlencode([(k,v) for k,v in parse_qsl(u.query) if not k.lower().startswith('utm_')]),''))

def normalize(source,raw):
 rows=[]; typ=source['type']
 if typ in {'rss','atom'}:
  root=ET.fromstring(raw); ns={'a':'http://www.w3.org/2005/Atom'}
  if typ=='rss':
   if root.tag not in {'rss','{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF'}: raise ValueError('Not an RSS document')
   items=root.findall('.//item')
  else:
   if root.tag!='{http://www.w3.org/2005/Atom}feed': raise ValueError('Not an Atom document')
   items=root.findall('a:entry',ns)
  for item in items[:40]:
   if typ=='rss':
    title=plain(item.findtext('title'));url=item.findtext('link') or '';date=stamp(item.findtext('pubDate'));updated=date
    excerpt=plain(item.findtext('description')); author=plain(item.findtext('author') or item.findtext('{http://purl.org/dc/elements/1.1/}creator'))
   else:
    title=plain(item.findtext('a:title',namespaces=ns)); links=item.findall('a:link',ns)
    url=next((x.get('href','') for x in links if x.get('rel','alternate')=='alternate'),'')
    date=stamp(item.findtext('a:published',namespaces=ns));updated=stamp(item.findtext('a:updated',namespaces=ns))
    excerpt=plain(item.findtext('a:summary',namespaces=ns) or item.findtext('a:content',namespaces=ns));author=', '.join(plain(x.text) for x in item.findall('a:author/a:name',ns))
   rows.append(dict(title=title,url=url,published=date,source_updated=updated,event_time=None,event_time_basis='Not specified in feed metadata; publication time is not event time.',excerpt=excerpt if source.get('excerpt_allowed',True) else '',author=author,severity='ordinary',urgent=False,adverse=False))
 else:
  data=json.loads(raw)
  if data.get('type')!='FeatureCollection' or not isinstance(data.get('features'),list): raise ValueError('Not a GeoJSON FeatureCollection')
  for item in data['features'][:100]:
   p=item['properties']
   if typ=='earthquake':
    mag=p.get('mag') or 0;critical=mag>=7.5 and (p.get('tsunami')==1 or p.get('alert') in ['red','orange'])
    event_time=datetime.fromtimestamp(p['time']/1000,timezone.utc).isoformat(); updated=datetime.fromtimestamp((p.get('updated') or p['time'])/1000,timezone.utc).isoformat()
    # Feed supplies occurrence and update, not an independent publication timestamp.
    rows.append(dict(title=p.get('title','Earthquake report'),url=p.get('url',''),published=None,source_updated=updated,event_time=event_time,event_time_basis='USGS earthquake origin time',excerpt=f"USGS reports magnitude {mag}; location: {p.get('place','unspecified')}. Casualties and damage are not established by this record.",geography=['unspecified'],severity='critical' if critical else 'ordinary',urgent=critical,adverse=critical,scope='regional' if critical else 'local',magnitude=mag,critical_basis='Magnitude ≥7.5 with USGS orange/red impact alert or tsunami indicator' if critical else None))
   else:
    severe=p.get('severity') in ['Extreme','Severe'] and p.get('urgency')=='Immediate' and p.get('certainty') in ['Observed','Likely']
    rows.append(dict(title=plain(p.get('headline') or p.get('event')),url=item.get('id') or p.get('@id',''),published=stamp(p.get('sent')),source_updated=stamp(p.get('sent')),event_time=stamp(p.get('onset')),event_time_basis='NWS alert onset; may be a forecast',excerpt=plain(p.get('description')),severity='critical' if severe else 'ordinary',urgent=severe,adverse=severe,scope='regional',geography=source['geography'],expires=stamp(p.get('expires')),official_severity=p.get('severity'),certainty=p.get('certainty'),critical_basis='NWS severe/extreme, immediate, observed/likely alert' if severe else None))
 for x in rows:
  x['url']=canonical(x['url'])
  x['subjects']=[source['category']]
  if source['id']=='plos' and re.search(r'\b(HIV|health|disease|clinical|therapy|cancer|vaccine|medical|infection)\b',x['title'],re.I):x['subjects'].append('health')
  x.update(source=source['id'],source_name=source.get('name',source['id']),category=source['category'],geography=x.get('geography',source['geography']),official=source.get('official',False),evidence_status='Attributed source record; independent confirmation not established',id=hashlib.sha256((source['id']+'|'+x['url']).encode()).hexdigest()[:20])
 return [x for x in rows if x['url'] and x['title']]

def _collect(path):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 state=json.loads(path.read_text()) if path.exists() else {'events':{},'sources':{},'runs':[]}
 run={'started':now(),'sources':[],'new':0,'updated':0,'unchanged':0}
 captures=path.parent/'captures';captures.mkdir(exist_ok=True)
 archive=path.parent/'versions';archive.mkdir(exist_ok=True)
 for source in json.loads((ROOT/'live-sources.json').read_text()):
  previous=state['sources'].get(source['id'],{});headers={'User-Agent':'NewsPlatform/0.2 (attributed RSS reader)','Accept':'application/geo+json,application/json,application/atom+xml,application/rss+xml,text/xml'}
  if previous.get('etag'): headers['If-None-Match']=previous['etag']
  if previous.get('last_modified'): headers['If-Modified-Since']=previous['last_modified']
  try:
   with urllib.request.urlopen(urllib.request.Request(source['url'],headers=headers),timeout=18) as response:
    raw=response.read(1500001)
    if len(raw)>1500000: raise ValueError('Response exceeds 1.5 MB bound')
    rows=normalize(source,raw);etag=response.headers.get('ETag');modified=response.headers.get('Last-Modified')
   digest=hashlib.sha256(raw).hexdigest();capture=captures/(source['id']+'-'+digest)
   if not capture.exists(): capture.write_bytes(raw)
   seen=set()
   for x in rows:
    if x['id'] in seen: continue
    seen.add(x['id']);prior=state['events'].get(x['id']);fingerprint=hashlib.sha256(json.dumps(x,sort_keys=True).encode()).hexdigest()
    changed=prior is not None and prior.get('fingerprint')!=fingerprint
    run['new' if prior is None else 'updated' if changed else 'unchanged']+=1
    x.update(first_seen=prior['first_seen'] if prior else now(),last_seen=now(),fingerprint=fingerprint,capture_sha256=digest)
    history=list(prior.get('version_history',[])) if prior else []
    if prior and prior.get('previous_version') and not history: history.append(prior['previous_version'])
    if changed:
     # Retain the entire prior normalized record plus immutable raw captures.
     version_file=archive/(x['id']+'-'+prior['fingerprint']+'.json')
     if not version_file.exists(): version_file.write_text(json.dumps(prior,indent=2,ensure_ascii=False))
     entry={k:prior.get(k) for k in ['title','excerpt','fingerprint','capture_sha256','published','event_time','source_updated']}
     if not any(v.get('fingerprint')==entry['fingerprint'] for v in history):history.append(entry)
     x['previous_version']=entry;x['changed_at']=now();x['change_kind']='Source capture changed' if prior.get('capture_sha256')!=digest else 'Normalization changed; same raw capture'
    elif prior:
     for key in ['previous_version','changed_at','change_kind']:
      if key in prior:x[key]=prior[key]
    x['version_history']=history;state['events'][x['id']]=x
   health={'latest_release':max((x.get('source_updated') or x.get('published') or x.get('event_time') or '' for x in rows),default=None),'status':'ok','checked':now(),'last_success':now(),'records':len(seen),'etag':etag,'last_modified':modified,'capture_sha256':digest}
  except Exception as exc:
   if getattr(exc,'code',None)==304 and previous.get('capture_sha256'):health={**previous,'status':'unchanged','checked':now(),'last_success':now()}
   else:health={**previous,'status':'unavailable','checked':now(),'error':type(exc).__name__+': '+str(exc)[:180]}
  state['sources'][source['id']]=health;run['sources'].append({'id':source['id'],**health})
 run['finished']=now();state['runs']=(state['runs']+[run])[-60:];state['updated']=now()
 # Retain all runs and source versions; never prune historical evidence on collection.
 (archive/('run-'+run['started'].replace(':','-')+'.json')).write_text(json.dumps(run,indent=2))
 temp=path.with_suffix('.tmp')
 with temp.open('w') as out:json.dump(state,out,indent=2,ensure_ascii=False);out.flush();os.fsync(out.fileno())
 os.replace(temp,path)
 with path.with_suffix('.last-good.json').open('w') as out:json.dump(state,out,ensure_ascii=False);out.flush();os.fsync(out.fileno())
 return run

def collect(path):
 import fcntl
 lock=Path(path).with_suffix('.lock');lock.parent.mkdir(parents=True,exist_ok=True)
 with lock.open('a') as stream:
  fcntl.flock(stream,fcntl.LOCK_EX)
  return _collect(path)

def critical_assessment(event,health,assessments):
 fresh=health.get('status') in {'ok','unchanged'} and timestamp(health.get('last_success',health.get('checked')))>time.time()-1800
 structured=event.get('official') and event.get('critical_basis') and event.get('adverse') and event.get('urgent') and event.get('severity')=='critical'
 assessment=assessments.get(event['id'],{})
 editorial=all(assessment.get(k) for k in ['adverse','urgent','credible','serious_harm']) and assessment.get('fingerprint')==event.get('fingerprint') and timestamp(assessment.get('expires'))>time.time() and bool(assessment.get('reason')) and assessment.get('scope') in {'global','national','regional'}
 return {'eligible':bool(fresh and (structured or editorial)),'reason':assessment.get('reason') if editorial else event.get('critical_basis'), 'scope':assessment.get('scope') if editorial else event.get('scope'), 'fresh_source':fresh,'notification':'Disabled; feed display only'}

def presentation(event,prefs):
 # All formats retain the exact source excerpt, attribution, and uncertainty. No invented context.
 text=event.get('excerpt') or 'This source is presented as a headline and link. Open the original for the report.'
 source=event.get('source_name',event['source']);fmt=prefs.get('format','brief')
 if fmt=='brief': body=f"{source}: {text}"
 elif fmt=='question':body=f"What is reported?\n{text}\n\nWho reports it? {source}\nWhat is established? {event['evidence_status']}"
 elif fmt=='narrative':body=f"Published: {event.get('published') or 'not supplied'}. Event: {event.get('event_time') or 'time not supplied'}.\n\n{source} reports: {text}\n\nThe record reached this feed at {event.get('first_seen','unknown')}. {event['evidence_status']}."
 elif fmt=='explanatory':body=f"The source account\n{source} reports: {text}\n\nHow to read this\nA source statement establishes what that source reports. It does not establish independent agreement. Publication dates describe the release; event dates describe an occurrence or forecast when the source provides one."
 else:body=f"Source statement\n{text}\n\nEvidence and limits\n{source}. {event['evidence_status']}. Related accounts below are candidates for comparison, not additional confirmations."
 if prefs.get('knowledge')=='new':body+='\n\nReading note: a source update may change an earlier account; inspect version history before relying on an older report.'
 if prefs.get('depth')=='technical':body+=f"\n\nProvenance: {event['source']}; capture {event.get('capture_sha256')}; version {event.get('fingerprint')}"
 return body

def select(state,prefs,assessments=None):
 selected=[];topics=prefs.get('topics',['science']);geo=prefs.get('geography','global');cutoff=time.time()-min(168,max(1,float(prefs.get('fresh_hours',72))))*3600
 events=list(state.get('events',{}).values());assessments=assessments or {}
 for event in events:
  date=timestamp(event.get('source_updated') or event.get('published') or event.get('event_time'))
  if date<cutoff or date>time.time()+300:continue
  if event.get('expires') and timestamp(event['expires'])<time.time():continue
  fits_geo=geo=='global' or geo in event['geography'] or event['geography']==['global']
  preferred=prefs.get('sources',[]);kind=prefs.get('kinds',[]);keywords=[x.strip().casefold() for x in prefs.get('keywords','').split(',') if x.strip()]
  keyword_match=not keywords or any(k in (event['title']+' '+event.get('excerpt','')).casefold() for k in keywords)
  normal=prefs.get('broad',False) or ((bool(set(event.get('subjects',[event['category']])) & set(topics)) or 'all' in topics) and fits_geo and keyword_match and (not preferred or event['source'] in preferred) and (not kind or next((s.get('kind') for s in SOURCES if s['id']==event['source']),None) in kind))
  assessment=critical_assessment(event,state.get('sources',{}).get(event['source'],{}),assessments)
  compatible=assessment['scope']=='global' or geo in event['geography'] or (geo=='global' and prefs.get('exception_scope')=='all')
  exception=prefs.get('exceptions',True) and assessment['eligible'] and compatible
  if normal or exception:
   row=dict(event);related=[]
   words=set(re.findall(r'\w{4,}',plain(event['title']).lower()))
   for other in events:
    if other['id']==event['id'] or abs(date-timestamp(other.get('source_updated') or other.get('published')))>86400:continue
    other_words=set(re.findall(r'\w{4,}',plain(other['title']).lower()))
    score=len(words & other_words)/max(1,len(words | other_words))
    if canonical(event['url'])==canonical(other['url']) or (len(words & other_words)>=4 and score>=.65):related.append({k:other.get(k) for k in ['id','source','title','url','excerpt','published','event_time','evidence_status']})
   row.update(related_accounts=related,related_sources=list({x['source'] for x in related if x['source']!=event['source']}),exception=bool(exception and not normal),exception_reason=assessment['reason'] if exception and not normal else None,critical_assessment=assessment,selection_reason='Broader feed: ordinary filters disabled' if prefs.get('broad') else 'Matches subject, location, source and category preferences' if normal else 'Critical adverse-event exception',interrupt=False)
   row['presentation']=presentation(row,prefs);row['source_health']=state.get('sources',{}).get(event['source'],{})
   row['freshness']='Source unavailable; retained record' if row['source_health'].get('status')=='unavailable' else 'Source checked within 30 minutes' if timestamp(row['source_health'].get('last_success',row['source_health'].get('checked')))>time.time()-1800 else 'Source check overdue'
   selected.append(row)
 # Combine exact URLs only. Similar headlines remain separate and visibly provisional.
 result=[];urls=set()
 for row in sorted(selected,key=lambda x:timestamp(x.get('source_updated') or x.get('published') or x.get('event_time')),reverse=True):
  if row['url'] in urls:continue
  urls.add(row['url']);result.append(row)
 return result[:min(100,max(1,int(prefs.get('limit',30))))]

def payload(state_path,query):
 q=parse_qs(query,keep_blank_values=True)
 def val(k,default):return q.get(k,[default])[0]
 prefs={k:val(k,v) for k,v in {'geography':'global','format':'brief','depth':'standard','knowledge':'familiar','exception_scope':'compatible','keywords':''}.items()}
 prefs.update(topics=val('topics','science').split(','),sources=[x for x in val('sources','').split(',') if x],kinds=[x for x in val('kinds','').split(',') if x],broad=val('broad','false')=='true',exceptions=val('exceptions','true')=='true',fresh_hours={'day':24,'recent':72,'week':168}.get(val('window','recent'),72),limit={'light':12,'standard':30,'dense':60}.get(val('density','standard'),30))
 try:state=json.loads(Path(state_path).read_text())
 except (OSError,ValueError):state={'events':{},'sources':{}}
 try:assessments=json.loads((ROOT/'critical-assessments.json').read_text())
 except (OSError,ValueError):assessments={}
 for source_id,health in state.get('sources',{}).items():
  health['latest_release']=max((e.get('source_updated') or e.get('published') or e.get('event_time') or '' for e in state.get('events',{}).values() if e['source']==source_id),default=None)
 return {'updated':state.get('updated'),'health':state.get('sources',{}),'sources':SOURCES,'preferences':prefs,'events':select(state,prefs,assessments),'limitations':LIMITATIONS,'counts':len(state.get('events',{}))}

class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_GET(self):
  try:
   u=urlsplit(self.path)
   if u.path=='/api/feed':body=json.dumps(payload(self.server.state,u.query)).encode();mime='application/json'
   elif u.path=='/healthz':body=b'{"status":"ok"}';mime='application/json'
   elif u.path in {'/','/live-news.html'}:body=(ROOT/'live-news.html').read_bytes();mime='text/html; charset=utf-8'
   else:self.send_error(404);return
   self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'");self.end_headers();self.wfile.write(body)
  except (ValueError,TypeError):self.send_error(400)

def scheduler(path,interval,stop):
 while not stop.is_set():
  try:collect(path)
  except Exception as exc:print('Collection failed: '+str(exc),flush=True)
  stop.wait(interval)

def main():
 p=argparse.ArgumentParser();p.add_argument('command',choices=['collect','serve']);p.add_argument('--state',type=Path,default=Path(os.environ.get('NEWS_STATE',str(ROOT/'state/live-news.json'))));p.add_argument('--port',type=int,default=int(os.environ.get('PORT','8878')));p.add_argument('--host',default='127.0.0.1');p.add_argument('--interval',type=int,default=300);p.add_argument('--no-collect',action='store_true');a=p.parse_args()
 if a.command=='collect':print(json.dumps(collect(a.state),indent=2));return
 s=ThreadingHTTPServer((a.host,a.port),Handler);s.state=a.state;stop=threading.Event()
 if not a.no_collect:threading.Thread(target=scheduler,args=(a.state,max(60,a.interval),stop),daemon=True).start()
 print('News Platform: http://'+a.host+':'+str(s.server_port),flush=True)
 try:s.serve_forever()
 except KeyboardInterrupt:pass
 finally:stop.set();s.server_close()
if __name__=='__main__':main()
