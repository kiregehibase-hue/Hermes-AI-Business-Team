"""Persistent, bounded YouTube operating loop using the existing Hermes coordinator."""
import argparse,ctypes,hashlib,html,json,os,sqlite3,subprocess,sys,time
from contextlib import closing,contextmanager
from datetime import datetime,timedelta,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'src'))
from integrations import youtube_autonomy_sources as sources
from integrations import youtube_seismic_editorial as editorial
from integrations.youtube_autonomy_stages import BASE,STAGES,jobdir,resolve_ref
CONFIG=ROOT/'youtube-autonomy-config.json'
def now():return datetime.now(timezone.utc)
def iso():return now().isoformat()
def cfg():return json.loads(CONFIG.read_text(encoding='utf-8'))
def db():
 BASE.mkdir(parents=True,exist_ok=True)
 c=sqlite3.connect(BASE/'operations.db',timeout=30);c.row_factory=sqlite3.Row
 c.execute('pragma journal_mode=WAL');c.execute('pragma foreign_keys=ON')
 c.executescript('''
 create table if not exists jobs(wid text primary key, ids text not null, angle text not null,
 dry integer not null, state text not null, attempts integer not null default 0,
 manifest text, video_id text, created text not null, updated text not null, error text);
 create table if not exists event_reservations(event_id text primary key,wid text not null references jobs(wid));
 create table if not exists cache(key text primary key,value text not null,updated text not null);
 create table if not exists incidents(id integer primary key,at text not null,kind text not null,detail text not null);
 ''');return c
def incident(c,kind,detail):
 detail=str(detail)[:400]
 recent=c.execute('select 1 from incidents where kind=? and detail=? and at>? limit 1',
                  (kind,detail,(now()-timedelta(hours=1)).isoformat())).fetchone()
 if recent:return
 at=iso()
 c.execute('insert into incidents(at,kind,detail) values(?,?,?)',(at,kind,detail));c.commit()
 with (BASE/'failure-alerts.jsonl').open('a',encoding='utf-8') as f:
  f.write(json.dumps({'at':at,'kind':kind,'detail':detail})+'\n')
def setjob(c,wid,**values):
 allowed={'state','attempts','manifest','video_id','error'}
 if not values or not set(values)<=allowed:raise ValueError('Invalid update')
 values['updated']=iso()
 c.execute('update jobs set '+','.join(k+'=?' for k in values)+' where wid=?',(*values.values(),wid));c.commit()
def cache(c,key,value):
 c.execute('insert into cache values(?,?,?) on conflict(key) do update set value=excluded.value,updated=excluded.updated',
           (key,json.dumps(value,allow_nan=False),iso()));c.commit()
def cached(c,key):
 r=c.execute('select value from cache where key=?',(key,)).fetchone()
 return json.loads(r[0]) if r else None
@contextmanager
def exclusive():
 if os.name=='nt':
  k=ctypes.windll.kernel32;k.CreateMutexW.restype=ctypes.c_void_p
  handle=k.CreateMutexW(None,False,'Local\\HermesYouTubeAutonomousTeam')
  if not handle:raise RuntimeError('mutex_unavailable')
  result=k.WaitForSingleObject(ctypes.c_void_p(handle),0)
  if result not in (0,0x80):k.CloseHandle(ctypes.c_void_p(handle));raise RuntimeError('another_worker_active')
  try:yield
  finally:k.ReleaseMutex(ctypes.c_void_p(handle));k.CloseHandle(ctypes.c_void_p(handle))
 else:
  import fcntl
  BASE.mkdir(parents=True,exist_ok=True)
  with (BASE/'worker.lock').open('a') as f:
   fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
   try:yield
   finally:fcntl.flock(f,fcntl.LOCK_UN)
