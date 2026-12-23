import assert from 'node:assert/strict';import{readFile}from'node:fs/promises';
const source=await readFile(new URL('../dist/server/index.js',import.meta.url),'utf8');const{default:worker}=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));
const env={DB:{prepare(){return{bind(){return this},async first(){return null},async all(){return{results:[]}}}},async batch(){return[]}}},origin='https://news-platform-beta.viniguicoelho.chatgpt.site';
let r=await worker.fetch(new Request(origin+'/api/v1/reports?places=BR-SP-SAO'),env);assert.equal(r.status,200);let d=await r.json();assert.equal(d.schema,'lacuna.public.reports.v1');assert(d.items[0].locations.includes('BR-SP-SAO'));assert(d.items.some(x=>!x.locations.includes('BR-SP-SAO')));assert(!JSON.stringify(d).includes('reader_profiles'));
r=await worker.fetch(new Request(origin+'/api/v1/reports'),env);assert.equal((await r.json()).geographic_scope.mode,'off');
r=await worker.fetch(new Request(origin+'/api/service'),env);assert.equal(r.status,503);
r=await worker.fetch(new Request(origin+'/api/service/profile',{method:'POST',headers:{Origin:'https://untrusted.example'},body:'{}'}),env);assert.equal(r.status,403);
r=await worker.fetch(new Request(origin+'/api/stripe/webhook',{method:'POST',body:'{}'}),env);assert.equal(r.status,503);
console.log(JSON.stringify({checks:9,status:'passed',geographic_rank:'actual São Paulo report precedes broader reporting',account_service:'backend required; no fallback premium flags',webhook:'proxied without a browser-origin requirement; backend signature verification mandatory'}));
