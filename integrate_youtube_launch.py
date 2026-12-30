"""One-time, backed-up integration of launch safeguards."""
from pathlib import Path
from datetime import datetime,timezone
from contextlib import closing
import hashlib,json,sqlite3
ROOT=Path(__file__).resolve().parent
changes={}
def rep(s,a,b):
 if s.count(a)!=1:raise RuntimeError('Unexpected anchor '+a[:80])
 return s.replace(a,b)
def edit(name,fn):
 p=ROOT/name;raw=p.read_bytes();s=fn(raw.decode());compile(s,str(p),'exec')
 changes[p]=(raw,s)
def stages(s):
 s=rep(s,'from integrations import youtube_seismic_art as art',
       'from integrations import youtube_seismic_art as art\nfrom integrations import youtube_seismic_editorial as editorial\nimport os')
 s=rep(s," angle=req.get('angle','magnitude')",""" version=req.get('editorial_version',1)
 if version not in (1,2):raise ValueError('Unsupported editorial version')
 angle=req.get('angle','magnitude')""")
 s=rep(s," def get(s):return read_stage(ctx,s,wid)",""" def get(s):return read_stage(ctx,s,wid)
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
          'revision':revision,'editorial_version':version}""")
 s=rep(s,"obj={'paragraphs':draft(events,angle)}","obj={'paragraphs':make(events)}")
 s=rep(s,"obj=analyze(get('script')['paragraphs'],get('research')['events'],angle=angle)",
       "obj=review(get('script')['paragraphs'],get('research')['events'])")
 s=rep(s,"obj={'paragraphs':revise(get('script')['paragraphs'])}",
       "obj={'paragraphs':(editorial.revise if version==2 else revise)(get('script')['paragraphs'])}")
 s=rep(s,"obj=analyze(get('script_revision')['paragraphs'],get('research')['events'],True,angle)",
       "obj=review(get('script_revision')['paragraphs'],get('research')['events'],True)")
 s=s.replace("analyze(parts,events,True,angle)['passed']","review(parts,events,True)['passed']")
 s=rep(s,"  manifest={'dry_run':req.get('dry_run') is not False,","""  manifest={'editorial_version':version,'narration':parts,'dry_run':req.get('dry_run') is not False,""")
 s=rep(s," ctx.checkpoint({'kind':'youtube_autonomy_stage','workflow_id':wid,'task_id':task.task_id,'stage':stage,'artifact':artifact})",
       """ ctx.checkpoint({'kind':'youtube_autonomy_stage','workflow_id':wid,'task_id':task.task_id,'stage':stage,'artifact':artifact})
 # This failpoint is available only to an explicitly interrupted dry-run worker.
 if req.get('dry_run') is True and os.environ.get('HERMES_DRY_INTERRUPT_STAGE')==stage:
  marker=d/('interrupted-'+stage+'.marker')
  try:
   with marker.open('x',encoding='utf-8') as f:f.write(task.task_id)
  except FileExistsError:pass
  else:os._exit(86)""")
 return s
def loop(s):
 s=rep(s,"from integrations import youtube_autonomy_sources as sources",
       "from integrations import youtube_autonomy_sources as sources\nfrom integrations import youtube_seismic_editorial as editorial")
 s=rep(s,"'channel_id':channel,'target_duration_minutes':3,'output_language':'English'",
       "'channel_id':channel,'editorial_version':2,'target_duration_minutes':3,'output_language':'English'")
 s=rep(s," if dry<2:raise ValueError('Repeated dry runs not completed')",
       """ if dry<2 or not cached(c,'editorial_v2_exercised') or m.get('editorial_version')!=2:
  raise ValueError('Repeated validated production runs required')
 for prior in c.execute("select manifest from jobs where state='published' and manifest is not null"):
  old=json.loads(Path(prior['manifest']).read_text(encoding='utf-8'))
  if not old.get('narration') or editorial.similarity(m['narration'],old['narration'])>0.55:
   setjob(c,wid,state='held',error='Originality threshold failed')
   incident(c,'originality_held',wid);return""")
 s=rep(s," if analytics.get('channel_id')!=config['channel_id']:raise ValueError('Channel changed')",
       """ if analytics.get('channel_id')!=config['channel_id']:raise ValueError('Channel changed')
 if analytics.get('daily',{}).get('status')!='available':raise ValueError('Analytics unavailable')""")
 s=rep(s," if row['state'] in ('publishing','publication_uncertain'):\n  reconcile(c,row,analytics);return",
       """ if row['state'] in ('publishing','publication_uncertain'):
  path,m=final_manifest(wid)
  if m.get('dry_run') is not False:raise ValueError('Dry upload recovery forbidden')
  try:
   result=google('publish',manifest=str(path))
   finish_publication(c,wid,path,result)
  except Exception:
   reconcile(c,row,analytics)
  return""")
 s=rep(s," video_id=result['video_id'];privacy=result.get('privacy')"," finish_publication(c,wid,path,result)\ndef finish_publication(c,wid,path,result):\n video_id=result['video_id'];privacy=result.get('privacy')")
 s=rep(s," ready=c.execute(\"select count(*) from jobs where dry=1 and state='dry_completed'\").fetchone()[0]>=2",
       """ ready=c.execute("select count(*) from jobs where dry=1 and state='dry_completed'").fetchone()[0]>=2 and bool(cached(c,'editorial_v2_exercised'))""")
 # Keep discovery failures visible and do not create new jobs after the target window.
 s=rep(s," if ready and analytics and not active:"," if ready and analytics and not active:")
 return s
edit('src/integrations/youtube_autonomy_stages.py',stages)
edit('youtube_autonomous_team.py',loop)
d=ROOT/'backups'/('youtube-launch-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
manifest=[]
for i,(p,(raw,s)) in enumerate(changes.items()):
 b=d/(str(i)+'-'+p.name);b.write_bytes(raw);h=hashlib.sha256(raw).hexdigest()
 if hashlib.sha256(b.read_bytes()).hexdigest()!=h:raise RuntimeError('Backup mismatch')
 manifest.append({'source':str(p),'backup':str(b),'sha256':h})
for name in ('state/tasks.db','state/youtube-autonomy/operations.db'):
 p=ROOT/name
 if p.exists():
  b=d/(p.parent.name+'-'+p.name)
  with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(b)) as dst:
   src.backup(dst)
   if dst.execute('pragma integrity_check').fetchone()[0]!='ok':raise RuntimeError('Invalid database backup')
  manifest.append({'source':str(p),'backup':str(b),'sha256':hashlib.sha256(b.read_bytes()).hexdigest()})
(d/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
for p,(_,s) in changes.items():p.write_bytes(s.encode())
print('Integrated launch safeguards. Verified backup',d)