def google(op,**kw):
 exe=Path.home()/'HermesResearch/youtube-viral-bot/.venv/Scripts/python.exe'
 p=subprocess.run([str(exe),'-B',str(ROOT/'youtube_autonomy_google.py')],input=json.dumps(dict(operation=op,**kw)),
    capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=1800,
    creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
 try:result=json.loads(p.stdout)
 except ValueError:raise RuntimeError('youtube_bridge_failed')
 if not result.get('ok'):raise RuntimeError('youtube_'+str(result.get('reason',result.get('error','failed'))))
 return result['data']
def hermes(*args):
 env=os.environ.copy();env.update(PYTHONPATH=str(ROOT/'src'),PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
 metrics=None
 if len(args)>=2 and args[0]=='resume' and str(args[1]).startswith('auto-seismic-'):
  metrics=jobdir(args[1])/'media-resources.jsonl'
  env['HERMES_MEDIA_METRICS']=str(metrics)
 python=str(ROOT/'.venv/Scripts/python.exe') if os.name=='nt' else sys.executable
 if metrics:
  from integrations import hermes_media_resources as resources
  return resources.run([python,'-B','-m','master','workflow',*args],cwd=ROOT,env=env,
    creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0,
    timeout=10800,metrics_path=metrics,text=True,encoding='utf-8',errors='replace')
 return subprocess.run([python,'-B','-m','master','workflow',*args],cwd=ROOT,env=env,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0,
        capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=10800)
def workflow_exists(wid):
 dbpath=ROOT/'state/tasks.db'
 with closing(sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True)) as c:
  row=c.execute('select status from business_workflows where workflow_id=?',(wid,)).fetchone()
  return row[0] if row else None
def final_manifest(wid):
 dbpath=ROOT/'state/tasks.db'
 with closing(sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True)) as c:
  row=c.execute('select stage_task_ids_json from business_workflows where workflow_id=?',(wid,)).fetchone()
  ids=json.loads(row[0]);tid=ids['quality_assurance']
  payload=json.loads(c.execute('select payload from task_checkpoints where task_id=? order by checkpoint_number desc limit 1',(tid,)).fetchone()[0])
  if payload.get('workflow_id')!=wid or payload.get('task_id')!=tid or payload.get('stage')!='quality_assurance':raise ValueError('Invalid QA checkpoint')
  result=json.loads(resolve_ref(payload['artifact']).read_text(encoding='utf-8'))
  if result.get('accepted') is not True:raise ValueError('QA rejected')
  path=resolve_ref(result['manifest']);m=json.loads(path.read_text(encoding='utf-8'))
  if m.get('workflow_id')!=wid or m.get('qa',{}).get('accepted') is not True or m.get('verification',{}).get('passed') is not True:raise ValueError('Invalid manifest')
  return path,m
def choose_angle(c):
 data=cached(c,'analytics') or {};rows=(data.get('videos',{}).get('report',{}).get('rows') or [])
 # YouTube video reports provide estimated minutes watched and views.
 report={r[0]:(r[1],r[2]) for r in rows if len(r)>=3}
 scores={'magnitude':[],'location':[]}
 for r in c.execute("select angle,video_id from jobs where state='published' and video_id is not null"):
  views,minutes=report.get(r['video_id'],(0,0))
  if views>=20:scores[r['angle']].append(minutes/views)
 count=c.execute("select count(*) from jobs where dry=0").fetchone()[0]
 if count%3==2:return 'location' if count%6==2 else 'magnitude'
 valid=[(sum(v)/len(v),k) for k,v in scores.items() if v]
 return max(valid)[1] if valid else ('magnitude' if count%2==0 else 'location')
def select(c,matches,angle):
 used={r[0] for r in c.execute('select event_id from event_reservations')}
 pool=[a for a,b in matches if a['id'] not in used]
 pool.sort(key=lambda a:(-float(a['mag']),a['time'],a['id']))
 chosen=[]
 for a in pool:
  if a['place'] not in [x['place'] for x in chosen]:chosen.append(a)
  if len(chosen)==3:break
 if len(chosen)<3:return []
 if angle=='location':
  chosen.sort(key=lambda a:(a['lat'],a['lon']))
 return [a['id'] for a in chosen]
