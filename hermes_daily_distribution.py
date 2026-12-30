"""Daily production and distribution coordinator for the existing Hermes team."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import ctypes, hashlib, html, json, os, shutil, sqlite3, subprocess
import youtube_autonomous_team as loop
import hermes_platform_adapters as platforms
import hermes_credentials as credentials
from integrations import youtube_background_music as music
from integrations import youtube_local_render as media
from integrations import youtube_seismic_art as art
from integrations import hermes_media_resources as usage

BASE=loop.ROOT/'state'/'content-distribution'
TARGET_LONG=3
TARGET_SHORT=5

def connect():
    BASE.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(BASE/'distribution.db',timeout=30);c.row_factory=sqlite3.Row
    c.execute('pragma journal_mode=WAL');c.execute('pragma foreign_keys=ON')
    c.executescript("""
    create table if not exists content(
      id text primary key, parent text, format text not null, sha text unique,
      manifest text, state text not null, created text not null, updated text not null,
      attempts integer not null default 0, error text, scene integer, completed_at text,
      unique(parent,scene));
    create table if not exists publications(
      content_id text not null references content(id), platform text not null, account text not null,
      sha text not null, state text not null, progress integer not null default 0,
      post_id text, url text, retries integer not null default 0, error text,
      scheduled text, published text, details text not null default '{}',
      primary key(content_id,platform,account), unique(platform,account,sha));
    create table if not exists reports(day text primary key, data text not null);
    create table if not exists variants(content_id text not null references content(id),
      platform text not null, metadata text not null, compatible integer not null,
      primary key(content_id,platform));
    """)
    return c

def local_day(value=None):
    if value is None:return datetime.now().astimezone().date().isoformat()
    return datetime.fromisoformat(value).astimezone().date().isoformat()

def windows_cpu_percent():
    """Read the total Windows CPU counter across processor groups."""
    import time
    try:
        pdh=ctypes.WinDLL('pdh')
        handle=ctypes.c_void_p
        pdh.PdhOpenQueryW.argtypes=[ctypes.c_wchar_p,ctypes.c_size_t,ctypes.POINTER(handle)]
        pdh.PdhAddEnglishCounterW.argtypes=[handle,ctypes.c_wchar_p,ctypes.c_size_t,ctypes.POINTER(handle)]
        pdh.PdhCollectQueryData.argtypes=[handle]
        pdh.PdhCloseQuery.argtypes=[handle]
        class ValueUnion(ctypes.Union):
            _fields_=[('doubleValue',ctypes.c_double),('longValue',ctypes.c_long),
                      ('largeValue',ctypes.c_longlong),('stringValue',ctypes.c_void_p)]
        class CounterValue(ctypes.Structure):
            _fields_=[('status',ctypes.c_ulong),('value',ValueUnion)]
        pdh.PdhGetFormattedCounterValue.argtypes=[handle,ctypes.c_ulong,ctypes.c_void_p,ctypes.POINTER(CounterValue)]
        query=handle();counter=handle()
        if pdh.PdhOpenQueryW(None,0,ctypes.byref(query)):return None
        try:
            if pdh.PdhAddEnglishCounterW(query,r'\Processor Information(_Total)\% Processor Time',0,ctypes.byref(counter)):return None
            if pdh.PdhCollectQueryData(query):return None
            time.sleep(1)
            if pdh.PdhCollectQueryData(query):return None
            value=CounterValue()
            if pdh.PdhGetFormattedCounterValue(counter,0x200,None,ctypes.byref(value)) or value.status not in (0,1):
                return None
            return round(value.value.doubleValue,1) if 0<=value.value.doubleValue<=100 else None
        finally:pdh.PdhCloseQuery(query)
    except (OSError,AttributeError,ValueError):
        return None

def resources():
    disk=shutil.disk_usage(loop.ROOT).free
    available=None;cpu=None;gpu=None
    if os.name=='nt':
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[
                (n,ctypes.c_ulonglong) for n in ('totalPhys','availPhys','totalPage','availPage',
                                                'totalVirtual','availVirtual','availExtended')]
        m=MEMORYSTATUSEX();m.length=ctypes.sizeof(m)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):available=m.availPhys
        if available is not None and available<256*1024**2:
            return {'disk_free_bytes':disk,'memory_available_bytes':available,'cpu_percent':None,
                    'gpu':None,'pause_reason':'available memory below 1 GiB','renderer':'CPU'}
        class FILETIME(ctypes.Structure):
            _fields_=[('lo',ctypes.c_ulong),('hi',ctypes.c_ulong)]
        def times():
            a,b,k,u=FILETIME(),FILETIME(),FILETIME(),FILETIME()
            if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(a),ctypes.byref(b),ctypes.byref(k),ctypes.byref(u)):
                return None
            n=lambda x:(x.hi<<32)|x.lo
            return n(a),n(k)+n(u)
        import time
        cpu=windows_cpu_percent()
        for _ in range(3):
            if cpu is not None:break
            x=times();time.sleep(1);y=times()
            if x and y and y[1]>x[1]:
                sample=100*(1-(y[0]-x[0])/(y[1]-x[1]))
                if 0<=sample<=100:
                    cpu=round(sample,1);break
    smi=shutil.which('nvidia-smi')
    if smi:
        try:
            p=subprocess.run([smi,'--query-gpu=name,memory.free','--format=csv,noheader,nounits'],
                capture_output=True,text=True,timeout=5,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            if p.returncode==0:gpu=p.stdout.strip()[:300]
        except (OSError,subprocess.TimeoutExpired):pass
    # Leave room for Windows and a single CPU render on the 4 GiB-class host.
    reason=('disk below 5 GiB' if disk<5*1024**3 else
            'available memory below 1 GiB' if available is not None and available<1024**3 else
            'Windows CPU measurement unavailable' if os.name=='nt' and cpu is None else
            'Windows memory measurement unavailable' if os.name=='nt' and available is None else
            'CPU above 85 percent' if cpu is not None and cpu>85 else None)
    return {'disk_free_bytes':disk,'memory_available_bytes':available,'cpu_percent':cpu,
            'gpu':gpu,'pause_reason':reason,'renderer':'CPU'}

def plan_counts(long_count,short_count,pending_long=0,pending_short=0):
    return {'longform':max(0,TARGET_LONG-long_count-pending_long),
            'shorts':max(0,TARGET_SHORT-short_count-pending_short)}

def add_publication(c,cid,platform,account,sha,state='disabled',**fields):
    c.execute("""insert or ignore into publications(content_id,platform,account,sha,state,scheduled)
                 values(?,?,?,?,?,?)""",(cid,platform,account,sha,state,fields.get('scheduled')))
    c.commit()

def prepare_variants(c,cid,m,format_name):
    tags=['EarthScience','Earthquakes','Seismology']
    for platform in ('youtube','instagram','facebook','tiktok','x','linkedin'):
        compatible=platform not in ('instagram','facebook','tiktok') or format_name=='shorts'
        data=platforms.metadata(platform,m['title'],m['description'],tags)
        data.update({'format':format_name,'caption_file':m.get('caption_file'),
                     'cover':m.get('thumbnail'),'requires_authorization':platform!='youtube'})
        c.execute("insert or replace into variants values(?,?,?,?)",(cid,platform,json.dumps(data),int(compatible)))
    c.commit()

def register_long(c,row):
    path,m=loop.final_manifest(row['wid'])
    vid=path.parent/m['video']['name']
    if music.sha256(vid)!=m['video']['sha256']:raise ValueError('Long-form hash mismatch')
    cid=row['wid'];state='completed'
    completed=datetime.fromtimestamp(path.stat().st_mtime,timezone.utc).isoformat()
    c.execute("""insert into content(id,format,sha,manifest,state,created,updated,completed_at) values(?,'longform',?,?,?,?,?,?)
        on conflict(id) do update set state=excluded.state,updated=excluded.updated""",
        (cid,m['video']['sha256'],str(path),state,row['created'],loop.iso(),completed))
    c.commit()
    prepare_variants(c,cid,m,'longform')
    account=m['channel_id']
    add_publication(c,cid,'youtube',account,m['video']['sha256'],
                    'published' if row['state']=='published' else 'pending')
    state={'published':'published','processing':'processing','uploaded_private':'held','ready':'pending'}[row['state']]
    vid=row['video_id']
    c.execute("""update publications set state=?,post_id=?,url=?,progress=?,error=?
                 where content_id=? and platform='youtube' and account=?""",
              (state,vid,'https://www.youtube.com/watch?v='+vid if vid else None,
               100 if vid else 0,'Not public' if state=='held' else None,cid,account));c.commit()
    return cid,m,path

def enqueue_shorts(c,cid,m,path):
    if not m.get('qa',{}).get('music_verified') or m.get('dry_run') is not False:return
    video=path.parent/m['video']['name'];music.verified_record(video)
    for scene in (1,2,3):
        clip=video.parent/f'clip-{scene:03d}.mp4'
        if not clip.is_file():continue
        sid='auto-seismic-'+hashlib.sha256((cid+':scene:'+str(scene)).encode()).hexdigest()[:24]
        c.execute("""insert or ignore into content(id,parent,format,state,created,updated,scene)
                     values(?,?,'shorts','queued',?,?,?)""",(sid,cid,loop.iso(),loop.iso(),scene))
    c.commit()

def render_short(c,row,channel,dry=False,heartbeat=None):
    import time
    folder=BASE/'shorts'/row['id'];folder.mkdir(parents=True,exist_ok=True)
    metrics=folder/'media-resources.jsonl';start=time.monotonic();ok=False
    try:
        with usage.metrics_scope(metrics):
            result=_render_short(c,row,channel,dry,heartbeat);ok=True
            return result
    finally:
        usage.record({'at_unix':time.time(),'kind':'short_workflow','success':ok,
                      'seconds':round(time.monotonic()-start,3),'memory':usage.memory()},metrics)

def _render_short(c,row,channel,dry=False,heartbeat=None):
    parent=c.execute('select * from content where id=?',(row['parent'],)).fetchone()
    if not parent or not parent['manifest']:raise ValueError('Missing parent')
    manifest=Path(parent['manifest']);m=json.loads(manifest.read_text(encoding='utf-8'))
    if m.get('dry_run') is not False or m.get('qa',{}).get('music_verified') is not True:
        raise ValueError('Parent not qualified')
    video=manifest.parent/m['video']['name'];music.verified_record(video)
    scene=row['scene'];source=video.parent/f'clip-{scene:03d}.mp4'
    if not source.is_file() or not (video.parent/'narration.mp4').is_file():
        raise ValueError('Original narration stem unavailable')
    ffmpeg=media.executable('ffmpeg');ffprobe=media._find_ffprobe()
    info=json.loads(media.run([ffprobe,'-v','error','-show_entries','format=duration','-of','json',str(source)],heartbeat=heartbeat).stdout)
    duration=float(info['format']['duration'])
    if not 15<=duration<=60:raise ValueError('Scene duration outside Shorts bounds')
    attempt=row['attempts']+1
    folder=BASE/'shorts'/row['id']/f'attempt-{attempt:03d}';folder.mkdir(parents=True,exist_ok=False)
    text=m['narration'][scene]
    title=(m['title']+' | Event '+str(scene))[:100]
    cues=media.captions(text,0,max(1,duration-.4))
    (folder/'caption.srt').write_text(''.join(f'{i}\n{media.timestamp(a)} --> {media.timestamp(b)}\n{t}\n\n'
         for i,(a,b,t) in enumerate(cues,1)),encoding='utf-8')
    (folder/'header.png').write_bytes(art.thumbnail(title))
    raw=folder/'narration.mp4'
    filters=("[0:v]scale=1080:608,pad=1080:1920:0:590:color=0x0b1728[base];"
             "[1:v]scale=1000:562[head];[base][head]overlay=40:20,"
             "subtitles=caption.srt:force_style='FontName=Arial,FontSize=15,Alignment=2,MarginV=35'[v]")
    cmd=[ffmpeg,'-hide_banner','-v','error','-nostdin','-n','-i',str(source),'-loop','1','-i',str(folder/'header.png'),
         '-filter_complex',filters,'-map','[v]','-map','0:a:0','-t',str(duration),
         '-c:v','libx264','-preset','ultrafast','-crf','27','-threads','2','-pix_fmt','yuv420p',
         '-r','24','-c:a','copy',str(raw)]
    # The subtitle filter reads its local file relative to the subprocess working directory.
    media.run(cmd,heartbeat=heartbeat,cwd=folder)
    final=folder/'finished.mp4'
    rec=music.mix(raw,final,duration,row['id'],title,'shorts',ffmpeg,heartbeat)
    media.run([ffmpeg,'-v','error','-xerror','-nostdin','-i',str(final),'-map','0:v:0','-map','0:a:0','-f','null','-'],heartbeat=heartbeat)
    probe=json.loads(media.run([ffprobe,'-v','error','-show_streams','-show_format','-of','json',str(final)],heartbeat=heartbeat).stdout)
    v=next(s for s in probe['streams'] if s['codec_type']=='video')
    if (v.get('width'),v.get('height'),v.get('codec_name'))!=(1080,1920,'h264'):
        raise ValueError('Short video QA failed')
    thumb=folder/'cover.png'
    media.run([ffmpeg,'-hide_banner','-v','error','-nostdin','-n','-i',str(final),
               '-frames:v','1',str(thumb)],heartbeat=heartbeat)
    ref=lambda p:{'name':p.relative_to(loop.BASE).as_posix(),'sha256':music.sha256(p)}
    # Publication bridge requires the manifest inside the existing YouTube state tree.
    # Copy the immutable bundle there before making it eligible for publication.
    dest=loop.BASE/'distribution-shorts'/row['id']/f'attempt-{attempt:03d}'
    dest.mkdir(parents=True,exist_ok=False)
    for f in (final,Path(str(final)+'.music.json'),final.with_suffix('.score.wav'),
              final.with_suffix('.ducked.wav'),thumb,folder/'caption.srt'):
        shutil.copy2(f,dest/f.name)
    final=dest/'finished.mp4';thumb=dest/'cover.png'
    result={'workflow_id':row['id'],'channel_id':channel,'dry_run':dry,'editorial_version':2,
      'title':title,'description':m['description'],'narration':[text],
      'qa':{'accepted':True,'full_decode':True,'music_verified':True,'duration_seconds':duration},
      'verification':{'passed':True,'parent_workflow':row['parent'],'event_ids':m['verification']['event_ids']},
      'video':{'name':final.relative_to(dest).as_posix(),'sha256':music.sha256(final)},
      'music':ref(Path(str(final)+'.music.json')),'thumbnail':ref(thumb),
      'caption_file':ref(dest/'caption.srt')}
    path=dest/'publication.json'
    with path.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2,allow_nan=False)
    c.execute("update content set sha=?,manifest=?,state='completed',updated=?,completed_at=?,error=null where id=?",
              (music.sha256(final),str(path),loop.iso(),loop.iso(),row['id']));c.commit()
    prepare_variants(c,row['id'],result,'shorts')
    if not dry:add_publication(c,row['id'],'youtube',channel,music.sha256(final),'pending')
    return path

def recover_short(c,row,channel):
    """Recover a completed bundle if the worker stopped before its DB commit."""
    for attempt in range(1,row['attempts']+1):
        path=loop.BASE/'distribution-shorts'/row['id']/f'attempt-{attempt:03d}'/'publication.json'
        if not path.is_file():continue
        m=json.loads(path.read_text(encoding='utf-8'))
        video=path.parent/m['video']['name']
        if (m.get('workflow_id')!=row['id'] or m.get('dry_run') is not False or
            m.get('channel_id')!=channel or m.get('qa',{}).get('accepted') is not True or
            music.sha256(video)!=m['video']['sha256']):
            raise ValueError('Invalid recovered short')
        music.verified_record(video)
        c.execute("update content set state='completed',sha=?,manifest=?,completed_at=?,updated=?,error=null where id=?",
                  (m['video']['sha256'],str(path),loop.iso(),loop.iso(),row['id']));c.commit()
        add_publication(c,row['id'],'youtube',channel,m['video']['sha256'],'pending')
        prepare_variants(c,row['id'],m,'shorts')
        return True
    return False

def sync_publication_times(c,analytics):
    if not analytics:return
    videos=loop.google('recent',playlist=analytics['uploads_playlist'])['videos']
    by_id={v['id']:v for v in videos if v.get('snippet',{}).get('channelId')==analytics['channel_id']}
    for r in c.execute("select content_id,account,post_id from publications where platform='youtube' and post_id is not null").fetchall():
        v=by_id.get(r['post_id'])
        if (v and v.get('status',{}).get('privacyStatus')=='public' and
            ('Hermes reference '+r['content_id']) in v.get('snippet',{}).get('description','')):
            stamp=v['snippet'].get('publishedAt')
            if stamp:
                c.execute("update publications set published=? where content_id=? and platform='youtube' and account=?",
                          (stamp,r['content_id'],r['account']))
    c.commit()

def sync_legacy_states(legacy,dist,channel):
    """Mirror the existing YouTube worker's durable states after each tick."""
    states={'ready':'pending','publishing':'uploading','publication_uncertain':'uncertain','held':'rejected',
            'processing':'processing','published':'published','uploaded_private':'held',
            'publication_failed':'failed'}
    for r in legacy.execute("select wid,state,video_id,error from jobs where dry=0").fetchall():
        if r['state'] not in states:continue
        vid=r['video_id']
        dist.execute("""update publications set state=?,post_id=?,url=?,progress=?,error=?
            where content_id=? and platform='youtube' and account=?""",
            (states[r['state']],vid,'https://www.youtube.com/watch?v='+vid if vid else None,
             100 if vid else 0,r['error'],r['wid'],channel))
    dist.commit()

