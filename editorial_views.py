"""Reusable, inspectable editorial modes over retained evidence; no preference-driven fact changes."""
import re

def enrich(report):
 r=dict(report);r['editorial_modes']={'raw':True,'neutral':True,'counterpoint':bool(r.get('perspectives',{}).get('counterpoint')),'bias':True,'discovery':True,'resource_flow':bool(r.get('resource_flow'))}
 # This audit describes observable wording and explicit gaps; it does not invent an opponent.
 if not r.get('perspectives',{}).get('bias'):
  findings=[]
  for b in r.get('sections',[]):
   if b.get('kind')=='reported_claim':findings.append({'language':b['text'][:220],'reason':'An attributed institutional/research claim, rather than an independently reproduced finding.','alternative':'Retain attribution and consult the cited source’s methods and interests.','citations':b.get('citations',[]),'status':'Observable attribution / evidence scope'})
   if re.search(r'\b(will|could|may|expected|forecast)\b',b.get('text',''),re.I):findings.append({'language':b['text'][:220],'reason':'Forward-looking or conditional wording. The passage does not establish that the projected outcome has occurred.','alternative':'State the forecast/condition and its author; keep future outcomes uncertain.','citations':b.get('citations',[]),'status':'Observable temporal framing'})
  r['framing_audit']={'method':'Deterministic language/evidence inspection, not a completed cross-source investigation','findings':findings[:5],'limitations':'This wording audit cannot establish bias or undisclosed omissions. Cross-source findings are shown only when a retained comparison is available.'}
 return r

def adjacent(report,rows):
 seen={report['id']};out=[];terms=set(re.findall(r'[a-z]{5,}',report['title'].lower()))
 for other in sorted(rows,key=lambda r:r.get('updated',''),reverse=True):
  if other['id'] in seen or not other.get('review',{}).get('approved') or other.get('private') or other.get('policy')!=report.get('policy') or any('/aeronautics-stem/' in d.get('url','') for d in other.get('documents',[])):continue
  shared=terms & set(re.findall(r'[a-z]{5,}',other['title'].lower()));different=other.get('category')!=report.get('category')
  if not (shared or different):continue
  out.append({'id':other['id'],'title':other['title'],'reason':'Adjacent coverage shares the explicit topic term(s): '+', '.join(sorted(shared)) if shared else 'Independent discovery in '+other.get('category','another subject')+'; included to broaden this reading session, not as corroboration or a causal connection.','url':'/article/'+other['id'],'sources':[{'url':d['url'],'title':d['title']} for d in other['documents']]});seen.add(other['id'])
  if len(out)>=5:break
 return out