def reserve(c,ids,angle,dry):
 wid='auto-seismic-'+hashlib.sha256(('|'.join(sorted(ids))).encode()).hexdigest()[:24]
 try:
  c.execute('begin immediate')
  c.execute('insert into jobs(wid,ids,angle,dry,state,created,updated) values(?,?,?,?,?,?,?)',
            (wid,json.dumps(ids),angle,int(dry),'planned',iso(),iso()))
  c.executemany('insert into event_reservations values(?,?)',[(i,wid) for i in ids]);c.commit()
 except BaseException:c.rollback();raise
 return wid
def spec_for(row,channel):
 template=json.loads((ROOT/'youtube-local-production-v6.json').read_text(encoding='utf-8'))
 wid=row['wid'];ids=json.loads(row['ids'])
 template.update(workflow_id=wid,objective='Produce an original, independently cross-checked open-data science comparison.',
                 stages=list(STAGES))
 template['request_payload']={'schema_version':1,'workflow':'youtube_production','content_mode':'autonomous_seismic',
    'topic':'Earth Signals '+', '.join(ids),'event_ids':ids,'angle':row['angle'],'dry_run':bool(row['dry']),
    'channel_id':channel,'editorial_version':2,'target_duration_minutes':3,'output_language':'English'}
 template['stage_specs']={s:{'role_id':'production','title':s.replace('_',' ').title(),
   'instructions':'Produce the verified open-data science comparison locally. No external actions in stages.',
   'required_capabilities':['youtube:production'],'max_retries':2} for s in STAGES}
 return template
def process(c,row,config):
 wid=row['wid'];d=jobdir(wid);spec=d/'workflow.json'
 if not spec.exists():
  with spec.open('x',encoding='utf-8') as f:json.dump(spec_for(row,config['channel_id']),f,indent=2)
 status=workflow_exists(wid)
 if status is None:
  r=hermes('create','--spec',str(spec))
  if r.returncode and workflow_exists(wid) is None:raise RuntimeError('workflow_create_failed')
 status=workflow_exists(wid)
 if status!='completed':
  attempts=row['attempts']+1;setjob(c,wid,state='running',attempts=attempts)
  r=hermes('resume',wid)
  log=d/f'worker-{attempts:03d}.json'
  with log.open('x',encoding='utf-8') as f:f.write(r.stdout)
  status=workflow_exists(wid)
  if status!='completed':
   if attempts>=3:setjob(c,wid,state='held',error='retry_budget_exhausted');incident(c,'workflow_held',wid)
   else:setjob(c,wid,state='retry',error='workflow_incomplete')
   return
 path,m=final_manifest(wid)
 if bool(row['dry'])!=m['dry_run'] or m['channel_id']!=config['channel_id']:raise ValueError('Manifest policy mismatch')
 setjob(c,wid,state='dry_completed' if row['dry'] else 'ready',manifest=str(path),error=None)
def reconcile(c,row,analytics):
 wid=row['wid'];recent=google('recent',playlist=analytics['uploads_playlist'])['videos']
 marker='Hermes reference '+wid
 matches=[v for v in recent if marker in v.get('snippet',{}).get('description','')]
 if len(matches)==1:
  v=matches[0]
  if v.get('snippet',{}).get('channelId')!=analytics['channel_id']:raise ValueError('Channel mismatch')
  path,_=final_manifest(wid)
  finish_publication(c,wid,path,{'video_id':v['id'],'privacy':v.get('status',{}).get('privacyStatus')})
  return
 setjob(c,wid,state='publication_uncertain',error='Manual reconciliation required')
 incident(c,'publication_uncertain',wid)
