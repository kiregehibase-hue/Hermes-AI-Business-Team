"""Checkpointed production stages for the autonomous open-data science series."""
import hashlib,json,re,subprocess
from pathlib import Path
from integrations import youtube_autonomy_sources as sources
from integrations import youtube_local_render as media
from integrations import youtube_seismic_art as art
from integrations import youtube_seismic_editorial as editorial
import os

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'state'/'youtube-autonomy'
STAGES=('research','script','script_analysis','script_revision','script_reanalysis','seo',
        'longform_production','thumbnail_plan','quality_assurance')
def digest(path):return media.digest(path)
def ref(path):
 return {'name':path.relative_to(BASE).as_posix(),'sha256':digest(path),'size_bytes':path.stat().st_size}
def resolve_ref(r):
 if not isinstance(r,dict) or not isinstance(r.get('name'),str):raise ValueError('Missing artifact')
 p=(BASE/r['name']).resolve(strict=True);p.relative_to(BASE.resolve())
 if not p.is_file() or p.stat().st_size!=r.get('size_bytes') or digest(p)!=r.get('sha256'):raise ValueError('Artifact integrity failure')
 return p
def jobdir(wid):
 if not re.fullmatch(r'auto-seismic-[0-9a-f]{24}',wid):raise ValueError('Invalid workflow identity')
 p=BASE/'jobs'/wid;p.mkdir(parents=True,exist_ok=True)
 if p.resolve().parent!=(BASE/'jobs').resolve():raise ValueError('Unsafe job directory')
 return p
def write_json(path,obj):
 with path.open('x',encoding='utf-8') as f:json.dump(obj,f,ensure_ascii=False,sort_keys=True,allow_nan=False)
 return ref(path)
def read_stage(ctx,stage,wid):
 record=ctx.workflow_stage_checkpoint(stage)
 p=record['payload']
 if p.get('kind')!='youtube_autonomy_stage' or p.get('workflow_id')!=wid or p.get('task_id')!=record['task_id'] or p.get('stage')!=stage:
  raise ValueError('Stage checkpoint identity mismatch')
 return json.loads(resolve_ref(p['artifact']).read_text(encoding='utf-8'))
def clean_place(s):
 if not isinstance(s,str) or not re.fullmatch(r"[A-Za-z0-9 ,.'-]{2,80}",s):raise ValueError('Unsafe place label')
 return s
def validate_events(events):
 if not isinstance(events,list) or len(events)!=3:raise ValueError('Three events required')
 if len({e['usgs']['id'] for e in events})!=3:raise ValueError('Duplicate events')
 for e in events:
  a,b=e['usgs'],e['emsc'];clean_place(a['place'])
  if not e.get('passed') or not sources.compatible(a,b):raise ValueError('Unverified catalog match')
  if len(e.get('sources',[]))!=2 or not all(re.fullmatch('[0-9a-f]{64}',x.get('sha256','')) for x in e['sources']):
   raise ValueError('Missing source provenance')
 return events
def clock(a):return sources.stamp(a['time']).strftime('%d %B %Y at %H:%M:%S UTC')
def draft(events,angle="magnitude"):
 validate_events(events)
 parts=["""How closely do two earthquake catalogs describe the same event? In this episode we compare three recently recorded events using the published solutions from the United States Geological Survey and the European Mediterranean Seismological Centre. Each pair was matched by time, position and magnitude. We will look at the numbers together, including the differences between the two records."""]

 for i,e in enumerate(events,1):
  a,b=e['usgs'],e['emsc'];c=e['checks']
  parts.append(f"""Event {i} appears in the USGS catalog as {clean_place(a['place'])}. Its origin is listed as {clock(a)}. The USGS location is {abs(a['lat']):.2f} degrees {'north' if a['lat']>=0 else 'south'} and {abs(a['lon']):.2f} degrees {'east' if a['lon']>=0 else 'west'}. The reported magnitude is {a['mag']}. The EMSC solution lists magnitude {b['mag']}. The two listed positions are approximately {c['distance_km']} kilometres apart. Notice that the catalog entries describe a location and a magnitude separately.""")
 parts.append("""Now place the three magnitude pairs side by side. The cyan bars represent the USGS values and the gold bars represent EMSC values. The chart uses the same scale for every bar. The difference between the two values is calculated directly from the published numbers. A close match helps us identify a candidate pair, but it does not establish that the underlying observations were entirely independent. Both catalogs can use observations from some of the same stations.""")
 parts.append("""For this comparison we required the origin times to be within thirty five seconds, the locations within eighty kilometres, and the magnitudes within four tenths. We also required a reviewed USGS entry and an EMSC authored solution. The numbers shown here are catalog estimates. They can change as additional analysis becomes available. The source links and attribution are in the description so you can inspect the records and repeat the comparison. Which difference would you look at first when matching two entries?""")
 if angle=='location':
  parts[0]="How far apart are two catalog locations for the same earthquake? We compare three matched USGS and EMSC solutions, starting with the positions and then checking the magnitude estimates."
  parts[4]="The location differences shown on the chart are great circle distances calculated from the two sets of latitude and longitude coordinates. They measure separation between catalog positions, not the size of the earthquake. The two agencies can share station observations, so close agreement does not prove independent measurements. Compare these distances with the time differences before deciding whether two entries describe the same event."
 elif angle!='magnitude':raise ValueError('Unknown editorial angle')
 return parts
