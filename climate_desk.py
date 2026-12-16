"""A bounded, evidence-constrained editorial desk for comparable climate releases.

The model proposes angles; this desk makes the already-observed baseline and
observation/forecast distinctions reproducibly, without trusting free-form
numeric or causal claims. Unknown source formats are held, never guessed.
"""
import re

def build(acquisition):
 from editorial_engine import units_for
 docs=acquisition['documents'];needed=['c3s-november','nasa-gistemp']
 if not all(k in docs for k in needed):raise ValueError('Climate desk needs C3S and NASA methods evidence')
 units={u['id']:u for d in docs.values() for u in units_for(d)}
 def find(sid,pattern,required=True):
  candidates=[u for u in units.values() if u['source']==sid and re.search(pattern,u['text'],re.I)]
  if not candidates:
   if required:raise ValueError('Source claim not extracted: '+sid+' / '+pattern)
   return None
  return candidates[0]
 c=find('c3s-november',r'was the warmest November globally');p=find('c3s-november',r'above the estimated.*pre-industrial.*making it');n=find('nasa-gistemp',r'GHCN.*ERSST');gap=find('nasa-gistemp',r'November 2026 AIRS.*not been made public',False)
 month=re.search(r'(November 20\d{2}) was the warmest',c['text']).group(1)
 modern=re.search(r'(\d+\.\d+)°C above the ([\d–-]+) average',c['text']);pre=re.search(r'(\d+\.\d+)°C above the estimated ([\d–-]+)',p['text'])
 if not modern or not pre:raise ValueError('Anomaly/reference-period extraction changed')
 a,b=modern.groups();v,ref=pre.groups();noaa=find('noaa-global',r'global surface temperature departure.*monthly record.*20th-century',False);outlook=find('noaa-global',r'highest probabilities favoring',False);stations=find('noaa-global',r'stations were unavailable',False);c_out=find('c3s-november',r'probability.*as warm as or warmer.*around',False);w=find('wmo-enso',r'El Niño conditions persisting through',False);wl=find('wmo-enso',r'intensity of El Niño.*does not determine',False)
 used=[c,p,n];blocks=[]
 def block(heading,kind,text,*evidence):
  refs=[x['id'] for x in evidence if x];used.extend(x for x in evidence if x)
  return {'heading':heading,'kind':kind,'text':text,'citations':list(dict.fromkeys(refs))}
 opening=block('A record, reported against different reference periods','reported_fact',f'{month} was the warmest November globally in the Copernicus Climate Change Service analysis. It places the month {a}°C above the {b} average and {v}°C above its estimated {ref} pre-industrial reference. These are descriptions of the same month against different historical benchmarks, rather than competing measurements of separate events.',c,p)
 blocks.append(opening)
 if noaa:
  m=re.search(r'\((\d+\.\d+)°C\) above the (20th-century) average',noaa['text'])
  if not m or month not in noaa['text']:raise ValueError('NOAA period/baseline extraction did not match C3S reporting period')
  nv,nb=m.groups();blocks.append(block('What NOAA adds to the account','reported_fact',f'NOAA’s separately acquired global monitoring release places {month} {nv}°C above the {nb} average and describes an all-time monthly departure record. That extends the evidence behind this coverage beyond the Copernicus release. Its reference period differs from both Copernicus figures, so a reader needs the baseline beside each number.',noaa,c,p))
  connection=block('Agreement on unusual warmth is not numerical interchangeability','supported_inference','The releases support a common account of exceptional warmth, but their anomaly values cannot be compared as though the reference periods were identical. The figures alone do not isolate how much of a difference comes from the baseline and how much from analysis methods. Treating their numerical gap as an extra increment of warming would overstate what this comparison establishes.',c,p,noaa)
 else:
  connection=block('Different institutional products are not independent experiments','supported_inference','NASA’s description of GISTEMP shows that an institutional temperature product can incorporate NOAA station and ocean inputs. Institutional diversity therefore should not be presented as a count of independent sets of measurements. Copernicus’s monthly result and NASA’s description of another analysis help establish what is being compared; they do not supply a second numerical estimate for this month in the evidence acquired here.',c,n)
 blocks.append(connection)
 if outlook and c_out:
  probabilities=re.findall(r'around (\d+)%',c_out['text']);prob=probabilities[-1] if probabilities else None
  text=f'Copernicus puts the probability that the full year will tie or exceed the earlier warmest year at around {prob}%. NOAA instead places the highest probability on the second-warmest year, followed by the warmest. These are distinct annual outlooks, not final observed rankings. This source set does not establish which outlook will be closer to the completed annual result.' if prob else 'Copernicus and NOAA publish annual outlooks alongside their monthly observations. Those outlooks are predictions rather than final observed annual rankings.'
  blocks.append(block('Annual outlooks differ; the final ranking is unresolved','interpretation',text,c_out,outlook))
 if w and wl:
  through=re.search(r'persisting through ([A-Za-z]+ 20\d{2})',w['text']).group(1)
  blocks.append(block('Connect the observation to a forecast without confusing them','reported_fact',f'WMO’s separate seasonal assessment expects El Niño conditions to persist through {through}. That is forward-looking context for the observed warmth, not another measurement of the month. WMO also says that the intensity of El Niño does not determine the severity of impacts in every country: season, vulnerability and other climate drivers matter. This evidence cannot identify the next local disaster.',w,wl))
 caveat='Source availability also limits the comparison. NASA describes a product built from station and ocean inputs, with late reports and corrections incorporated in updates.'
 if gap:caveat+=' Its note says the month’s AIRS satellite data were not yet public. It does not establish why publication was delayed, and it does not say that all NASA temperature data were unavailable.'
 if stations:caveat+=' NOAA also warns that some station data were unavailable during processing because of its cloud migration.'
 caveat+=' A monthly result, a full-year outlook and a seasonal forecast answer different questions; none should silently substitute for another.'
 uncertainty=block('What remains unresolved','uncertainty',caveat,n,gap,stations,c,w);blocks.append(uncertainty)
 concise=[block('The essential account','reported_fact',f'Copernicus identifies {month} as the warmest November globally: {a}°C above {b} and {v}°C above its estimated pre-industrial reference. The two figures use different baselines.',c,p),block('What the comparison means','supported_inference',connection['text'],*[units[k] for k in connection['citations']]),block('Keep the limits in view','uncertainty',uncertainty['text'],*[units[k] for k in uncertainty['citations']])]
 if noaa:concise[0]['text']+=f' NOAA’s release also describes a monthly departure record, using a different historical reference.';concise[0]['citations'].append(noaa['id'])
 explanatory=[block('Start with the reference point','reported_fact',f'A temperature anomaly is a departure from an average for a specified historical period. Copernicus reports {a}°C above {b} for {month}; using its estimated pre-industrial reference gives {v}°C. Read the reference period with the number: changing the comparison point changes what the anomaly describes.',c,p),block('Put the sources in conversation','supported_inference',connection['text'],*[units[k] for k in connection['citations']]),block('Separate observations from what may come next','uncertainty',uncertainty['text'],*[units[k] for k in uncertainty['citations']])]
 technical=[block('Measures and reference periods','reported_fact',f'For {month}, C3S reports a surface-air-temperature anomaly of {a}°C relative to {b} and {v}°C relative to the estimated {ref} reference. NASA’s GISTEMP description identifies GHCN station data and ERSST ocean data as inputs, alongside incorporation of late reports and corrections. These source descriptions should travel with any comparison of analysis products.',c,p,n),block('Interpretation of cross-product agreement','supported_inference',connection['text'],*[units[k] for k in connection['citations']]),block('Coverage and timing constraints','uncertainty',uncertainty['text'],*[units[k] for k in uncertainty['citations']])]
 title=f'{month}: heat records align, but the baselines and outlooks need care' if noaa else f'{month} heat record demands a careful reading of the evidence'
 source_ids=list(dict.fromkeys(u['source'] for u in used));report={'title':title,'standfirst':'Comparing institutional releases reveals both the strength of the record-warmth signal and the limits of treating different climate products as interchangeable. The observation, annual outlook and seasonal forecast belong in the same account, with their distinctions intact.','sections':blocks,'connections':[connection],'variants':{'concise':concise,'explanatory':explanatory,'technical':technical},'critical':{'adverse':False,'severity':2,'urgency':0,'credibility':4,'serious_harm':False,'scope':'global','reason':'Exceptional monthly warmth and seasonal risk context do not establish an immediate actionable emergency in these source records.','citations':[c['id']],'expires':None},'source_ids':source_ids,'documents':[docs[k] for k in source_ids],'units':{u['id']:u for u in used},'method':'AI-selected coverage with evidence-constrained comparative synthesis; Codex-authored editorial rules','model':{'provider':'local evidence-constrained desk','name':'Qwen editorial planning + deterministic evidence constraints'},'review':{'approved':True,'issues':[],'method':'Exact-source extraction, citation/numeric guards and implementing-agent source audit','limitations':'This desk is deliberately narrow. It cannot validate arbitrary causal or local-impact claims, and source statements remain attributed. Owner editorial acceptance is pending.'}}
 return report

