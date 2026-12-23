"""Useful structured municipal notice reporting, explicitly deterministic and source-bound."""
import re,hashlib,copy
from datetime import datetime,timezone,timedelta
from editorial_engine import now,units_for,digest
from general_reporting import validate,POLICY

def notice_chronology(text,at=None):
 """Hold inconsistent record dates; a recent capture does not make an old event new."""
 at=at or datetime.now(timezone.utc)
 pub=re.search(r'Data da Publicação:\s*(\d{2}/\d{2}/\d{4})',text)
 opening=re.search(r'Data da Abertura:\s*(\d{2}/\d{2}/\d{4})',text)
 if not pub or not opening:raise ValueError('Notice publication/opening dates missing; chronology unresolved')
 p=datetime.strptime(pub.group(1),'%d/%m/%Y').replace(tzinfo=timezone.utc)
 o=datetime.strptime(opening.group(1),'%d/%m/%Y').replace(tzinfo=timezone.utc)
 if p>at+timedelta(days=1):raise ValueError('Notice publication date is in the future; held for source clarification')
 if o<p:raise ValueError('Notice opening precedes its publication; held for source clarification')
 if p<at-timedelta(days=30):raise ValueError('Notice is archival, not a new procurement development')
 return {'notice_published':p.date().isoformat(),'scheduled_opening':o.date().isoformat(),'event_date':None,'note':'Scheduled opening is not proof of an opening, award, payment or delivery.'}

def report_notice(doc,prior=None):
 u=next(u for u in units_for(doc) if u['id'] in doc.get('focus_paragraphs',[]));text=u['text']
 chronology=notice_chronology(text)
 doc={**doc,'published':chronology['notice_published'],'chronology':{**doc.get('chronology',{}),**chronology}}
 def field(pattern):
  m=re.search(pattern,text,re.I)
  if not m:raise ValueError('Required notice field missing; no generated placeholder')
  return m.group(1).strip()
 notice=field(r'Número Processo Licitatório:\s*(.*?)\s*Data da Publicação');pub=field(r'Data da Publicação:\s*(\d{2}/\d{2}/\d{4})');opening=field(r'Data da Abertura:\s*(.*?)\s*Data de Contratação');obj=field(r'OBJETO:\s*(.*)');sei=field(r'Número do Processo SEI:\s*(.*?)\s*Número Processo');status=field(r'Status:\s*(.*?)\s*Data da Abertura')
 winner=re.search(r'Licitante Vencedor:\s*(.*?)\s*Modalidade',text,re.I);contract=re.search(r'Data de Contratação\s*:\s*(.*?)\s*Licitante',text,re.I)
 title='São Paulo municipal procurement '+notice+': opening scheduled for '+opening.split(' às ')[0]
 sections=[{'heading':'The dated procurement development','kind':'reported_claim','text':'PRODAM-SP lists procurement '+notice+' under process '+sei+'. The notice publication date is '+pub+'; the scheduled opening is '+opening+'. Its recorded status is '+status+'. These are the source’s notice and opening dates, not a date of payment or completed delivery.','citations':[u['id']]},{'heading':'What is being requested','kind':'reported_claim','text':'The original object description is retained in Portuguese to avoid changing technical scope: '+obj,'citations':[u['id']]},{'heading':'What the notice does not establish','kind':'uncertainty','text':('The winning-bidder and contracting-date fields are blank in this captured notice. ' if winner and contract and not winner.group(1).strip() and not contract.group(1).strip() else 'Consult the source for award and contracting status. ')+'An opening schedule or referenced agreement does not establish a paid amount, an awarded supplier or actual delivery. Related national and global reporting remains available.','citations':[u['id']]}]
 rid=prior['id'] if prior else hashlib.sha256(('primary|'+doc['event_key']).encode()).hexdigest()[:20];stamp=now();unit={**u,'metadata':{'title':doc['title'],'published':doc['published']}}
 r={'id':rid,'event_key':doc['event_key'],'topic_id':rid,'title':title,'standfirst':'A specific São Paulo municipal procurement notice sets out a dated opening and requested supply; award and payment remain separate questions.','sections':sections,'connections':[],'variants':{'concise':[sections[0],sections[-1]]},'units':{u['id']:unit},'documents':[{k:doc.get(k) for k in ['id','url','title','institution','kind','published','acquired','capture_sha256','chronology','media']}],'source_ids':[doc['id']],'category':'finance','locations':doc['locations'],'geography':doc['geography'],'version':prior['version']+1 if prior else 1,'created':prior['created'] if prior else stamp,'updated':stamp,'history':prior.get('history',[])+[{k:prior.get(k) for k in ['version','title','updated','evidence_key']}] if prior else [],'evidence_key':digest([doc['event_key'],text]),'policy':POLICY,'status':'Structured public-record reporting · deterministic preparation','method':'Deterministic notice-field extraction, dates and source wording; no model generation or autonomous investigation claimed. Source object wording is retained, not silently translated.','model':{'provider':'none','name':'deterministic municipal notice parser'},'selection_reason':'A dated municipal procurement development with attributable scope and explicit missing award/payment fields.','update_reason':'Source notice first reported' if not prior else 'Changed notice fields','review':{'approved':True,'issues':[],'method':'Required-field, numeric and citation checks; implementation source audit','limitations':'This is an attributed public record, not independent confirmation of delivery or payment and not human editorial approval.'},'critical_verified':False,'critical':{'adverse':False,'serious_harm':False,'severity':0,'urgency':0,'credibility':0,'scope':'regional','citations':[],'reason':'Ordinary procurement development; no adverse-event exception','expires':None}}
 validate(r,r['units'],r['source_ids']);return r