def publish(c,row,analytics,config):
 wid=row['wid']
 if row['dry']:raise ValueError('Test videos cannot be published')
 if analytics.get('channel_id')!=config['channel_id']:raise ValueError('Channel changed')
 if analytics.get('daily',{}).get('status')!='available':raise ValueError('Analytics unavailable')
 if row['state'] in ('publishing','publication_uncertain'):
  path,m=final_manifest(wid)
  if m.get('dry_run') is not False:raise ValueError('Dry upload recovery forbidden')
  try:
   result=google('publish',manifest=str(path))
   finish_publication(c,wid,path,result)
  except Exception:
   reconcile(c,row,analytics)
  return
 path,m=final_manifest(wid)
 if m['dry_run'] is not False or m['channel_id']!=config['channel_id']:raise ValueError('Publication gate failed')
 if m.get('qa',{}).get('music_verified') is not True or not m.get('music'):
  raise ValueError('Music gate failed')
 dry=c.execute("select count(*) from jobs where dry=1 and state='dry_completed'").fetchone()[0]
 if dry<2 or not cached(c,'editorial_v2_exercised') or m.get('editorial_version')!=2:
  raise ValueError('Repeated validated production runs required')
 for prior in c.execute("select manifest from jobs where state='published' and manifest is not null"):
  old=json.loads(Path(prior['manifest']).read_text(encoding='utf-8'))
  if not old.get('narration') or editorial.similarity(m['narration'],old['narration'])>0.55:
   setjob(c,wid,state='held',error='Originality threshold failed')
   incident(c,'originality_held',wid);return
 since=(now()-timedelta(days=config['publish_interval_days'])).isoformat()
 recent=c.execute("select 1 from jobs where dry=0 and state in ('published','processing','publishing','publication_uncertain','uploaded_private') and updated>? and wid<>? limit 1",(since,wid)).fetchone()
 if recent:return
 # Record intent before the external side effect. Unknown outcomes are reconciled, never blindly retried.
 setjob(c,wid,state='publishing',error=None)
 try:
  result=google('publish',manifest=str(path))
 except Exception:
  setjob(c,wid,state='publication_uncertain',error='Upload outcome unknown');incident(c,'publication_uncertain',wid);return
 finish_publication(c,wid,path,result)
def finish_publication(c,wid,path,result):
 video_id=result['video_id'];privacy=result.get('privacy')
 setjob(c,wid,state='processing' if privacy=='public' else 'uploaded_private',video_id=video_id,error=None if privacy=='public' else 'Not public')
 finish_thumbnail(c,wid,path,video_id)
def finish_thumbnail(c,wid,path,video_id):
 key='thumbnail:'+wid
 state=cached(c,key) or {'attempts':0,'status':'pending'}
 if state['status']=='set' or state['attempts']>=3:return
 state['attempts']+=1;state['status']='attempting';cache(c,key,state)
 try:
  google('thumbnail',manifest=str(path),video_id=video_id)
  state['status']='set'
 except Exception as exc:
  state['status']='failed';incident(c,'thumbnail_failed',wid+' '+type(exc).__name__)
 cache(c,key,state)
def refresh_publications(c):
 for row in c.execute("select wid,manifest,video_id,state from jobs where state in ('processing','published','uploaded_private') and video_id is not null").fetchall():
  try:
   result=google('video_status',manifest=row['manifest'],video_id=row['video_id'])
   status=result.get('status',{});processing=result.get('processing',{})
   upload=status.get('uploadStatus');progress=processing.get('processingStatus');privacy=status.get('privacyStatus')
   cache(c,'publication_status:'+row['wid'],{'at':iso(),'upload':upload,'processing':progress,'privacy':privacy})
   if upload in ('failed','rejected','deleted') or progress=='failed':
    setjob(c,row['wid'],state='publication_failed',error='YouTube processing failed or video rejected')
    incident(c,'publication_failed',row['wid'])
   elif upload=='processed' or progress=='succeeded':
    state='published' if privacy=='public' else 'uploaded_private' if privacy in ('private','unlisted') else None
    if state and state!=row['state']:setjob(c,row['wid'],state=state,error=None if state=='published' else 'Not public')
   elif row['state']=='published' and privacy in ('private','unlisted'):
    setjob(c,row['wid'],state='uploaded_private',error='Not public')
  except Exception as exc:incident(c,'publication_status_unavailable',row['wid']+' '+type(exc).__name__)