def prepare_platform_asset(platform,content):
    """Create a verified, immutable 48 kHz export for authorized Meta uploads."""
    if platform not in ('instagram','facebook','linkedin'):raise platforms.Blocked('Unsupported export')
    source=Path(content['video']);source_hash=music.sha256(source)
    ffprobe=media._find_ffprobe()
    probe=lambda p:json.loads(media.run([ffprobe,'-v','error','-show_streams','-show_format','-of','json',str(p)]).stdout)
    info=probe(source)
    v=next(s for s in info['streams'] if s['codec_type']=='video')
    duration=float(info['format']['duration'])
    if v.get('codec_name')!='h264' or source.stat().st_size>500_000_000:
        raise platforms.Blocked('Unsupported codec or file size')
    if platform in ('instagram','facebook'):
        from fractions import Fraction
        fps=float(Fraction(v.get('avg_frame_rate','0/1')))
        if (v.get('width'),v.get('height'))!=(1080,1920) or not 3<=duration<=90 or not 24<=fps<=60:
            raise platforms.Blocked('Meta video geometry, duration or frame rate unsupported')
    elif not 3<=duration<=1800:
        raise platforms.Blocked('LinkedIn duration unsupported')
    root=BASE/'exports'/source_hash/platform
    root.mkdir(parents=True,exist_ok=True)
    for record in sorted(root.glob('attempt-*/export.json')):
        data=json.loads(record.read_text(encoding='utf-8'));out=record.parent/'video.mp4'
        if data.get('source_sha256')==source_hash and out.is_file() and music.sha256(out)==data.get('sha256'):
            return dict(content,video=str(out))
    # Preserve partial exports on interruption. Never overwrite a prior attempt.
    attempt=1
    while (root/f'attempt-{attempt:03d}').exists():attempt+=1
    folder=root/f'attempt-{attempt:03d}';folder.mkdir()
    out=folder/'video.mp4';ffmpeg=media.executable('ffmpeg')
    media.run([ffmpeg,'-v','error','-nostdin','-n','-i',str(source),'-map','0:v:0','-map','0:a:0',
               '-c:v','copy','-c:a','aac','-ar','48000','-ac','2','-b:a','160k','-movflags','+faststart',str(out)])
    audio=next(s for s in probe(out)['streams'] if s['codec_type']=='audio')
    if audio.get('codec_name')!='aac' or audio.get('sample_rate')!='48000' or audio.get('channels')!=2:
        raise platforms.Blocked('Export audio format failed')
    qa=music.audio_qa(out,ffmpeg,duration)
    if qa.get('accepted') is not True or qa.get('full_decode') is not True:
        raise platforms.Blocked('Export audio QA failed')
    with (folder/'export.json').open('x',encoding='utf-8') as f:
        json.dump({'source_sha256':source_hash,'sha256':music.sha256(out),'audio_qa':qa,
                   'license_source':str(source)+'.music.json','platform':platform},f,indent=2)
    return dict(content,video=str(out))

