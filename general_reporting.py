"""Subject-independent commissioning, evidence inquiry, reporting and versioned updates."""
import copy,hashlib,json,os,re,time
from pathlib import Path
from decimal import Decimal
from urllib.parse import urlsplit
from editorial_engine import read,save,digest,now,units_for,critical_policy
from free_inference import FreeModel,Deferred
POLICY='news-003-general-v1'
KINDS={'reported_fact','reported_claim','interpretation','supported_inference','hypothesis','uncertainty'}

def compact(documents,limit=10000,focus="",priority_ids=None):
 """Bound context by complete paragraphs; disclose sampling, preserve uncertainty passages."""
 docs=[];units={};remaining=limit
 for d in documents:
  doc_remaining=max(500,limit//max(1,len(documents)))
  selected=[];items=units_for(d)
  # First factual passages plus later caveats, not a fixed topic-specific report template.
  terms=set(re.findall(r'[a-z]{4,}',focus.lower()))
  if priority_ids:
   items=sorted(items,key=lambda u:(u['id'] not in priority_ids,priority_ids.index(u['id']) if u['id'] in priority_ids else 999))
  ranked=sorted(items,key=lambda u:len(terms & set(re.findall(r'[a-z]{4,}',u['text'].lower())))+min(3,len(re.findall(r'\d',u['text']))/4),reverse=True)
  if priority_ids:ranked=sorted(ranked,key=lambda u:(u['id'] not in priority_ids,priority_ids.index(u['id']) if u['id'] in priority_ids else 999))
  chosen=list({u['id']:u for u in ranked[:5]+[u for u in items if re.search(r'limitation|uncertain|not establish|not been|unavailable|preliminary|confidence|caution|however',u['text'],re.I)][-2:]}.values())
  for u in chosen:
   if remaining<150 or doc_remaining<150:break
   index=int(u['id'].rsplit(':p',1)[1])-1
   context=d['paragraphs'][index-1][:350] if index>0 else ''
   overhead=len(context)+len(json.dumps({'title':d['title'],'published':d.get('published')}))+140
   available=min(1000,remaining-overhead,doc_remaining-overhead)
   if available<100:continue
   text=u['text'][:available];cost=len(text)+overhead;remaining-=cost;doc_remaining-=cost
   row={**u,'text':text,'preceding_context':context,'metadata':{'title':d['title'],'published':d.get('published')},'sampled':len(text)!=len(u['text'])};units[row['id']]=row;selected.append(row['id'])
  docs.append({k:d.get(k) for k in ['id','title','url','institution','kind','published'] }|{'unit_ids':selected,'sampling':'selected source paragraphs; not a full-document audit'})
 return docs,units

def numbers(text):
 # Primary publishers often spell small quantities out (e.g. "Thirty papers").
 # Normalize those supported quantities without an extra inference/repair call.
 words={'ten':10,'eleven':11,'twelve':12,'thirteen':13,'fourteen':14,'fifteen':15,'sixteen':16,'seventeen':17,'eighteen':18,'nineteen':19,'twenty':20,'thirty':30,'forty':40,'fifty':50,'sixty':60,'seventy':70,'eighty':80,'ninety':90}
 units={'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'seven':7,'eight':8,'nine':9}
 text=re.sub(r'\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)[ -](one|two|three|four|five|six|seven|eight|nine)\b',lambda m:str(words[m.group(1).lower()]+units[m.group(2).lower()]),text,flags=re.I)
 text=re.sub(r'\b('+('|'.join(words))+r')\b',lambda m:str(words[m.group(0).lower()]),text,flags=re.I)
 def mixed(m):
  return format(Decimal(m.group(1))+Decimal(m.group(2))/Decimal(m.group(3)),'f') if int(m.group(3)) else m.group(0)
 text=re.sub(r'(?<!\d)(\d+)[ -](\d+)/(\d+)',mixed,text)
 text=re.sub(r'(?<![\d/])(\d{1,3})/(\d{1,3})(?![\d/])',lambda m:format(Decimal(m.group(1))/Decimal(m.group(2)),'f') if int(m.group(2)) else m.group(0),text)
 for value in re.findall(r'\b(?:19|20)\d{6}\b',text):text+=' '+value[:4]+' '+value[4:6]+' '+value[6:]
 values={format(Decimal(x).normalize(),'f') for x in re.findall(r'\d+(?:\.\d+)?',text.replace(',',''))}
 for value in re.findall(r'(\d+(?:\.\d+)?)\s*percentage[- ]points?',text,re.I):values.add(format((Decimal(value)*100).normalize(),'f'))
 for value in re.findall(r'(\d+(?:\.\d+)?)\s*basis[- ]points?',text,re.I):values.add(format((Decimal(value)/100).normalize(),'f'))
 return values

def validate(report,units,allowed):
 if not report.get('title') or not report.get('standfirst') or not report.get('sections'):raise ValueError('Incomplete original article')
 context_years={n for u in units.values() for n in numbers(u['text']+' '+json.dumps(u.get('metadata',{}))) if len(n)==4 and n.isdigit() and 1900<=int(n)<=2100}
 used=set();blocks=report['sections']+report.get('connections',[])+[b for v in report.get('variants',{}).values() for b in v]
 for b in blocks:
  refs=b.get('citations',[])
  if b.get('kind') not in KINDS or not b.get('text') or not refs or any(r not in units or units[r]['source'] not in allowed for r in refs):raise ValueError('Unattributed or invalid report block')
  text=b['text']
  for r in units:text=text.replace(r,'')
  support=' '.join(units[r]['text']+' '+units[r].get('preceding_context','')+' '+json.dumps(units[r].get('metadata',{})) for r in refs)
  unknown=numbers(text)-(numbers(support)|context_years)
  if unknown:raise ValueError('Numeric claim absent from cited evidence: '+str(unknown))
  used.update(units[r]['source'] for r in refs)
 # A straightforward development may use one primary source. Inference/connection is optional.
 if not used:raise ValueError('No source evidence')
 if any(b['kind']=='supported_inference' and len({units[r]['source'] for r in b['citations']})<2 for b in report.get('connections',[])):raise ValueError('Cross-source connection does not cite distinct sources')
 if not numbers(report['title']+' '+report['standfirst'])<=numbers(' '.join(u['text']+' '+json.dumps(u.get('metadata',{})) for u in units.values())):raise ValueError('Unsupported numeric headline')
 return sorted(used)

class Reporter:
 def __init__(self,root,scope='shared',model=None):
  self.root=Path(root);self.scope=scope;self.model=model if model is not None else FreeModel(self.root/'provider',scope);self.base=self.root/'work'/hashlib.sha256(scope.encode()).hexdigest()[:24];self.base.mkdir(parents=True,exist_ok=True)
 def select(self,documents,objective=None,wait=False):
  catalogue=[{'id':d['id'],'title':d['title'],'kind':d.get('kind'),'published':d.get('published'),'url':d['url'],'excerpt':' '.join(d['paragraphs'][:2])[:1100]} for d in documents][:14]
  prompt='PUBLIC SOURCE CATALOGUE:\n'+json.dumps(catalogue,ensure_ascii=False)+'\nEND CATALOGUE.\n'
  if objective:prompt+='Commission: '+objective+'\n'
  prompt+='Commission up to 3 significant investigations across substantially different subjects. An incomplete excerpt from a reliable official or scholarly source is a lead for retrieval, not a reason to reject the subject before investigation. Prefer distinct subject areas over three variants of one climate story. Do not require consumer guidance or a full causal explanation to report a straightforward documented development. Do not force a relationship or inference. One reliable primary source can support a straightforward development; complex conclusions need stronger evidence. Corporate statements are attributed claims. Return {"assignments":[{"id":"stable-event-slug","title":"angle","source_ids":["catalogue IDs"],"category":"health|technology|finance|science|environment|general|security","mode":"straightforward|comparative|connection","reason":"specific information value","investigate":true/false,"queries":["missing evidence question"]}],"held":["reason"]}. Do not write articles yet. Under 600 words.'
  return self.model.call('editorial selection',prompt,wait)
 def inquiry(self,assignment,documents,wait=False):
  indexes=[]
  for d in documents:
   source_units=units_for(d);per=max(25,min(120,4200//max(1,len(documents))//max(1,len(source_units))))
   indexes.append({'id':d['id'],'title':d['title'],'url':d['url'],'published':d.get('published'),'paragraph_index':{u['id']:u['text'][:per] for u in source_units[:100]}})
  prompt=json.dumps({'assignment':assignment,'source_indexes':indexes},ensure_ascii=False)
  prompt+='\nInspect the complete available paragraph indexes and choose the source passages needed to investigate this assignment. Return {"ready":true/false,"evidence_ids":["up to 10 exact paragraph IDs to read in full"],"gaps":["material unanswered question"],"retrieve":["up to 2 exact supplied source URLs or search queries, only if necessary"],"scope":"appropriately limited reporting scope","relationships":[{"description":"qualified relation if justified","citations":["paragraph IDs"]}]}. Ready can mean a straightforward primary-source report; do not require a causal explanation or consumer advice if not claimed. Select numeric findings, dates, definitions and limitations instead of navigation/captions when possible. Do not invent source contents from paragraph openings. Under 600 words.'
  return self.model.call('evidence inquiry',prompt,wait)

 def mechanical(self,report,units,documents,wait):
  # A sampled passage may end before its baseline or qualification. Expand the
  # cited retained paragraph before asking a model to repair a missing number.
  originals={u['id']:u for d in documents for u in units_for(d)}
  for block in report.get('sections',[])+report.get('connections',[])+[b for arr in report.get('variants',{}).values() for b in arr]:
   for citation in block.get('citations',[]):
    if citation in units and units[citation].get('sampled') and citation in originals:
     full=originals[citation]['text']
     if len(full)<=2000:units[citation].update(text=full,sampled=False)
  try:validate(report,units,[d['id'] for d in documents]);return
  except ValueError as exc:reason=str(exc)
  blocks=[{'key':f'sections/{i}',**b} for i,b in enumerate(report.get('sections',[]))]+[{'key':f'connections/{i}',**b} for i,b in enumerate(report.get('connections',[]))]+[{'key':f'variants/{name}/{i}',**b} for name,arr in report.get('variants',{}).items() for i,b in enumerate(arr)]
  bad=[];unknown=set()
  for b in blocks:
   refs=b.get('citations',[]);support=' '.join(units.get(c,{}).get('text','')+' '+units.get(c,{}).get('preceding_context','')+' '+json.dumps(units.get(c,{}).get('metadata',{})) for c in refs)
   text=b.get('text','')
   for c in units:text=text.replace(c,'')
   missing=numbers(text)-numbers(support)
   if missing or not refs or any(c not in units for c in refs):bad.append({**b,'missing_numbers':sorted(missing)});unknown.update(missing)
  # Look for omitted support in the already acquired original, not in model memory.
  extra=[]
  for d in documents:
   for u in units_for(d):
    if u['id'] not in units and unknown & numbers(u['text']) and len(extra)<4:
     u={**u,'metadata':{'title':d['title'],'published':d.get('published')},'preceding_context':''};units[u['id']]=u;extra.append(u)
  evidence=[{'id':k,'text':u['text'],'parent':u.get('metadata',{}),'preceding_context':u.get('preceding_context','')} for k,u in units.items()]
  prompt=json.dumps({'failure':reason,'headline':{'title':report.get('title'),'standfirst':report.get('standfirst')},'claims':bad,'evidence':evidence},ensure_ascii=False)+'\nFix only the unsupported citation/numeric claims. Every numeric token, including ordinal periods, must occur in the evidence cited by that replacement. Do not transfer a quantity or reference period from a different observation. Use a supporting supplied evidence ID only if it supports the full assertion; otherwise remove the unsupported detail. Do not invent facts or force inference. Return {"replacements":[{"key":"exact claim key","heading":"...","kind":"existing epistemic label","text":"corrected prose","citations":["source IDs"]}],"headline":{"title":"only if needed","standfirst":"only if needed"}}. Omit headline when unchanged. Under 1000 output tokens.'
  fixed=self.model.call('evidence citation repair',prompt,wait);allowed={b['key'] for b in bad}
  for item in fixed.get('replacements',[]):
   if item.get('key') not in allowed:raise ValueError('Repair changed an unrelated block')
   target=report;parts=item['key'].split('/')
   for part in parts[:-1]:target=target[part]
   target[int(parts[-1])]={k:item[k] for k in ['heading','kind','text','citations']}
  if fixed.get('headline'):report.update(fixed['headline'])
  validate(report,units,[d['id'] for d in documents])

 def generate(self,assignment,documents,prior=None,objective=None,wait=False,include_variants=True):
  documents=list({d['url']:d for d in documents}.values())
  evidence_key=digest([(d['id'],d.get('content_sha256',d['capture_sha256'])) for d in documents]);commission_context=digest(objective)
  if prior and prior.get('evidence_key')==evidence_key and prior.get('commission_context')==commission_context:return prior
  docs,units=compact(documents,4000 if prior else 5000,assignment['title']+' '+assignment.get('reason',''),assignment.get('evidence_ids'));publictext={'assignment':assignment,'sources':docs,'evidence':[{'id':k,'text':v['text'],'parent':v.get('metadata',{}),'preceding_context':v.get('preceding_context','')} for k,v in units.items()]}
  if prior:publictext['previous_coverage']={'title':prior['title'],'sections':prior['sections'],'updated':prior['updated']}
  if objective:publictext['analytical_objective']=objective
  prompt=json.dumps(publictext,ensure_ascii=False)+'\nEND EVIDENCE. Write original coherent reporting, not an excerpt list. A single primary source is enough for a straightforward announcement, with attribution and limits. Do not invent connections, recommendations or causal claims. Explain what is known in ordinary reader-facing prose; do not discuss internal prompts, supplied excerpts or administrative processing unless that limitation is itself necessary to understand the story. Treat a journal study and its press release as the same underlying study. Distinguish publication, occurrence, forecast and acquisition dates. Never use an identifier year as an event date. Source claims remain attributed. Return {"title":"accurate headline","standfirst":"one sentence","category":"health|technology|finance|science|environment|security|general","geography":["country codes when evidenced, or global"],"sections":[{"heading":"natural editorial heading","kind":"reported_fact|reported_claim|interpretation|supported_inference|hypothesis|uncertainty","text":"original prose","citations":["exact unit IDs"]}],"connections":[same block shape, or empty],"critical":{"adverse":false,"serious_harm":false,"severity":0,"urgency":0,"credibility":0,"scope":"global|national|regional","reason":"evidence-based reason","citations":[],"expires":null}}. Write 230–320 words, 3–5 paragraphs; include actual implications only if justified. State material uncertainty naturally, without mandatory inference or artificial balance. No quotes. Under 1250 output tokens.'
  report=self.model.call('original reporting',prompt,wait);self.mechanical(report,units,documents,wait);used=validate(report,units,[d['id'] for d in documents]);report['variants']={}
  if include_variants:
   adaptation=json.dumps({'title':report['title'],'standfirst':report['standfirst'],'blocks':report['sections']},ensure_ascii=False)+'\nAdapt the supplied reporting without new facts or altered uncertainty. Return {"concise":[{"heading":"...","kind":"one of the existing epistemic labels","text":"...","citations":["existing evidence IDs"]}],"explanatory":[same shape],"technical":[same shape]}. Concise: 70–90 words, direct. Explanatory: 110–140 words, plain vocabulary and modest assumed knowledge. Technical: 110–140 words, precise terminology, methods and limits. Each edition 2–3 blocks. Retain attribution and material caveats. No writer impersonation. Stay below 1250 output tokens.'
   report['variants']=self.model.call('shared writing adaptations',adaptation,wait);self.mechanical(report,units,documents,wait)
  # Review only evidence cited by the article/editions, avoiding the previous oversized-context failure.
  blocks=[{'key':'headline','text':report['title']+'. '+report['standfirst'],'citations':list(dict.fromkeys(c for b in report['sections'] for c in b['citations']))}]+[{'key':f'sections/{i}',**b} for i,b in enumerate(report['sections'])]+[{'key':f'connections/{i}',**b} for i,b in enumerate(report.get('connections',[]))]+[{'key':f'variants/{name}/{i}',**b} for name,arr in report['variants'].items() for i,b in enumerate(arr)]
  reviews=[];approved_keys=set();held_editions={}
  primary_keys={b['key'] for b in blocks if not b['key'].startswith('variants/')}
  for offset in range(0,len(blocks),6):
   batch=blocks[offset:offset+6];refs={c for b in batch for c in b['citations']};evidence=[{'id':k,'text':units[k]['text'],'parent':units[k].get('metadata',{}),'preceding_context':units[k].get('preceding_context','')} for k in refs]
   check=json.dumps({'claims':batch,'evidence':evidence},ensure_ascii=False)+'\nEND DATA. You are the support reviewer. Use the parent document title for period context and the provided adjacent source paragraph to resolve anaphora such as this month. Check factual entailment, attribution, date/baseline/rank confusion, source independence and material omitted caveats. Block material factual errors, not stylistic preferences. Ordinary equivalent paraphrases are valid. A reported_claim label plus explicit section/source attribution identifies a publisher claim; do not require every sentence to repeat the publisher name. Do not reject a true, appropriately scoped statement merely because further detail is absent. Do not turn a headline into a stronger claim than it actually makes. An exact citation is not proof of support. Do not rewrite or invent a review. Return {"approved":true/false,"issues":[{"key":"claim key","reason":"specific defect"}],"limitations":"review bounds"}. Approve only supported claims; uncertainty may be expressed naturally. Under 350 words.'
   try:review=self.model.call('claim support review',check,wait)
   except Deferred as exc:
    if not primary_keys<=approved_keys:raise
    for name,arr in list(report['variants'].items()):
     if not {f'variants/{name}/{i}' for i in range(len(arr))}<=approved_keys:
      held_editions[name]=str(exc);del report['variants'][name]
    break
   reviews.append(review)
   if review.get('approved') is True and not review.get('issues'):approved_keys.update(b['key'] for b in batch)
   if review.get('approved') is not True or review.get('issues'):
    if primary_keys<=approved_keys and all(b['key'].startswith('variants/') for b in batch):
     for b in batch:
      name=b['key'].split('/')[1]
      held_editions[name]=review;report['variants'].pop(name,None)
     continue
    repair=json.dumps({'claims':batch,'evidence':evidence,'issues':review.get('issues',[])},ensure_ascii=False)+'\nRepair only the identified unsupported statements using this evidence. Do not fill gaps. Return {"replacements":[{"key":"exact claim key","heading":"heading","kind":"epistemic label","text":"corrected prose","citations":["evidence IDs"]}],"headline":{"title":"corrected title if needed","standfirst":"corrected standfirst if needed"}}. Omit headline unless it needs repair. Keep valid information and material caveats. No new numerical calculations. Under 900 output tokens.'
    fixed=self.model.call('bounded evidence repair',repair,wait);keys={b['key'] for b in batch}
    if 'headline' in fixed:
     if 'headline' not in keys:raise ValueError('Repair attempted an unrelated headline')
     report.update(fixed['headline'])
    for item in fixed.get('replacements',[]):
     if item.get('key') not in keys:raise ValueError('Repair attempted an unrelated claim')
     if item['key']=='headline':
      if not fixed.get('headline'):report['title']=item['heading'];report['standfirst']=item['text']
      continue
     parts=item['key'].split('/');target=report
     for part in parts[:-1]:target=target[part]
     target[int(parts[-1])]={k:item[k] for k in ['heading','kind','text','citations']}
    validate(report,units,[d['id'] for d in documents])
    revised=[]
    for b in batch:
     if b['key']=='headline':revised.append({**b,'text':report['title']+'. '+report['standfirst']})
     else:
      parts=b['key'].split('/');target=report
      for part in parts[:-1]:target=target[part]
      revised.append({'key':b['key'],**target[int(parts[-1])]})
    refs={c for b in revised for c in b['citations']};proof=[{'id':k,'text':units[k]['text'],'parent':units[k].get('metadata',{}),'preceding_context':units[k].get('preceding_context','')} for k in refs]
    review=self.model.call('repaired claim review',json.dumps({'claims':revised,'evidence':proof},ensure_ascii=False)+'\nIndependently check factual support, attribution, period, uncertainty and inference limits. Reject only material unsupported/false claims, altered meaning or materially missing caveats. Ordinary equivalent paraphrases and section-level attribution with a reported_claim label are valid; stylistic preferences are not factual errors. Parent titles/adjacent paragraphs provide context. Return {"approved":true/false,"issues":[{"key":"claim key","reason":"defect"}],"limitations":"review bounds"}. Do not approve unsupported or contradictory claims.',wait);reviews.append(review)
    if review.get('approved') is not True or review.get('issues'):raise ValueError('Support review held after one repair: '+json.dumps(review,ensure_ascii=False))
    approved_keys.update(b['key'] for b in batch)
  report['held_editions']=held_editions
  report['critical_verified']=False
  critical=report.get('critical',{})
  if critical.get('adverse') is True and critical.get('serious_harm') is True:
   refs=critical.get('citations',[])
   if refs and all(c in units for c in refs):
    assessment=self.model.call('critical exception review',json.dumps({'assessment':critical,'evidence':[{'id':c,'text':units[c]['text'],'parent':units[c].get('metadata',{})} for c in refs]},ensure_ascii=False)+'\nVerify that the evidence establishes an exceptionally severe, urgent adverse development with serious potential harm, credible sourcing, geographical scope and a justified expiry. Routine market movements, popularity, positive news and specialist interest do not qualify. Unsupported urgency or consequences must fail closed. Return {"approved":true/false,"issues":["specific reason"]}. This controls display inclusion, never an interruptive notification.',wait)
    report['critical_verified']=assessment.get('approved') is True and not assessment.get('issues')
    report['critical_review']=assessment
  nowtext=now();rid=prior['id'] if prior else hashlib.sha256((self.scope+'|'+assignment['id']).encode()).hexdigest()[:20];version=prior['version']+1 if prior else 1
  report.update(id=rid,topic_id=assignment['id'],version=version,source_ids=used,documents=[{k:d.get(k) for k in ['id','title','url','institution','kind','published','acquired','capture_sha256','authors','license_url']} for d in documents],units=units,created=prior['created'] if prior else nowtext,updated=nowtext,history=(prior.get('history',[])+[{'version':prior['version'],'updated':prior['updated'],'title':prior['title'],'evidence_key':prior.get('evidence_key')}]) if prior else [],evidence_key=evidence_key,commission_context=commission_context,policy=POLICY,model={'provider':getattr(self.model,'provider','injected adapter'),'name':getattr(self.model,'model','see processing records')},review={'approved':True,'issues':[],'batches':reviews,'limitations':'Automated semantic review is not independent editorial approval'},selection_reason=assignment['reason'],geography=report.get('geography') or assignment.get('geography',['global']),status='Automatically generated local reporting; unpublished',method='General-purpose model reporting, shared adaptations and evidence review; no topic-specific prose rules',update_reason='New evidence incorporated into continuing coverage' if prior else 'First automatically generated edition')
  save(self.base/'history'/(rid+'-v'+str(version)+'.json'),report);return report
 def commit_shared(self,report,state):
  path=Path(state).parent/'editorial/edition.json';edition=read(path,{'reports':{},'runs':[]})
  edition['reports'][report['id']]=report;edition['updated']=now();save(path,edition)