def collect(c,config):
 end=now().date();start=end-timedelta(days=90)
 a=google('analytics',start=str(start),end=str(end))
 if a.get('channel_id')!=config['channel_id']:raise ValueError('Authorized channel identity changed')
 a['start']=str(start);a['end']=str(end);cache(c,'analytics',a)
 return a
def run(c,exercise=False):
 config=cfg();analytics=None
 cache(c,'last_tick',{'at':iso(),'pid':os.getpid(),'mode':'exercise' if exercise else 'scheduled'})

 try:analytics=collect(c,config)
 except Exception as exc:incident(c,'analytics_failed',type(exc).__name__)
 if cached(c,'launch_hold') and not exercise:return
 if exercise:
  existing=c.execute('select count(*) from jobs where dry=1').fetchone()[0]
  if existing<2:
   discovery=sources.discover()
   for _ in range(2-existing):
    angle='magnitude' if existing%2==0 else 'location';ids=select(c,discovery['matches'],angle)
    if not ids:break
    reserve(c,ids,angle,True);existing+=1
  rows=c.execute("select * from jobs where dry=1 and state in ('planned','running','retry') order by created").fetchall()
  for row in rows:
   try:process(c,row,config)
   except Exception as exc:setjob(c,row['wid'],state='held',error=type(exc).__name__);incident(c,'exercise_failed',row['wid']+' '+type(exc).__name__)
  return
 if analytics:refresh_publications(c)
 # Normal operation creates fresh work, then advances only this team's bounded queue.
 ready=c.execute("select count(*) from jobs where dry=1 and state='dry_completed'").fetchone()[0]>=2 and bool(cached(c,'editorial_v2_exercised'))
 active=c.execute("select 1 from jobs where dry=0 and state in ('planned','running','retry','ready','processing','publishing','publication_uncertain') limit 1").fetchone()
 if ready and analytics and not active:
  discovery=sources.discover();angle=choose_angle(c);ids=select(c,discovery['matches'],angle)
  if not ids:
   last=cached(c,'archive_checked')
   if not last or now()-datetime.fromisoformat(last['at'])>=timedelta(hours=12):
    archive=sources.discover_archive()
    cache(c,'archive_checked',{'at':iso(),'matches':len(archive['matches'])})
    ids=select(c,archive['matches'],angle)
  if ids:reserve(c,ids,angle,False)
 for row in c.execute("select * from jobs where dry=0 and state in ('planned','running','retry') order by created limit 1").fetchall():
  try:process(c,row,config)
  except Exception as exc:setjob(c,row['wid'],state='held',error=type(exc).__name__);incident(c,'workflow_held',row['wid']+' '+type(exc).__name__)
 if analytics:
  for row in c.execute("select * from jobs where dry=0 and state in ('ready','publishing','publication_uncertain') order by created").fetchall():
   try:publish(c,row,analytics,config)
   except Exception as exc:incident(c,'publication_gate',row['wid']+' '+type(exc).__name__)
 # Thumbnail updates are idempotent and never create another video.
 for row in c.execute("select wid,manifest,video_id from jobs where state in ('published','uploaded_private') and video_id is not null"):
  finish_thumbnail(c,row['wid'],Path(row['manifest']),row['video_id'])