def run_platform_adapters(c,authorization_path,alerts):
    """Advance explicitly authorized non-YouTube accounts by one safe API step."""
    if not authorization_path.is_file():return
    config=json.loads(authorization_path.read_text(encoding='utf-8'))
    for entry in config.get('accounts',[]):
        try:
            g=platforms.Grant(**entry)
        except (TypeError,ValueError):
            loop.incident(alerts,'adapter_configuration','Invalid account entry');continue
        if not g.enabled:continue
        scheduled=None
        if g.not_before:
            try:
                scheduled=datetime.fromisoformat(g.not_before.replace('Z','+00:00'))
                if scheduled.tzinfo is None:raise ValueError('Timezone required')
            except (ValueError,TypeError):
                loop.incident(alerts,'adapter_configuration',g.platform+' invalid schedule');continue
        for row in c.execute("""select v.*,a.metadata from content v join variants a on a.content_id=v.id
             where a.platform=? and a.compatible=1 and v.state='completed' and v.manifest is not null
             order by v.created""",(g.platform,)).fetchall():
            try:
                path=Path(row['manifest']).resolve(strict=True);path.relative_to(loop.BASE.resolve())
                m=json.loads(path.read_text(encoding='utf-8'))
                video=(path.parent/m['video']['name']).resolve(strict=True);video.relative_to(loop.BASE.resolve())
                if music.sha256(video)!=row['sha']:raise platforms.Blocked('Video hash changed')
                music.verified_record(video)
                content={'id':row['id'],'title':m['title'],'description':m['description'],
                    'video':str(video),'duration':m.get('qa',{}).get('duration_seconds',0),
                    'dry_run':m.get('dry_run'),'qa_passed':m.get('qa',{}).get('accepted'),
                    'tags':['EarthScience','Earthquakes','Seismology']}
                platforms.authorize(g,content)
            except platforms.Blocked:
                continue
            except Exception as exc:
                loop.incident(alerts,'adapter_validation',g.platform+' '+type(exc).__name__);continue
            add_publication(c,row['id'],g.platform,g.account,row['sha'],'pending',
                            scheduled=scheduled.isoformat() if scheduled else None)
            p=c.execute("select * from publications where content_id=? and platform=? and account=?",
                        (row['id'],g.platform,g.account)).fetchone()
            if p is None:
                loop.incident(alerts,'adapter_duplicate',g.platform+' '+row['id']);continue
            if p['state'] in ('published','uncertain','held','disabled'):continue
            if scheduled and loop.now()<scheduled:continue
            cap={'instagram':100,'facebook':30}.get(g.platform)
            if cap and p['state']=='pending':
                recent=c.execute("""select count(*) from publications where platform=? and account=?
                    and state='published' and published>?""",
                    (g.platform,g.account,(loop.now()-timedelta(days=1)).isoformat())).fetchone()[0]
                if recent>=cap:continue
            detail=json.loads(p['details']);now=loop.now()
            if detail.get('next_at') and datetime.fromisoformat(detail['next_at'])>now:continue
            state=detail.get('adapter',{'phase':'identity'})
            if state.get('inflight'):
                c.execute("update publications set state='uncertain',error='Interrupted mutation requires reconciliation' where content_id=? and platform=? and account=?",
                          (row['id'],g.platform,g.account));c.commit()
                loop.incident(alerts,'adapter_uncertain',g.platform+' '+row['id']);continue
            def save(s):
                detail['adapter']=s
                c.execute("update publications set details=?,state='working' where content_id=? and platform=? and account=?",
                          (json.dumps(detail),row['id'],g.platform,g.account));c.commit()
            try:
                try:token=credentials.read(g.platform,g.account)
                except RuntimeError:raise platforms.Blocked('Authorized credential unavailable')
                content=prepare_platform_asset(g.platform,content)
                adapter=platforms.Adapter(g,content,platforms.HTTP(token),save)
                result=adapter.step(state)
                if result['phase']=='published':
                    c.execute("""update publications set state='published',post_id=?,url=?,progress=100,
                      published=?,error=null where content_id=? and platform=? and account=?""",
                      (result['post_id'],result['url'],result.get('published_at'),row['id'],g.platform,g.account));c.commit()
                else:
                    detail['next_at']=(now+timedelta(seconds=30)).isoformat();save(result)
            except platforms.Retry as exc:
                detail['next_at']=(now+timedelta(seconds=exc.seconds)).isoformat()
                c.execute("update publications set details=?,retries=retries+1,error='Retry scheduled' where content_id=? and platform=? and account=?",
                          (json.dumps(detail),row['id'],g.platform,g.account));c.commit()
                if p['retries']>=4:
                    c.execute("update publications set state='held',error='Retry budget exhausted' where content_id=? and platform=? and account=?",
                              (row['id'],g.platform,g.account));c.commit()
                    loop.incident(alerts,'adapter_held',g.platform+' '+row['id'])
            except platforms.Uncertain:
                c.execute("update publications set state='uncertain',error='Mutation outcome unknown' where content_id=? and platform=? and account=?",
                          (row['id'],g.platform,g.account));c.commit()
                loop.incident(alerts,'adapter_uncertain',g.platform+' '+row['id'])
            except platforms.Blocked as exc:
                c.execute("update publications set state='held',error=? where content_id=? and platform=? and account=?",
                          (str(exc),row['id'],g.platform,g.account));c.commit()
                loop.incident(alerts,'adapter_held',g.platform+' '+row['id'])
            except Exception as exc:
                c.execute("update publications set state='uncertain',error=? where content_id=? and platform=? and account=?",
                          (type(exc).__name__,row['id'],g.platform,g.account));c.commit()
                loop.incident(alerts,'adapter_uncertain',g.platform+' '+row['id'])
            # One request per account per tick limits bursts and preserves ordering.
            break

