"""Dedicated-relay recovery; no actual tunnel or publication is modified by tests."""
import importlib.util,io,json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('lacuna_sync',Path(__file__).resolve().parents[1]/'scripts/publish-site.py')
sync=importlib.util.module_from_spec(spec);spec.loader.exec_module(sync)

class PublicSyncTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);(self.root/'.runtime').mkdir();(self.root/'qa/news-003.1').mkdir(parents=True)
  (self.root/'.runtime/publication.json').write_text(json.dumps({'site_url':'https://publication.example','publish_token':'fixture-only'}))
  self.rootpatch=patch.object(sync,'ROOT',self.root);self.rootpatch.start()
 def tearDown(self):self.rootpatch.stop();self.temp.cleanup()
 def test_startup_address_survives_old_logs_and_is_reused(self):
  calls=[]
  def run(args,**kw):
   calls.append(args);return SimpleNamespace(stdout='container-start' if 'inspect' in args else '',stderr='')
  def get(url):
   if url.endswith('/healthz'):return {'status':'ok'}
   if '/api/edition' in url:return {'reports':[{'id':str(i),'review':{'approved':True},'documents':[]} for i in range(7)],'processing':{'limitations':[]}}
   return {}
  response=SimpleNamespace(__enter__=lambda s:s,__exit__=lambda *a:False)
  class Response:
   def __enter__(self):return io.StringIO('{"published":true}')
   def __exit__(self,*args):pass
  with patch.object(sync.subprocess,'run',side_effect=run),patch.object(sync.subprocess,'Popen',return_value=SimpleNamespace(stdout=io.StringIO('startup https://fixture-relay.trycloudflare.com\n'),wait=lambda **kw:0)) as stream,patch.object(sync,'get',side_effect=get),patch.object(sync.urllib.request,'urlopen',return_value=Response()):
   sync.publish();sync.publish()
  self.assertEqual(stream.call_count,1);self.assertEqual(sum('logs' in c for c in calls),1)
  self.assertEqual(json.loads((self.root/'.runtime/relay.json').read_text())['url'],'https://fixture-relay.trycloudflare.com')
 def test_three_failed_checks_recover_only_dedicated_relay_when_local_is_healthy(self):
  (self.root/'.runtime/relay.json').write_text(json.dumps({'started':'container-start','url':'https://fixture-relay.trycloudflare.com','failures':2}))
  def get(url):
   if url.startswith('http://127.0.0.1:8882'):return {'status':'ok'}
   raise OSError('Relay expired')
  with patch.object(sync.subprocess,'run',return_value=SimpleNamespace(stdout='container-start')) as run,patch.object(sync,'get',side_effect=get):
   with self.assertRaises(ValueError):sync.publish()
   self.assertEqual(run.call_args_list[-1].args[0],['docker','restart','news-platform-public-tunnel'])
  self.assertFalse((self.root/'qa/news-003.1/latest-publication.json').exists())