def revise(parts):
 return [p.replace('Notice that the catalog entries describe a location and a magnitude separately.',
                   'Read the location and magnitude as separate fields in each catalog entry.').replace(
                   'The difference between the two values is calculated directly from the published numbers.',
                   'Subtracting the smaller value from the larger gives the magnitude difference for each pair.') for p in parts]
def analyze(parts,events,revision=False,angle="magnitude"):
 expected=revise(draft(events,angle)) if revision else draft(events,angle)
 words=len(' '.join(parts).split())
 return {'passed':parts==expected and 300<=words<=550 and len(parts)==6,
         'word_count':words,'verified_event_count':len(events),'exact_evidence_match':parts==expected,
         'revision':revision}
def execute(stage,task,ctx,wid):
 import time
 from integrations import hermes_media_resources as usage
 start=time.monotonic();ok=False
 try:
  result=_execute(stage,task,ctx,wid);ok=True
  return result
 finally:
  usage.record({'at_unix':time.time(),'kind':'production_stage','stage':stage,'success':ok,
                'seconds':round(time.monotonic()-start,3),'memory':usage.memory()})

def _execute(stage,task,ctx,wid):
 if stage not in STAGES:raise ValueError('Unsupported stage')
 req=ctx.workflow_request_payload()
 if req.get('content_mode')!='autonomous_seismic' or req.get('workflow')!='youtube_production':raise ValueError('Invalid request')
 version=req.get('editorial_version',1)
 if version not in (1,2):raise ValueError('Unsupported editorial version')
 angle=req.get('angle','magnitude')
 if angle not in ('magnitude','location'):raise ValueError('Invalid editorial angle')
 d=jobdir(wid);attempt=task.attempts
 if type(attempt) is not int or attempt<1:raise ValueError('Invalid attempt')
 previous=ctx.latest_checkpoint()
 if previous:
  old=previous.get('payload',{})
  if old.get('kind')=='youtube_autonomy_stage' and old.get('workflow_id')==wid and old.get('task_id')==task.task_id and old.get('stage')==stage:
   resolve_ref(old['artifact']);return json.dumps({'status':'completed','stage':stage,'recovered':True})
 def get(s):return read_stage(ctx,s,wid)
 def make(events):
  validate_events(events)
  return editorial.generate(events,angle) if version==2 else draft(events,angle)
 def review(parts,events,revision=False):
  if version==1:return analyze(parts,events,revision,angle)
  validate_events(events)
  expected=editorial.revise(make(events)) if revision else make(events)
  count=len(' '.join(parts).split())
  return {'passed':parts==expected and 300<=count<=550 and len(parts)==6,
          'word_count':count,'verified_event_count':len(events),'exact_evidence_match':parts==expected,
          'revision':revision,'editorial_version':version}
 if stage=='research':
  ids=req.get('event_ids')
  if not isinstance(ids,list) or len(ids)!=3 or len(set(ids))!=3:raise ValueError('Invalid event selection')
  events=[]
  for eid in ids:
   ctx.renew();events.append(sources.verify(eid))
  obj={'events':validate_events(events),'passed':True}
 elif stage=='script':
  events=get('research')['events'];obj={'paragraphs':make(events)}
 elif stage=='script_analysis':
  obj=review(get('script')['paragraphs'],get('research')['events'])
  if not obj['passed']:raise ValueError('Draft analysis failed')
 elif stage=='script_revision':
  if not get('script_analysis')['passed']:raise ValueError('Draft analysis failed')
  obj={'paragraphs':(editorial.revise if version==2 else revise)(get('script')['paragraphs'])}
 elif stage=='script_reanalysis':
  obj=review(get('script_revision')['paragraphs'],get('research')['events'],True)
  if not obj['passed']:raise ValueError('Revision analysis failed')
 elif stage=='seo':
  events=get('research')['events'];date=sources.stamp(events[0]['usgs']['time']).strftime('%Y-%m-%d')
  title='Earth Signals | '+('Magnitude' if angle=='magnitude' else 'Location')+' comparison | '+date
  credits=['USGS Earthquake Hazards Program and EMSC-CSEM SeismicPortal (CC BY 4.0).']
  for e in events:
   credits+=['USGS '+str(e['usgs']['url']),'EMSC '+e['sources'][1]['url']]
  credits+=['EMSC license https://creativecommons.org/licenses/by/4.0/']
  obj={'title':title,'description':'Original comparison of three open earthquake catalog solutions.\n\n'+'\n'.join(credits)}
 elif stage=='longform_production':
  events=get('research')['events'];parts=get('script_revision')['paragraphs']
  if not get('script_reanalysis')['passed'] or not review(parts,events,True)['passed']:raise ValueError('Script gate failed')
  folder=d/f'video.attempt-{attempt:03d}'
  video,subs,meta=media.render(parts,folder,wid,heartbeat=ctx.renew,target_seconds=180,
                              scene_factory=lambda i:art.chart(events,i,angle))
  obj={'video':ref(video),'subtitles':ref(subs),'music':ref(Path(str(video)+'.music.json')),'media':meta}
 elif stage=='thumbnail_plan':
  seo=get('seo');path=d/f'thumbnail.attempt-{attempt:03d}.png'
  with path.open('xb') as f:f.write(art.thumbnail(seo['title']))
  obj={'thumbnail':ref(path)}
 elif stage=='quality_assurance':
  events=validate_events(get('research')['events']);parts=get('script_revision')['paragraphs']
  if not review(parts,events,True)['passed'] or not get('script_reanalysis')['passed']:raise ValueError('Evidence gate failed')
  prod=get('longform_production');video=resolve_ref(prod['video']);resolve_ref(prod['subtitles'])
  from integrations import youtube_background_music as music
  record=resolve_ref(prod['music'])
  if record!=Path(str(video)+'.music.json') or not music.verified_record(video)['audio_qa']['accepted']:
   raise ValueError('Music gate failed')
  thumb=resolve_ref(get('thumbnail_plan')['thumbnail'])
  probe=media.run([media.executable('ffprobe'),'-v','error','-show_streams','-show_format','-of','json',str(video)],heartbeat=ctx.renew)
  info=json.loads(probe.stdout);streams=info['streams'];v=next(s for s in streams if s['codec_type']=='video')
  codecs={s['codec_type']:s['codec_name'] for s in streams}
  if (abs(float(info['format']['duration'])-180)>2 or v['width']!=1280 or v['height']!=720
      or codecs.get('video')!='h264' or codecs.get('audio')!='aac' or codecs.get('subtitle')!='mov_text'):
   raise ValueError('Video technical gate failed')
  media.run([media.executable('ffmpeg'),'-hide_banner','-v','error','-xerror','-nostdin','-i',str(video),
             '-map','0:v:0','-map','0:a:0','-f','null','-'],heartbeat=ctx.renew)
  seo=get('seo')
  if thumb.read_bytes()!=art.thumbnail(seo['title']):raise ValueError('Thumbnail provenance failure')
  # The bridge reads this manifest and independently verifies the video hash.
  manifest={'editorial_version':version,'narration':parts,'dry_run':req.get('dry_run') is not False,'qa':{'accepted':True,'full_decode':True,
   'duration_seconds':float(info['format']['duration']),'evidence_match':True,'thumbnail_verified':True,'music_verified':True},
   'verification':{'passed':True,'event_ids':[e['usgs']['id'] for e in events]},
   'video':{'name':video.relative_to(d).as_posix(),'sha256':digest(video)},'music':prod['music'],
   'thumbnail':ref(thumb),'title':seo['title'],'description':seo['description'],
   'channel_id':req['channel_id'],'workflow_id':wid}
  mpath=d/f'publication.attempt-{attempt:03d}.json';mref=write_json(mpath,manifest)
  obj={'accepted':True,'manifest':mref}
 else:raise ValueError('Unknown stage')
 artifact=write_json(d/f'{stage}.attempt-{attempt:03d}.json',obj)
 ctx.checkpoint({'kind':'youtube_autonomy_stage','workflow_id':wid,'task_id':task.task_id,'stage':stage,'artifact':artifact})
 # This failpoint is available only to an explicitly interrupted dry-run worker.
 if req.get('dry_run') is True and os.environ.get('HERMES_DRY_INTERRUPT_STAGE')==stage:
  marker=d/('interrupted-'+stage+'.marker')
  try:
   with marker.open('x',encoding='utf-8') as f:f.write(task.task_id)
  except FileExistsError:pass
  else:os._exit(86)
 return json.dumps({'status':'completed','stage':stage,'artifact':artifact})