def publication_window(legacy,dist,channel,days):
    """One shared cadence across formats. Uncertain uploads block new ones."""
    if legacy.execute("select 1 from jobs where dry=0 and state in ('publishing','publication_uncertain','processing','uploaded_private') limit 1").fetchone():
        return False,None
    if dist.execute("select 1 from publications where platform='youtube' and account=? and state in ('uploading','uncertain','processing','held') limit 1",(channel,)).fetchone():
        return False,None
    times=[(r['updated'],'longform') for r in legacy.execute("select updated from jobs where dry=0 and state='published'")]
    times += [(r['published'] or r['scheduled'],'shorts') for r in dist.execute("""select p.published,p.scheduled
        from publications p join content v on v.id=p.content_id
        where p.platform='youtube' and p.account=? and v.format='shorts' and p.state='published'""",(channel,))]
    times=[t for t in times if t[0]]
    if not times:return True,None
    stamp,fmt=max(times,key=lambda x:datetime.fromisoformat(x[0].replace('Z','+00:00')))
    return loop.now()-datetime.fromisoformat(stamp.replace('Z','+00:00'))>=timedelta(days=days),fmt

def publish_shorts(c, channel, analytics, interval_days, alerts, allow_new=False):
    if not analytics or analytics.get('channel_id')!=channel or analytics.get('daily',{}).get('status')!='available':
        return
    for r in c.execute("""select p.*,v.manifest from publications p join content v on v.id=p.content_id
        where p.platform='youtube' and p.account=? and v.format='shorts'
        and p.state in ('uploading','uncertain','processing')""",(channel,)).fetchall():
        try:
            if r['state']=='processing':
                s=loop.google('video_status',manifest=r['manifest'],video_id=r['post_id'])
                st=s.get('status',{});pr=s.get('processing',{})
                if st.get('uploadStatus') in ('failed','rejected','deleted') or pr.get('processingStatus')=='failed':
                    state='failed'
                elif st.get('privacyStatus')=='public' and (st.get('uploadStatus')=='processed' or pr.get('processingStatus')=='succeeded'):
                    state='published'
                elif st.get('privacyStatus') in ('private','unlisted') and pr.get('processingStatus')=='succeeded':
                    state='held'
                else:continue
                c.execute("update publications set state=? where content_id=? and platform='youtube' and account=?",
                          (state,r['content_id'],channel));c.commit()
                if state=='published':loop.finish_thumbnail(alerts,r['content_id'],Path(r['manifest']),r['post_id'])
            else:
                if r['retries']>=3:
                    c.execute("update publications set state='held',error='Retry budget exhausted' where content_id=? and platform='youtube' and account=?",
                              (r['content_id'],channel));c.commit();continue
                c.execute("update publications set state='uploading',retries=retries+1 where content_id=? and platform='youtube' and account=?",
                          (r['content_id'],channel));c.commit()
                result=loop.google('publish',manifest=r['manifest'])
                vid=result['video_id']
                c.execute("""update publications set state='processing',post_id=?,url=?,progress=100,error=null
                    where content_id=? and platform='youtube' and account=?""",
                    (vid,'https://www.youtube.com/watch?v='+vid,r['content_id'],channel));c.commit()
        except Exception as exc:
            c.execute("update publications set state='uncertain',error=? where content_id=? and platform='youtube' and account=?",
                      (type(exc).__name__,r['content_id'],channel));c.commit()
            loop.incident(alerts,'short_publication_uncertain',r['content_id'])
    if not allow_new:return
    # At most one upload in flight.
    busy=c.execute("""select 1 from publications p join content v on v.id=p.content_id where
        p.platform='youtube' and p.account=? and v.format='shorts' and p.state in
        ('uploading','uncertain','processing') limit 1""",(channel,)).fetchone()
    recent=c.execute("""select 1 from publications p join content v on v.id=p.content_id where
        p.platform='youtube' and p.account=? and v.format='shorts' and p.state='published' and p.published>? limit 1""",
        (channel,(loop.now()-timedelta(days=interval_days)).isoformat())).fetchone()
    if busy or recent:return
    r=c.execute("""select p.*,v.manifest from publications p join content v on v.id=p.content_id where
        p.platform='youtube' and p.account=? and v.format='shorts' and p.state='pending'
        order by v.created limit 1""",(channel,)).fetchone()
    if not r:return
    c.execute("update publications set state='uploading',scheduled=?,retries=retries+1 where content_id=? and platform='youtube' and account=?",
              (loop.iso(),r['content_id'],channel));c.commit()
    try:
        result=loop.google('publish',manifest=r['manifest']);vid=result['video_id']
        c.execute("""update publications set state='processing',post_id=?,url=?,progress=100,error=null
          where content_id=? and platform='youtube' and account=?""",
          (vid,'https://www.youtube.com/watch?v='+vid,r['content_id'],channel));c.commit()
    except Exception as exc:
        c.execute("update publications set state='uncertain',error=? where content_id=? and platform='youtube' and account=?",
                  (type(exc).__name__,r['content_id'],channel));c.commit()
        loop.incident(alerts,'short_publication_uncertain',r['content_id'])

