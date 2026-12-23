"""Public-source acquisition: pinned public DNS, no proxy/credentials, bounded extraction."""
import hashlib,http.client,ipaddress,json,re,socket,ssl,time,urllib.robotparser
from urllib.parse import urlsplit,urlunsplit,urljoin,parse_qsl
from bs4 import BeautifulSoup
from news_live import plain,now
class UnsafeURL(ValueError):pass

def public_url(url,resolver=socket.getaddrinfo):
 if not isinstance(url,str) or len(url)>2000 or any(ord(c)<32 for c in url):raise UnsafeURL('Invalid public URL')
 u=urlsplit(url.strip())
 if u.scheme not in {'http','https'} or not u.hostname or u.username or u.password or u.fragment:raise UnsafeURL('Use a public http/https URL without credentials or fragment')
 try:port=u.port or (443 if u.scheme=='https' else 80)
 except ValueError:raise UnsafeURL('Invalid port')
 if port not in {80,443}:raise UnsafeURL('Only public web ports 80/443 are supported')
 host=u.hostname.rstrip('.').encode('idna').decode('ascii').lower()
 if '%' in host or host=='localhost' or host.endswith(('.local','.localhost','.internal')):raise UnsafeURL('Private destinations are not allowed')
 if any(k.lower() in {'key','api_key','apikey','token','access_token','password','secret','signature','sig'} for k,v in parse_qsl(u.query)):raise UnsafeURL('Do not supply credentials or signed/private URLs')
 try:addresses=list(dict.fromkeys(row[4][0] for row in resolver(host,port,type=socket.SOCK_STREAM)))
 except socket.gaierror:raise UnsafeURL('Source DNS is unavailable')
 if not addresses or any((not ipaddress.ip_address(ip).is_global or ipaddress.ip_address(ip).is_multicast or ipaddress.ip_address(ip).is_reserved) for ip in addresses):raise UnsafeURL('Destination must resolve exclusively to public addresses')
 netloc=('['+host+']') if ':' in host else host
 if (u.scheme,port) not in {('http',80),('https',443)}:netloc+=':'+str(port)
 return urlunsplit((u.scheme,netloc,u.path or '/',u.query,'')),addresses[0],port

class PinnedHTTPS(http.client.HTTPSConnection):
 def __init__(self,host,ip,port):super().__init__(host,port=port,timeout=20,context=ssl.create_default_context());self.ip=ip
 def connect(self):self.sock=self._context.wrap_socket(socket.create_connection((self.ip,self.port),self.timeout),server_hostname=self.host)
class PinnedHTTP(http.client.HTTPConnection):
 def __init__(self,host,ip,port):super().__init__(host,port=port,timeout=20);self.ip=ip
 def connect(self):self.sock=socket.create_connection((self.ip,self.port),self.timeout)

def request(url,headers=None,limit=2000000):
 original=urlsplit(url).hostname
 for hop in range(4):
  canonical,ip,port=public_url(url);u=urlsplit(canonical)
  if u.hostname!=original:raise UnsafeURL('Cross-host redirect held; introduce the destination explicitly')
  conn=(PinnedHTTPS if u.scheme=='https' else PinnedHTTP)(u.hostname,ip,port)
  try:
   conn.request('GET',u.path+('?' + u.query if u.query else ''),headers={'User-Agent':'NewsPlatform/0.3 public research reader','Accept':'text/html,application/rss+xml,application/atom+xml,application/json,text/plain',**(headers or {})})
   r=conn.getresponse();meta={k.lower():v for k,v in r.getheaders()}
   if r.status in {301,302,303,307,308}:
    url=urljoin(canonical,meta.get('location',''));continue
   if r.status==304:return b'',meta,304,canonical
   if r.status>=400:raise ValueError('Source unavailable (HTTP '+str(r.status)+'); not evidence of no developments')
   chunks=[];size=0;deadline=time.monotonic()+25
   while True:
    if time.monotonic()>deadline:raise ValueError('Source exceeded acquisition time budget')
    part=r.read1(min(65536,limit+1-size))
    if not part:break
    chunks.append(part);size+=len(part)
    if size>limit:raise ValueError('Source exceeds the bounded acquisition size')
   raw=b''.join(chunks)
   return raw,meta,r.status,canonical
  finally:conn.close()
 raise ValueError('Too many source redirects')

