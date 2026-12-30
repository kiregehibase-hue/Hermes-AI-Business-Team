from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
ROOT=Path(__file__).resolve().parent
changes={}
def rep(s,a,b):
 if s.count(a)!=1:raise RuntimeError('Unexpected anchor: '+a[:90])
 return s.replace(a,b)
p=ROOT/'src/integrations/youtube_local_render.py';raw=p.read_bytes();s=raw.decode()
anchor='def render(texts,folder,identity,heartbeat=None):'
helper='''def tempo_plan(durations,target_seconds=None):
    if not durations or any(not math.isfinite(d) or not 0.5<=d<=600 for d in durations):
        raise production.YouTubeProductionError('Invalid narration duration.')
    if target_seconds is None:return 1.0,0.0,list(durations)
    padding=0.5
    available=target_seconds-padding*len(durations)
    if not math.isfinite(available) or available<=0:
        raise production.YouTubeProductionError('Invalid target duration.')
    tempo=sum(durations)/available
    if not 0.75<=tempo<=1.35:
        raise production.YouTubeProductionError('Target duration requires an unnatural narration speed.')
    return tempo,padding,[d/tempo+padding for d in durations]

'''
s=rep(s,anchor,helper+'def render(texts,folder,identity,heartbeat=None,target_seconds=None):')
old='    narrate(texts,folder,heartbeat=heartbeat)'
s=rep(s,old,old+'''
    durations=[]
    for i in range(len(texts)):
        with wave.open(str(folder/f'voice-{i:03d}.wav'),'rb') as wav:
            durations.append(wav.getnframes()/wav.getframerate())
    tempo,padding,planned=tempo_plan(durations,target_seconds)''')
old='''        with wave.open(str(voice),'rb') as wav:
            duration=wav.getnframes()/wav.getframerate()'''
s=rep(s,old,'        duration=planned[i]')
old='''             "[0:v]zoompan=z='min(max(zoom,pzoom)+0.00004,1.06)':d=1:s=1280x720:fps=24,setsar=1[v];[1:a]volume=0.85[voice];[2:a]volume=0.075[bed];[voice][bed]amix=inputs=2:duration=first:normalize=0[a]",'''
new='''             f"[0:v]zoompan=z='min(max(zoom,pzoom)+0.00004,1.06)':d=1:s=1280x720:fps=24,setsar=1[v];[1:a]atempo={tempo:.8f},apad=pad_dur={padding:.3f},volume=0.85[voice];[2:a]volume=0.075[bed];[voice][bed]amix=inputs=2:duration=first:normalize=0[a]",'''
s=rep(s,old,new)
s=rep(s,"    return video,subs,{'duration_seconds':round(actual,3)","    if target_seconds is not None and abs(actual-target_seconds)>2:\n        raise production.YouTubeProductionError('Finished video missed its target duration.')\n    return video,subs,{'narration_tempo':round(tempo,6),'target_seconds':target_seconds,'duration_seconds':round(actual,3)")
changes[p]=(raw,s)
p=ROOT/'src/integrations/youtube_local_production.py';raw=p.read_bytes();s=raw.decode()
s=rep(s,'def local_video(task,context,wid):\n    check_profile(context)','def local_video(task,context,wid):\n    req=check_profile(context)')
s=rep(s,"media.render(paragraphs,folder,rev['artifact']['sha256'],heartbeat=context.renew)",
      "media.render(paragraphs,folder,rev['artifact']['sha256'],heartbeat=context.renew,target_seconds=req['duration']*60)")
changes[p]=(raw,s)
d=ROOT/'backups'/('youtube-target-duration-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
manifest=[]
for i,(p,(raw,s)) in enumerate(changes.items()):
 compile(s,str(p),'exec');b=d/(str(i)+'-'+p.name);b.write_bytes(raw);sha=hashlib.sha256(raw).hexdigest()
 if hashlib.sha256(b.read_bytes()).hexdigest()!=sha:raise RuntimeError('Backup mismatch')
 manifest.append({'source':str(p),'backup':str(b),'sha256':sha})
(d/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
for p,(_,s) in changes.items():p.write_bytes(s.encode())
spec=json.loads((ROOT/'youtube-local-production-v4.json').read_text(encoding='utf-8'))
spec['workflow_id']='last-signal-earth-local-production-v5-20261227'
with (ROOT/'youtube-local-production-v5.json').open('x',encoding='utf-8') as f:json.dump(spec,f,indent=2)
print('Target duration pacing installed. Verified backups:',d)