def plan_long(c,day,reasons):
    """Reserve one fresh topic without starting a media render."""
    count=sum(local_day(r[0])==day for r in c.execute("select created from jobs where dry=0 and state<>'held'"))
    active=c.execute("select * from jobs where dry=0 and state in ('planned','running','retry') order by created limit 1").fetchone()
    held=sum(local_day(r[0])==day for r in c.execute("select created from jobs where dry=0 and state='held'"))
    if count>=TARGET_LONG or active or held>=3:return active
    try:
        found=loop.sources.discover();angle=loop.choose_angle(c);ids=loop.select(c,found['matches'],angle)
        if not ids:
            last=loop.cached(c,'archive_checked')
            candidates=loop.cached(c,'archive_candidates')
            if not last or candidates is None or loop.now()-datetime.fromisoformat(last['at'])>=timedelta(hours=12):
                found=loop.sources.discover_archive()
                loop.cache(c,'archive_checked',{'at':loop.iso(),'matches':len(found['matches'])})
                loop.cache(c,'archive_candidates',found['matches'])
            else:found={'matches':candidates}
            ids=loop.select(c,found['matches'],angle)
        if ids:
            wid=loop.reserve(c,ids,angle,False)
            return c.execute('select * from jobs where wid=?',(wid,)).fetchone()
        reasons.append('No unused independently matched topic available')
    except Exception as exc:reasons.append('Discovery failed: '+type(exc).__name__)
    return None