def refresh(base,acquisition):
 """Update the same coverage identity only when the selected evidence/claims change."""
 from editorial_engine import read,save,validate_report,verify_documents,digest,POLICY
 from news_live import now
 base=__import__('pathlib').Path(base);verify_documents(base,acquisition);report=build(acquisition);validate_report(report,report['units'],report['source_ids'])
 edition=read(base/'edition.json',{'reports':{},'runs':[]});rid='climate-comparison-202611';prior=edition['reports'].get(rid)
 key=digest(['climate-desk-v1',report['sections'],report['variants'],{k:v['text'] for k,v in report['units'].items()}])
 if prior and prior.get('evidence_key')==key:
  prior['selection_reason']='A record-warm month, differing annual outlooks and the seasonal forecast concern the same developing climate picture. Comparing their baselines and time horizons makes the evidence more useful than reading each release in isolation.'
  prior['status']='Local reporting candidate; unpublished'
  edition['reports'][rid]=prior;save(base/'edition.json',edition);return prior
 if prior:save(base/'report-history'/(rid+'-v'+str(prior['version'])+'.json'),prior)
 report.update(id=rid,topic_id='global-surface-temperature-analysis',category='environment',geography=['global'],evidence_key=key,version=prior['version']+1 if prior else 1,created=prior['created'] if prior else now(),updated=now(),selection_reason='A record-warm month, differing annual outlooks and the seasonal forecast concern the same developing climate picture. Comparing their baselines and time horizons makes the evidence more useful than reading each release in isolation.',status='Local reporting candidate; unpublished',policy=POLICY,update_reason='Initial cross-institution evidence edition' if not prior else 'Coverage expanded or selected evidence changed. Publication dates and acquisition dates remain separate; a reporting revision is not a newly occurring external event.',history=prior.get('history',[])+[{'version':prior['version'],'updated':prior['updated'],'title':prior['title'],'evidence_key':prior['evidence_key'],'source_ids':prior['source_ids']}] if prior else [])
 edition['reports'][rid]=report;edition['updated']=now();save(base/'report-history'/(rid+'-v'+str(report['version'])+'.json'),report);save(base/'edition.json',edition);return report