def dashboard(c):
 config=cfg();a=cached(c,'analytics') or {};daily=(a.get('daily',{}).get('report',{}).get('rows') or [])
 target_start=config['target_start'];through=config['watch_hours_target_date']
 target_rows=[r for r in daily if target_start<=r[0]<=through]
 hours=sum(r[2] for r in target_rows)/60 if target_rows else None
 views=sum(r[1] for r in target_rows) if target_rows else None
 revenue=(a.get('revenue',{}).get('report',{}).get('rows') or [])
 rev=revenue[0][0] if revenue and revenue[0] else None
 stats=a.get('statistics',{});esc=lambda x:html.escape(str(x))
 jobs=c.execute('select * from jobs order by created desc').fetchall()
 failures=c.execute('select * from incidents order by id desc limit 30').fetchall()
 rows=''.join('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in (r['wid'],r['angle'],'test' if r['dry'] else 'live',r['state'],r['video_id'] or '—',r['error'] or '—'))+'</tr>' for r in jobs)
 incidents=''.join('<li>'+esc(r['at']+' '+r['kind']+' '+r['detail'])+'</li>' for r in failures)
 data={'updated':iso(),'analytics_as_of':max((r[0] for r in daily),default=None),'watch_hours':hours,'views':views,
       'subscribers':stats.get('subscriberCount'),'estimated_revenue_usd':rev,'actual_revenue':None,
       'completed':sum(r['state'] in ('dry_completed','ready','processing','published','uploaded_private') for r in jobs),
       'published':sum(r['state']=='published' for r in jobs),'failures':c.execute('select count(*) from incidents').fetchone()[0]}
 cache(c,'dashboard',data)
 page='''<!doctype html><meta charset="utf-8"><title>Hermes YouTube operations</title>
 <style>body{font:16px system-ui;max-width:1100px;margin:3em auto;background:#111b29;color:#e6edf5}td,th{padding:.5em;border-bottom:1px solid #41516a;text-align:left}table{border-collapse:collapse}code{color:#7de0d7}</style>
 <h1>Hermes YouTube operations</h1>'''
 page+='<p>Updated '+esc(data['updated'])+' · Analytics through '+esc(data['analytics_as_of'] or 'unavailable')+'</p>'
 page+='<h2>Targets</h2><p>Watch hours since '+esc(target_start)+' through '+esc(through)+': '+esc(round(hours,2) if hours is not None else 'unavailable')+' / 5,000</p>'
 page+='<p>Views in target period '+esc(views if views is not None else 'unavailable')+' · Subscribers '+esc(stats.get('subscriberCount','unavailable'))+'</p>'
 page+='<p>Estimated revenue USD over analytics window '+esc(rev if rev is not None else 'unavailable')+' · Actual settled revenue unavailable from this API</p>'
 page+='<p>Watch time is Analytics estimated watch time and does not establish valid public monetization hours. Monetization preparation target '+esc(config['monetization_prep_date'])+'. Verify eligibility and policy in YouTube Studio.</p>'
 page+='<h2>Production</h2><p>Completed '+esc(data['completed'])+' · Published '+esc(data['published'])+'</p><table><tr><th>Workflow</th><th>Angle</th><th>Mode</th><th>Status</th><th>Video ID</th><th>Error</th></tr>'+rows+'</table><h2>Incidents</h2><ul>'+incidents+'</ul>'
 tmp=BASE/'dashboard.new.html';tmp.write_text(page,encoding='utf-8');os.replace(tmp,BASE/'dashboard.html')
 return data
def main():
 ap=argparse.ArgumentParser();g=ap.add_mutually_exclusive_group(required=True)
 for flag in ('tick','exercise','report'):g.add_argument('--'+flag,action='store_true')
 args=ap.parse_args()
 with exclusive(),closing(db()) as c:
  try:
   if args.exercise:run(c,True)
   elif not args.report:
    from hermes_daily_distribution import tick
    tick(c)
  except Exception as exc:incident(c,'loop_failed',type(exc).__name__)
  result=dashboard(c)
  print(json.dumps(result))
  return 1 if not args.report and c.execute("select 1 from incidents where at>? and kind in ('loop_failed','analytics_failed','workflow_held','publication_gate') limit 1",
            ((now()-timedelta(minutes=5)).isoformat(),)).fetchone() else 0
if __name__=='__main__':raise SystemExit(main())