def prepare_planned_workflow(row,config):
    """Create the existing Hermes workflow without starting its expensive stages."""
    wid=row['wid'];folder=loop.jobdir(wid);spec=folder/'workflow.json'
    if not spec.exists():
        with spec.open('x',encoding='utf-8') as f:json.dump(loop.spec_for(row,config['channel_id']),f,indent=2)
    if loop.workflow_exists(wid) is None:
        result=loop.hermes('create','--spec',str(spec))
        if result.returncode and loop.workflow_exists(wid) is None:
            raise RuntimeError('workflow_create_failed')

def run_daily(c,daily_db):
    config=loop.cfg();channel=config['channel_id'];analytics=None
    loop.cache(c,'last_tick',{'at':loop.iso(),'pid':os.getpid(),'mode':'scheduled'})
    if loop.cached(c,'launch_hold'):
        loop.dashboard(c);report(c,daily_db,reasons=['Launch hold is active']);return
    rsrc=resources();day=local_day();reasons=[]
    if rsrc.get('memory_available_bytes') is not None and rsrc['memory_available_bytes']<256*1024**2:
        # Even the analytics bridge starts another Python process. Defer it
        # under severe pressure and retain the last known analytics.
        loop.dashboard(c)
        report(c,daily_db,rsrc,[rsrc['pause_reason'],'Analytics refresh deferred under severe memory pressure'])
        return
    try:analytics=loop.collect(c,config)
    except Exception as exc:loop.incident(c,'analytics_failed',type(exc).__name__)
    if analytics:loop.refresh_publications(c)
    for row in c.execute("""select * from jobs where dry=0 and state in
        ('ready','processing','published','uploaded_private') and manifest is not null""").fetchall():
        try:
            cid,m,path=register_long(daily_db,row);enqueue_shorts(daily_db,cid,m,path)
        except Exception as exc:reasons.append('registration: '+type(exc).__name__)
    can_plan=(rsrc.get('disk_free_bytes',5*1024**3)>=5*1024**3 and
              (rsrc.get('memory_available_bytes') is None or rsrc['memory_available_bytes']>=256*1024**2) and
              (rsrc.get('cpu_percent') is None or rsrc['cpu_percent']<=95))
    active=plan_long(c,day,reasons) if can_plan else None
    if active and not rsrc['pause_reason']:
        rsrc=resources()  # Discovery may have taken time. Recheck before rendering.
    if rsrc['pause_reason']:
        reasons.append(rsrc['pause_reason'])
        if active and active['state']=='planned':
            try:prepare_planned_workflow(active,config)
            except Exception as exc:
                loop.incident(c,'workflow_create_failed',active['wid']+' '+type(exc).__name__)
                reasons.append('Workflow creation failed: '+type(exc).__name__)
    else:
        if active:
            try:loop.process(c,active,config)
            except Exception as exc:
                loop.setjob(c,active['wid'],state='held',error=type(exc).__name__)
                loop.incident(c,'workflow_held',active['wid']+' '+type(exc).__name__)
            row=c.execute('select * from jobs where wid=?',(active['wid'],)).fetchone()
            if row['state']=='ready':
                try:
                    cid,m,path=register_long(daily_db,row);enqueue_shorts(daily_db,cid,m,path)
                except Exception as exc:reasons.append('Short planning: '+type(exc).__name__)
        for row in daily_db.execute("select * from content where format='shorts' and state='retry'").fetchall():
            try:recover_short(daily_db,row,channel)
            except Exception as exc:
                daily_db.execute("update content set state='held',error=? where id=?",(type(exc).__name__,row['id']))
                daily_db.commit();loop.incident(c,'short_recovery_failed',row['id'])
        shorts_done=sum(local_day(r[0])==day for r in daily_db.execute(
            "select completed_at from content where format='shorts' and state='completed' and completed_at is not null"))
        if shorts_done<TARGET_SHORT:
            short=daily_db.execute("""select * from content where format='shorts' and state in ('queued','retry')
                                     and attempts<3 order by created,scene limit 1""").fetchone()
            if short:
                rsrc=resources()
                if rsrc['pause_reason']:
                    reasons.append(rsrc['pause_reason'])
                    short=None
            if short:
                daily_db.execute("update content set state='retry',attempts=attempts+1,updated=? where id=?",
                                 (loop.iso(),short['id']));daily_db.commit()
                try:render_short(daily_db,short,channel)
                except Exception as exc:
                    daily_db.execute("update content set state=case when attempts>=3 then 'held' else 'retry' end,error=?,updated=? where id=?",
                                     (type(exc).__name__,loop.iso(),short['id']));daily_db.commit()
                    loop.incident(c,'short_render_failed',short['id']+' '+type(exc).__name__)
            elif not rsrc['pause_reason']:reasons.append('No qualifying unused source scenes available for Shorts')
    if analytics:
        for row in c.execute("select * from jobs where dry=0 and state in ('publishing','publication_uncertain') order by created").fetchall():
            try:loop.publish(c,row,analytics,config)
            except Exception as exc:loop.incident(c,'publication_gate',row['wid']+' '+type(exc).__name__)
        publish_shorts(daily_db,channel,analytics,config['publish_interval_days'],c)
        sync_legacy_states(c,daily_db,channel)
        try:sync_publication_times(daily_db,analytics)
        except Exception as exc:loop.incident(c,'publication_sync_failed',type(exc).__name__)
        allowed,last=publication_window(c,daily_db,channel,config['publish_interval_days'])
        long=c.execute("select * from jobs where dry=0 and state='ready' order by created limit 1").fetchone()
        short=daily_db.execute("select 1 from publications p join content v on v.id=p.content_id where p.platform='youtube' and p.account=? and p.state='pending' and v.format='shorts' limit 1",(channel,)).fetchone()
        if allowed and short and (not long or last=='longform'):
            publish_shorts(daily_db,channel,analytics,config['publish_interval_days'],c,True)
        elif allowed and long:
            try:loop.publish(c,long,analytics,config)
            except Exception as exc:loop.incident(c,'publication_gate',long['wid']+' '+type(exc).__name__)
        sync_legacy_states(c,daily_db,channel)
    if not rsrc['pause_reason']:
        run_platform_adapters(daily_db,loop.ROOT/'config'/'hermes-distribution-authorization.json',c)
    loop.dashboard(c)
    report(c,daily_db,rsrc,reasons)

