"""Explicitly configured editorial inference. No automatic paid fallback."""
import os,json,time,hashlib,urllib.request,urllib.error,sqlite3
from pathlib import Path
from free_inference import FreeModel,Deferred,SYSTEM
class ReportingModel:
 def __init__(self,base,scope='shared',provider=None,model=None):
  self.base=Path(base);self.scope=scope;self.operations=[];self.provider=provider or os.environ.get('NEWS_REPORT_PROVIDER','pollinations-classic');self.model=model or os.environ.get('NEWS_REPORT_MODEL','qwen3.5:4b' if self.provider=='ollama' else 'openai-fast');self.free=FreeModel(base,scope)
  if self.provider=='freeai':self.model=os.getenv('FREEAI_MODEL','cheaperinference/nemotron-3.5-lightning-free')
  if self.provider not in {'pollinations-classic','ollama','openai-compatible','freeai'}:raise ValueError('Unknown reporting provider')
  self.writing_tokens=int(os.environ.get('NEWS_REPORT_OUTPUT_TOKENS','1450' if self.provider=='pollinations-classic' else '6000'));self.evidence_budget=8500 if self.provider=='pollinations-classic' else 18000;self.review_budget=10500 if self.provider=='pollinations-classic' else 26000
  if self.provider=='freeai' and (scope!='shared' or os.getenv('FREEAI_TERMS_ACK')!='1' or os.getenv('FREEAI_PUBLIC_EVIDENCE_ONLY')!='1'):raise ValueError('FreeAI is restricted to public evidence after terms/data-handling acknowledgement')
  if self.provider=='openai-compatible' and os.environ.get('NEWS_ALLOW_PAID_REPORTING')!='1':raise ValueError('Paid reporting requires explicit cost authorization and NEWS_ALLOW_PAID_REPORTING=1')
 def call(self,task,prompt,wait=False):
  if self.provider=='pollinations-classic':
   try:
    result=self.free.call(task,prompt,wait);self.operations.append({'task':task,'provider':self.free.provider,'model':self.free.model});return result
   except Deferred:
    if os.environ.get('NEWS_LOCAL_FALLBACK')!='1':raise
    return self.local_or_hosted(task,prompt,'ollama')
  return self.local_or_hosted(task,prompt,self.provider)
 def local_or_hosted(self,task,prompt,provider):
  import fcntl
  with (self.base/(provider+'.lock')).open('a') as lock:
   fcntl.flock(lock,fcntl.LOCK_EX)
   return self._configured_call(task,prompt,provider)
 def _configured_call(self,task,prompt,provider):
  model=os.environ.get('NEWS_LOCAL_MODEL','qwen3.5:4b') if provider=='ollama' else self.model
  self.operations.append({'task':task,'provider':provider,'model':model})
  endpoint=os.environ.get('NEWS_LOCAL_URL','http://host.docker.internal:11434') if provider=='ollama' else 'https://www.freeai.com/api/v1' if provider=='freeai' else os.environ['NEWS_REPORT_API_URL']
  key=hashlib.sha256(json.dumps([SYSTEM,provider,endpoint,model,task,prompt,self.scope]).encode()).hexdigest();cache=self.base/'configured-cache';cache.mkdir(parents=True,exist_ok=True);path=cache/(key+'.json')
  if path.exists():return json.loads(path.read_text())['result']
  with self.free.connect() as db:
   db.execute('CREATE TABLE IF NOT EXISTS provider_controls(provider TEXT PRIMARY KEY,next_at REAL,failures INT,open_until REAL)');db.execute('INSERT OR IGNORE INTO provider_controls VALUES(?,0,0,0)',(provider,));control=db.execute('SELECT * FROM provider_controls WHERE provider=?',(provider,)).fetchone();used=db.execute('SELECT count(*) FROM calls WHERE at>=? AND reported_model LIKE ?',(int(time.time()//86400)*86400,provider+':%')).fetchone()[0]
  if used>=int(os.getenv('NEWS_PROVIDER_DAILY_CALLS','150')):raise Deferred('Configured provider operation ceiling reached')
  if max(control[1],control[3])>time.time():raise Deferred('Provider cooldown/circuit breaker active')
  # Budget reserves worst-case output before sending a paid request. Unknown prices fail closed.
  headers={'Content-Type':'application/json'};messages=[{'role':'system','content':SYSTEM},{'role':'user','content':prompt}]
  tokens=self.writing_tokens if 'writing' in task else 3000
  if provider=='ollama':
   body={'model':model,'messages':messages,'stream':False,'format':'json','think':False,'options':{'temperature':0.1,'num_predict':tokens,'num_ctx':16384,'num_thread':4}};url=endpoint.rstrip('/')+'/api/chat'
  elif provider=='freeai':
   headers['Authorization']='Bearer '+os.environ['FREEAI_API_KEY'];body={'model':model,'messages':messages,'max_tokens':tokens,'stream':os.getenv('NEWS_REPORT_STREAM')=='1'};url=endpoint+'/chat/completions'
  else:
   ratein=float(os.environ['NEWS_REPORT_INPUT_USD_M']);rateout=float(os.environ['NEWS_REPORT_OUTPUT_USD_M']);cap=float(os.environ.get('NEWS_REPORT_DAILY_USD','0'))
   with self.free.connect() as db:spent=db.execute('SELECT coalesce(sum(cost_usd),0) FROM calls WHERE at>=?',(int(time.time()//86400)*86400,)).fetchone()[0]
   reserve=(len(prompt)+len(SYSTEM))*ratein/1000000+tokens*rateout/1000000
   if spent+reserve>cap:raise Deferred('Configured inference expenditure limit reached')
   headers['Authorization']='Bearer '+os.environ['NEWS_REPORT_API_KEY'];body={'model':model,'messages':messages,'max_tokens':tokens,'response_format':{'type':'json_object'}};url=endpoint.rstrip('/')+'/chat/completions'
  start=time.time();error=None;raw={};result=None;cost=0;first_text=None;reported_model=model;deadline=int(os.getenv('NEWS_PROVIDER_DEADLINE','180'));usage={}
  try:
   with urllib.request.urlopen(urllib.request.Request(url,json.dumps(body).encode(),headers=headers),timeout=int(os.environ.get('NEWS_LOCAL_TIMEOUT','900')) if provider=='ollama' else deadline) as response:
    if 'text/event-stream' in response.headers.get('Content-Type',''):
     pieces=[];finish=None
     for line in response:
      if time.time()-start>deadline:raise TimeoutError('Inference deadline exceeded')
      if not line.startswith(b'data:'):continue
      value=line[5:].strip()
      if value==b'[DONE]':break
      part=json.loads(value)
      if part.get('error'):raise ValueError('Provider returned a stream error')
      if part.get('usage'):usage=part['usage']
      reported_model=part.get('model',reported_model)
      for choice in part.get('choices',[]):
       piece=choice.get('delta',{}).get('content') or ''
       if piece and first_text is None:first_text=time.time()-start
       pieces.append(piece);finish=choice.get('finish_reason') or finish
     raw={'model':reported_model,'usage':usage,'choices':[{'finish_reason':finish,'message':{'content':''.join(pieces)}}]}
    else:raw=json.load(response)
   reported_model=raw.get('model',model)
   if self.scope.startswith('private:') and provider!='ollama' and reported_model!=os.getenv('NEWS_PREMIUM_EXPECTED_MODEL',model):raise ValueError('Private generation model mismatch; no lower-quality fallback adopted')
   if provider=='ollama':
    if raw.get('done_reason')=='length':raise ValueError('Incomplete local output held')
    text=raw['message']['content'];usage={'prompt_tokens':raw.get('prompt_eval_count'),'completion_tokens':raw.get('eval_count')}
   else:
    if raw['choices'][0].get('finish_reason')=='length':raise ValueError('Incomplete hosted output held')
    text=raw['choices'][0]['message']['content'];usage=raw.get('usage',{});cost=0 if provider=='freeai' else (usage.get('prompt_tokens',len(prompt))*ratein+usage.get('completion_tokens',tokens)*rateout)/1000000
   result=json.loads(text.strip().removeprefix('```json').removesuffix('```').strip())
   if not isinstance(result,dict):raise ValueError('Expected JSON object')
  except Exception as exc:
   error=type(exc).__name__+': '+str(exc);usage={}
   if provider not in {'ollama','freeai'}:cost=reserve
  record={'provider':provider,'model':model,'task':task,'at':start,'seconds':time.time()-start,'usage':usage,'cost_usd':cost,'reported_model':reported_model,'first_text_seconds':first_text,'reasoning_tokens':usage.get('completion_tokens_details',{}).get('reasoning_tokens'),'visible_tokens':None if usage.get('completion_tokens') is None else usage.get('completion_tokens',0)-usage.get('completion_tokens_details',{}).get('reasoning_tokens',0),'electricity_cost':'not measured' if provider=='ollama' else None,'result':result,'error':error}
  (cache/(key+'.attempt-'+str(int(start))+'.json')).write_text(json.dumps(record,indent=2));
  with self.free.connect() as db:db.execute('INSERT OR REPLACE INTO calls VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(key+'@'+str(start),self.scope,task,start,record['seconds'],'error' if error else 'ok',len(prompt),usage.get('prompt_tokens'),usage.get('completion_tokens'),provider+':'+reported_model,cost,error))
  with self.free.connect() as db:
   if error:
    failures=control[2]+1;db.execute('UPDATE provider_controls SET next_at=?,failures=?,open_until=? WHERE provider=?',(time.time()+min(1800,30*2**min(failures,5)),failures,time.time()+1800 if failures>=3 else 0,provider))
   else:db.execute('UPDATE provider_controls SET next_at=?,failures=0,open_until=0 WHERE provider=?',(time.time()+float(os.getenv('NEWS_PROVIDER_MIN_INTERVAL','1')),provider))
  if error:raise RuntimeError(error)
  path.write_text(json.dumps(record,indent=2));return result
