"""Bounded configured locality acquisition; no silent locality inference or directory-as-report."""
import json,time,re,hashlib
from pathlib import Path
from intelligence_store import Store
from editorial_engine import save,now,read

def collect_regional(state):
 root=Path(state).parent/'intelligence';status=read(root/'regional-status.json',{});store=Store(root)
 if status.get('checked_epoch',0)>time.time()-3600:return status
 status={'checked':now(),'checked_epoch':time.time(),'sources':[],'leads':[]}
 for source in json.loads((Path(__file__).parent/'regional-sources.json').read_text()):
  try:
   doc=store.capture(source['url'],frequency=source['frequency']);status['sources'].append({'id':source['id'],'status':'ok','capture':doc['capture_sha256'],'locations':source['locations']})
   if source['id']=='prodam-sp':
    for i,text in enumerate(doc['paragraphs']):
     date=re.search(r'Data da Publicação:\s*(\d{2})/(\d{2})/(\d{4})',text)
     if date and 'OBJETO:' in text:
      key=re.search(r'Número Processo Licitatório:\s*(.*?)\s*Data da Publicação',text);notice=key.group(1) if key else 'notice-'+str(i)
      status['leads'].append({'source':source['id'],'url':source['url'],'notice':notice,'document_id':doc['id'],'unit_id':doc['id']+':p'+str(i+1),'published':'-'.join(reversed(date.groups())),'locations':source['locations'],'text':text,'fingerprint':hashlib.sha256(text.encode()).hexdigest(),'status':'acquired notice; not yet editorial reporting'})
  except Exception as e:status['sources'].append({'id':source['id'],'status':'unavailable','reason':str(e)[:300],'locations':source['locations']})
 save(root/'regional-status.json',status);return status
