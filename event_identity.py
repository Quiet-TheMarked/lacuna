"""Conservative event identity: exact duplicates skip; similarity proposes investigation."""
import re,unicodedata
from urllib.parse import urlsplit,urlunsplit,parse_qsl,urlencode

def canonical(url):
 u=urlsplit(url);return urlunsplit((u.scheme.lower(),u.netloc.lower(),u.path.rstrip('/'),urlencode([(k,v) for k,v in parse_qsl(u.query) if not k.lower().startswith(('utm_','fbclid'))]),''))

def identity(doc):
 return doc.get('event_key') or canonical(doc['url'])

def related(report,others):
 def tokens(s):return set(re.findall(r'[a-z]{4,}',unicodedata.normalize('NFKD',s).encode('ascii','ignore').decode().lower()))-{'says','reports','announces','study','finds','research','nasa'}
 a=tokens(report['title']);links=[]
 for r in others:
  if r['id']==report['id'] or not r.get('review',{}).get('approved') or r.get('private') or any('/aeronautics-stem/' in d.get('url','') for d in r.get('documents',[])):continue
  urls={canonical(d['url']) for d in r['documents']};sameurl=bool(urls & {canonical(d['url']) for d in report['documents']});b=tokens(r['title']);score=len(a&b)/max(1,len(a|b))
  sameevent=report.get('event_key') and report.get('event_key')==r.get('event_key')
  if sameevent or sameurl or score>=.6:links.append({'id':r['id'],'title':r['title'],'url':'/article/'+r['id'],'relationship':'same source document, distinct event identity' if sameurl and r.get('event_key')!=report.get('event_key') else 'possible event overlap; not independently established','title_similarity':round(score,3),'dates':sorted({str(d.get('published')) for d in r['documents']}),'independent_confirmation':False})
 return links[:5]