def allowed(url,cache):
 origin=urlsplit(url);robots=urlunsplit((origin.scheme,origin.netloc,'/robots.txt','',''));key=hashlib.sha256(robots.encode()).hexdigest();p=cache/('robots-'+key+'.json')
 if p.exists():
  prior=json.loads(p.read_text())
  if prior['checked']>time.time()-3600 and prior.get('url')==url:return prior['allow'],prior['note']
 try:
  raw,_,_,_=request(robots,limit=200000);parser=urllib.robotparser.RobotFileParser();parser.parse(raw.decode(errors='replace').splitlines());ok=parser.can_fetch('NewsPlatform',url);note='robots permits this path' if ok else 'robots disallows this path'
 except ValueError as e:
  # 404 means the origin has no robots policy; 401/403 and other failures are held.
  ok='HTTP 404' in str(e);note='No robots file (404); factual analysis only' if ok else str(e)
 p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps({'checked':time.time(),'url':url,'allow':ok,'note':note}));return ok,note

def parse(raw,url,content_type=''):
 import xml.etree.ElementTree as ET
 text=raw.decode('utf-8',errors='replace');kind='html';links=[];published=None
 if raw.startswith(b'%PDF'):
  raise ValueError('PDF detected; automated PDF/table extraction is not enabled in this candidate')
 if 'text/plain' in content_type and '<html' not in text.lower() and not text.lstrip().startswith(('{','[','<?xml','<rss','<feed')):
  paragraphs=[plain(x) for x in re.split(r'\n\s*\n|\r\n',text) if len(plain(x))>=65][:80]
  if not paragraphs:raise ValueError('Insufficient public plain text')
  return {'method':'text','title':urlsplit(url).hostname+' public document','paragraphs':paragraphs,'links':[],'feeds':[],'published':None}
 if 'json' in content_type or text.lstrip().startswith(('{','[')):
  data=json.loads(text);rows=data.get('results',data.get('items',data.get('message',data))) if isinstance(data,dict) else data
  if isinstance(rows,dict) and isinstance(rows.get('items'),list):rows=rows['items']
  rows=rows[:8] if isinstance(rows,list) else [rows]
  priority=['title','description','product_description','reason_for_recall','code_info','report_date','recall_initiation_date','status','classification','recalling_firm','distribution_pattern']
  paragraphs=[json.dumps({**{k:r[k] for k in priority if k in r},**{k:v for k,v in r.items() if k not in priority}},ensure_ascii=False)[:5000] if isinstance(r,dict) else str(r)[:5000] for r in rows];title=urlsplit(url).hostname+' public data';kind='json'
 elif 'xml' in content_type or text.lstrip().startswith(('<?xml','<rss','<feed')):
  root=ET.fromstring(raw);items=root.findall('.//item') or root.findall('{http://www.w3.org/2005/Atom}entry');paragraphs=[];kind='feed'
  title=plain(root.findtext('./channel/title') or root.findtext('{http://www.w3.org/2005/Atom}title') or urlsplit(url).hostname)
  for item in items[:15]:
   vals={x.tag.split('}')[-1]:plain(x.text) for x in item if x.tag.split('}')[-1] in {'title','description','summary','pubDate','published','updated','link'}}
   paragraphs.append(json.dumps(vals,ensure_ascii=False)[:4500]);link=item.findtext('link') or next((x.get('href') for x in item if x.tag.endswith('link') and x.get('href')),None)
   if link:links.append({'title':vals.get('title',''),'url':urljoin(url,link)})
 else:
  soup=BeautifulSoup(raw,'html.parser');title=plain((soup.title.get_text() if soup.title else '') or urlsplit(url).hostname)
  m=soup.find('meta',attrs={'property':'article:published_time'}) or soup.find('meta',attrs={'name':'citation_date'}) or soup.find('meta',attrs={'name':'DC.date'}) or soup.find('meta',attrs={'name':'dc.date'}) or soup.find('meta',attrs={'itemprop':'datePublished'})
  published=m.get('content') if m else None
  authors=[x.get('content') for x in soup.find_all('meta',attrs={'name':'citation_author'}) if x.get('content')]
  license_tag=soup.find('link',rel='license');license_url=urljoin(url,license_tag['href']) if license_tag and license_tag.get('href') else None
  if license_url and urlsplit(license_url).scheme not in {'http','https'}:license_url=None
  if not published:
   element=soup.find('time',attrs={'datetime':True})
   if element:published=element.get('datetime')
  if not published:
   element=soup.select_one('[itemprop="datePublished"], .article__time, .published-date, .publication-date')
   if element:
    value=element.get('content') or element.get_text(' ',strip=True)
    from datetime import datetime
    for pattern in ('%B %d, %Y','%b %d, %Y','%Y-%m-%d'):
     try:published=datetime.strptime(value,pattern).date().isoformat();break
     except ValueError:pass
  feeds=[urljoin(url,x['href']) for x in soup.find_all('link',href=True) if x.get('type') in {'application/rss+xml','application/atom+xml'}]
  for x in soup(['script','style','nav','footer','header','form','svg','noscript']):x.decompose()
  body=soup.select_one('#artText') or soup.find('article') or soup.find('main') or soup.body or soup
  links=[{'title':a.get_text(' ',strip=True)[:180],'url':urljoin(url,a['href'])} for a in body.find_all('a',href=True) if len(a.get_text(' ',strip=True))>12][:160]
  media=[]
  for fig in body.find_all('figure'):
   caption=fig.find('figcaption');image=fig.find('img');media.append({'caption':caption.get_text(' ',strip=True) if caption else '', 'image_url':urljoin(url,image.get('src','')) if image else None,'role':'illustration','depicted_event_date':None,'chronology':'Image/caption dates must be established independently; document publication is not the depicted event date.'})
  paragraphs=[];structure=[];heading=''
  for x in body.find_all(['p','li','h2','h3','h4','blockquote','table']):
   if x.find_parent(['figcaption','table','blockquote']) or x.find_parent('li'):continue
   text=' '.join(x.get_text(' ',strip=True).split())
   if x.name in {'h2','h3','h4'}:
    heading=text;structure.append({'type':'heading','level':int(x.name[1]),'text':text});continue
   if not text or len(text)>16000 or text in paragraphs:continue
   if len(text)<15 and x.name not in {'li','table'}:continue
   row={'type':x.name,'text':text,'heading':heading,'paragraph_index':len(paragraphs)}
   if x.name=='table':row['rows']=[[cell.get_text(' ',strip=True) for cell in tr.find_all(['th','td'])] for tr in x.find_all('tr')]
   structure.append(row);paragraphs.append(text)
  if sum(map(len,paragraphs))<300 and feeds:return {'method':'feed-discovery','feeds':feeds,'title':title,'paragraphs':[],'links':links,'published':published}
  if sum(map(len,paragraphs))<150:raise ValueError('Insufficient public source text; dynamic/paywalled/empty page held')
  return {'method':kind,'title':title,'authors':authors,'license_url':license_url,'paragraphs':paragraphs[:160],'structure':structure,'media':media,'chronology':{'document_published':published,'event_date':None,'event_date_basis':'Not inferred from publication or illustration'},'links':links,'feeds':feeds,'published':published}
 if not paragraphs:raise ValueError('No usable source records; empty and unavailable are distinct')
 return {'method':kind,'title':title,'paragraphs':paragraphs,'links':links,'feeds':[],'published':published}