def report(c,d,rsrc=None,reasons=None):
    day=local_day();rsrc=rsrc or {};reasons=reasons or []
    long_rows=[r for r in c.execute("select * from jobs where dry=0") if local_day(r['updated'])==day]
    long_done=sum(local_day(r[0])==day for r in d.execute(
        "select completed_at from content where format='longform' and completed_at is not null"))
    shorts=[r for r in d.execute("select * from content where format='shorts'") if local_day(r['updated'])==day]
    short_done=sum(local_day(r[0])==day for r in d.execute(
        "select completed_at from content where format='shorts' and completed_at is not null"))
    publications=[dict(r) for r in d.execute("select content_id,platform,account,state,progress,post_id,url,retries,error,scheduled,published from publications")]
    queue=[{'id':r['wid'],'format':'longform','state':r['state'],'attempts':r['attempts'],'error':r['error']}
           for r in c.execute("select wid,state,attempts,error from jobs where dry=0 and state in ('planned','running','retry','held') order by created")]
    queue += [dict(r) for r in d.execute("""select id,format,state,attempts,error from content
              where format='shorts' and state in ('queued','retry','held') order by created""")]
    by_platform={p:sum(r['platform']==p and r['state']=='published' for r in publications)
                 for p in ('youtube','instagram','facebook','tiktok','x','linkedin')}
    elapsed=[]
    for r in d.execute("select created,completed_at from content where completed_at is not null"):
        if local_day(r['completed_at'])==day:
            elapsed.append(max(0,(datetime.fromisoformat(r['completed_at'])-datetime.fromisoformat(r['created'])).total_seconds()))
    measured=[]
    paths=[loop.BASE/'jobs'/r[0]/'media-resources.jsonl' for r in c.execute('select wid from jobs where dry=0')]
    paths += [BASE/'shorts'/r[0]/'media-resources.jsonl' for r in d.execute("select id from content where format='shorts'")]
    for path in paths:
        if not path.is_file():continue
        for line in path.read_text(encoding='utf-8').splitlines():
            try:entry=json.loads(line)
            except ValueError:continue
            measured.append({'workflow':path.parent.name,**entry})
    production_metrics={'measured_commands':len(measured),
        'max_individual_peak_working_set_bytes':max((r.get('memory',{}).get('peak_working_set_bytes',0) for r in measured),default=0) or None,
        'workflow_runs':[r for r in measured if r.get('kind') in ('workflow_worker','short_workflow')],
        'stages':[r for r in measured if r.get('kind')=='production_stage'],
        'note':'Per-process peaks; not a simultaneous process-tree total.'}
    long_held=sum(r['state']=='held' for r in long_rows)
    short_held=sum(r['state']=='held' for r in shorts)
    rate=lambda passed,failed:round(100*passed/(passed+failed),1) if passed+failed else None
    data={'day':day,'updated':loop.iso(),'targets':{'longform':'2–3','shorts':'4–5'},
          'completed_today':{'longform':long_done,'shorts':short_done},
          'shortfall_to_minimum':{'longform':max(0,2-long_done),'shorts':max(0,4-short_done)},
          'reasons':reasons,'resources':rsrc,'production_queue':queue,'publications':publications,'published_by_platform':by_platform,
          'pending_publications':sum(r['state'] in ('pending','working','uploading','processing','uncertain') for r in publications),
          'failed_or_held_publications':sum(r['state'] in ('failed','held','rejected','uncertain') for r in publications),
          'production_elapsed_seconds_including_queue':round(sum(elapsed),1),'production_metrics':production_metrics,
          'qa':{'longform_completed':long_done,'longform_held':long_held,
                'shorts_completed':short_done,'shorts_held':short_held,
                'longform_completion_vs_hold_percent':rate(long_done,long_held),
                'shorts_completion_vs_hold_percent':rate(short_done,short_held),
                'qa_pass_percent':100.0 if long_done+short_done and not long_held+short_held else None},
          'recent_alerts':[dict(r) for r in c.execute("select at,kind,detail from incidents order by id desc limit 30")],
          'analytics':{k:v for k,v in (loop.cached(c,'dashboard') or {}).items()
                       if k in ('updated','analytics_as_of','watch_hours','views','subscribers',
                                'estimated_revenue_usd','actual_revenue')}}
    d.execute("insert into reports values(?,?) on conflict(day) do update set data=excluded.data",(day,json.dumps(data)));d.commit()
    tmp=BASE/'dashboard.new.html'
    esc=lambda x:html.escape(str(x))
    rows=''.join('<tr>'+''.join('<td>'+esc(r[k] if r[k] is not None else '—')+'</td>'
                   for k in ('content_id','platform','account','state','progress','url','retries','error','published'))+'</tr>'
                 for r in publications)
    page='''<!doctype html><meta charset="utf-8"><title>Hermes distribution</title>
    <style>body{font:16px system-ui;max-width:1250px;margin:2rem auto;background:#101b2b;color:#e9f0fa}
    td,th{padding:.45rem;border-bottom:1px solid #43536b;text-align:left}pre{white-space:pre-wrap}</style>
    <h1>Hermes daily distribution</h1>'''
    page+='<p>'+esc(day)+' · Updated '+esc(data['updated'])+'</p>'
    page+='<h2>Production</h2><p>Long-form '+esc(long_done)+' / 2–3 · Shorts '+esc(short_done)+' / 4–5</p>'
    page+='<p>Shortfall to minimum '+esc(data['shortfall_to_minimum'])+'</p>'
    page+='<p>Elapsed production time including queue: '+esc(data['production_elapsed_seconds_including_queue'])+' seconds</p>'
    page+='<h2>Production queue</h2><pre>'+esc(json.dumps(queue,indent=2))+'</pre>'
    page+='<h2>Measured production resources</h2><pre>'+esc(json.dumps(production_metrics,indent=2))+'</pre>'
    page+='<h2>Publication</h2><p>Verified published '+esc(by_platform)+' · Pending '+esc(data['pending_publications'])+' · Failed or held '+esc(data['failed_or_held_publications'])+'</p>'
    page+='<table><tr>'+''.join('<th>'+x+'</th>' for x in ('Content','Platform','Account','State','Progress %','URL','Retries','Error','Published'))+'</tr>'+rows+'</table>'
    page+='<h2>QA and resources</h2><pre>'+esc(json.dumps({'qa':data['qa'],'resources':rsrc,'reasons':reasons},indent=2))+'</pre>'
    page+='<h2>Recent failure alerts</h2><pre>'+esc(json.dumps(data['recent_alerts'],indent=2))+'</pre>'
    page+='<h2>Authorized YouTube analytics</h2><pre>'+esc(json.dumps(data['analytics'],indent=2))+'</pre>'
    tmp.write_text(page,encoding='utf-8')
    os.replace(tmp,BASE/'dashboard.html')
    return data

def tick(c):
    with closing(connect()) as d:
        # Keep the existing coordinator database and the distribution ledger distinct.
        return run_daily_with_ledger(c,d)

def run_daily_with_ledger(c,d):
    return run_daily(c,d)
