"""Explicitly configured editorial inference. No automatic paid fallback."""
import os,json,time,hashlib,urllib.request,sqlite3
from pathlib import Path
from free_inference import FreeModel,Deferred,SYSTEM
class ReportingModel:
 def __init__(self,base,scope='shared'):
  self.base=Path(base);self.scope=scope;self.operations=[];self.provider=os.environ.get('NEWS_REPORT_PROVIDER','pollinations-classic');self.model=os.environ.get('NEWS_REPORT_MODEL','qwen3.5:4b' if self.provider=='ollama' else 'openai-fast');self.free=FreeModel(base,scope)
  if self.provider not in {'pollinations-classic','ollama','openai-compatible'}:raise ValueError('Unknown reporting provider')
  self.writing_tokens=int(os.environ.get('NEWS_REPORT_OUTPUT_TOKENS','1450' if self.provider=='pollinations-classic' else '6000'));self.evidence_budget=8500 if self.provider=='pollinations-classic' else 18000;self.review_budget=10500 if self.provider=='pollinations-classic' else 26000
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
  endpoint=os.environ.get('NEWS_LOCAL_URL','http://host.docker.internal:11434') if provider=='ollama' else os.environ['NEWS_REPORT_API_URL']
  key=hashlib.sha256(json.dumps([SYSTEM,provider,endpoint,model,task,prompt,self.scope]).encode()).hexdigest();cache=self.base/'configured-cache';cache.mkdir(parents=True,exist_ok=True);path=cache/(key+'.json')
  if path.exists():return json.loads(path.read_text())['result']
  # Budget reserves worst-case output before sending a paid request. Unknown prices fail closed.
  headers={'Content-Type':'application/json'};messages=[{'role':'system','content':SYSTEM},{'role':'user','content':prompt}]
  tokens=self.writing_tokens if 'writing' in task else 3000
  if provider=='ollama':
   body={'model':model,'messages':messages,'stream':False,'format':'json','think':False,'options':{'temperature':0.1,'num_predict':tokens,'num_ctx':16384,'num_thread':4}};url=endpoint.rstrip('/')+'/api/chat'
  else:
   ratein=float(os.environ['NEWS_REPORT_INPUT_USD_M']);rateout=float(os.environ['NEWS_REPORT_OUTPUT_USD_M']);cap=float(os.environ.get('NEWS_REPORT_DAILY_USD','0'))
   with self.free.connect() as db:spent=db.execute('SELECT coalesce(sum(cost_usd),0) FROM calls WHERE at>=?',(int(time.time()//86400)*86400,)).fetchone()[0]
   reserve=(len(prompt)+len(SYSTEM))*ratein/1000000+tokens*rateout/1000000
   if spent+reserve>cap:raise Deferred('Configured inference expenditure limit reached')
   headers['Authorization']='Bearer '+os.environ['NEWS_REPORT_API_KEY'];body={'model':model,'messages':messages,'max_tokens':tokens,'response_format':{'type':'json_object'}};url=endpoint.rstrip('/')+'/chat/completions'
  start=time.time();error=None;raw={};result=None;cost=0
  try:
   with urllib.request.urlopen(urllib.request.Request(url,json.dumps(body).encode(),headers=headers),timeout=int(os.environ.get('NEWS_LOCAL_TIMEOUT','900')) if provider=='ollama' else 120) as response:raw=json.load(response)
   if provider=='ollama':
    if raw.get('done_reason')=='length':raise ValueError('Incomplete local output held')
    text=raw['message']['content'];usage={'prompt_tokens':raw.get('prompt_eval_count'),'completion_tokens':raw.get('eval_count')}
   else:
    if raw['choices'][0].get('finish_reason')=='length':raise ValueError('Incomplete hosted output held')
    text=raw['choices'][0]['message']['content'];usage=raw.get('usage',{});cost=(usage.get('prompt_tokens',len(prompt))*ratein+usage.get('completion_tokens',tokens)*rateout)/1000000
   result=json.loads(text.strip().removeprefix('```json').removesuffix('```').strip())
   if not isinstance(result,dict):raise ValueError('Expected JSON object')
  except Exception as exc:
   error=type(exc).__name__+': '+str(exc);usage={}
   if provider!='ollama':cost=reserve
  record={'provider':provider,'model':model,'task':task,'at':start,'seconds':time.time()-start,'usage':usage,'cost_usd':cost,'electricity_cost':'not measured' if provider=='ollama' else None,'result':result,'error':error}
  (cache/(key+'.attempt-'+str(int(start))+'.json')).write_text(json.dumps(record,indent=2));
  with self.free.connect() as db:db.execute('INSERT OR REPLACE INTO calls VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(key+'@'+str(start),self.scope,task,start,record['seconds'],'error' if error else 'ok',len(prompt),usage.get('prompt_tokens'),usage.get('completion_tokens'),provider+':'+model,cost,error))
  if error:raise RuntimeError(error)
  path.write_text(json.dumps(record,indent=2));return result
