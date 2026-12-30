from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
root=Path(__file__).resolve().parent;changes={}
def rep(s,a,b):
 if s.count(a)!=1:raise RuntimeError('Unexpected anchor '+a[:80])
 return s.replace(a,b)
def edit(name,fn):
 p=root/name;raw=p.read_bytes();s=fn(raw.decode());compile(s,str(p),'exec');changes[p]=(raw,s)
def loop(s):
 s=rep(s," p=subprocess.run([str(exe),'-B',str(ROOT/'youtube_autonomy_google.py')],input=json.dumps(dict(operation=op,**kw)),",
       " p=subprocess.run([str(exe),'-B',str(ROOT/'youtube_autonomy_google.py')],input=json.dumps(dict(operation=op,**kw)),")
 s=rep(s,"    capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=1800)",
       "    capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=1800,\n    creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)")
 s=rep(s," return subprocess.run([sys.executable,'-B','-m','master','workflow',*args],cwd=ROOT,env=env,",
       " python=str(ROOT/'.venv/Scripts/python.exe') if os.name=='nt' else sys.executable\n return subprocess.run([python,'-B','-m','master','workflow',*args],cwd=ROOT,env=env,\n        creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0,")
 s=rep(s,"  v=matches[0];state='published' if v.get('status',{}).get('privacyStatus')=='public' else 'uploaded_private'\n  setjob(c,wid,state=state,video_id=v['id'],error=None);return",
       """  v=matches[0]
  if v.get('snippet',{}).get('channelId')!=analytics['channel_id']:raise ValueError('Channel mismatch')
  path,_=final_manifest(wid)
  finish_publication(c,wid,path,{'video_id':v['id'],'privacy':v.get('status',{}).get('privacyStatus')})
  return""")
 s=rep(s," try:google('thumbnail',manifest=str(path),video_id=video_id)\n except Exception as exc:incident(c,'thumbnail_failed',wid+' '+type(exc).__name__)",
       """ finish_thumbnail(c,wid,path,video_id)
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
 cache(c,key,state)""")
 s=rep(s,"def dashboard(c):",""" # Thumbnail updates are idempotent and never create another video.
 for row in c.execute("select wid,manifest,video_id from jobs where state in ('published','uploaded_private') and video_id is not null"):
  finish_thumbnail(c,row['wid'],Path(row['manifest']),row['video_id'])
def dashboard(c):""")
 s=rep(s," c.execute('insert into incidents(at,kind,detail) values(?,?,?)',(iso(),kind,str(detail)[:400]));c.commit()",
       """ detail=str(detail)[:400]
 recent=c.execute('select 1 from incidents where kind=? and detail=? and at>? limit 1',
                  (kind,detail,(now()-timedelta(hours=1)).isoformat())).fetchone()
 if recent:return
 at=iso()
 c.execute('insert into incidents(at,kind,detail) values(?,?,?)',(at,kind,detail));c.commit()
 with (BASE/'failure-alerts.jsonl').open('a',encoding='utf-8') as f:
  f.write(json.dumps({'at':at,'kind':kind,'detail':detail})+'\\n')""")
 s=rep(s,"'published':sum(r['state']=='published' for r in jobs),'failures':len(failures)",
       "'published':sum(r['state']=='published' for r in jobs),'failures':c.execute('select count(*) from incidents').fetchone()[0]")
 s=rep(s,"  result=dashboard(c)\n  print(json.dumps(result))",
       """  result=dashboard(c)
  print(json.dumps(result))
  return 1 if not args.report and c.execute("select 1 from incidents where at>? and kind in ('loop_failed','analytics_failed','workflow_held','publication_gate') limit 1",
            ((now()-timedelta(minutes=5)).isoformat(),)).fetchone() else 0""")
 return rep(s,"if __name__=='__main__':main()","if __name__=='__main__':raise SystemExit(main())")
def bridge(s):
 s=rep(s,"  channels=data.channels().list(part='id',mine=True).execute().get('items',[])",
       """  if m.get('editorial_version')!=2 or m.get('qa',{}).get('full_decode') is not True:
   raise RuntimeError('publication_gate_failed')
  channels=data.channels().list(part='id',mine=True).execute().get('items',[])""")
 return rep(s,"  if len(video)!=1 or video[0]['snippet']['channelId']!=m['channel_id']:raise RuntimeError('video_owner_mismatch')",
            """  if (len(video)!=1 or video[0]['snippet']['channelId']!=m['channel_id'] or
      ('Hermes reference '+m['workflow_id']) not in video[0]['snippet'].get('description','')):
   raise RuntimeError('video_owner_mismatch')""")
edit('youtube_autonomous_team.py',loop)
edit('youtube_autonomy_google.py',bridge)
d=root/'backups'/('youtube-finalize-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
manifest=[]
for i,(p,(raw,s)) in enumerate(changes.items()):
 b=d/(str(i)+'-'+p.name);b.write_bytes(raw);h=hashlib.sha256(raw).hexdigest()
 if hashlib.sha256(b.read_bytes()).hexdigest()!=h:raise RuntimeError('Backup mismatch')
 manifest.append({'source':str(p),'backup':str(b),'sha256':h})
(d/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
for p,(_,s) in changes.items():p.write_bytes(s.encode())
print('Verified backup',d)
