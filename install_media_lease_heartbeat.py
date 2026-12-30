"""Add lease renewal while local media subprocesses are running."""
from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
root=Path(__file__).resolve().parent
changes={}
def once(s,a,b):
 if s.count(a)!=1:raise RuntimeError('Unexpected anchor '+a[:60])
 return s.replace(a,b,1)
p='src/integrations/youtube_local_render.py'
raw=(root/p).read_bytes();s=raw.decode()
old="""def run(cmd,**kw):
    result=subprocess.run(cmd,capture_output=True,timeout=1800,**kw)
    if result.returncode:
        raise production.YouTubeProductionError('Local media command failed: '+str(result.stderr[-800:]))
    return result
"""
new="""def run(cmd,heartbeat=None,**kw):
    data=kw.pop('input',None)
    if heartbeat is None:
        result=subprocess.run(cmd,input=data,capture_output=True,timeout=1800,**kw)
    else:
        import time
        heartbeat()
        deadline=time.monotonic()+1800
        with subprocess.Popen(cmd,stdin=subprocess.PIPE if data is not None else None,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,**kw) as proc:
            first=True
            try:
                while True:
                    try:
                        stdout,stderr=proc.communicate(input=data if first else None,timeout=min(30,max(0.01,deadline-time.monotonic())))
                        break
                    except subprocess.TimeoutExpired:
                        first=False
                        if time.monotonic()>=deadline:raise
                        heartbeat()
            except BaseException:
                proc.kill();proc.communicate();raise
        result=subprocess.CompletedProcess(cmd,proc.returncode,stdout,stderr)
        heartbeat()
    if result.returncode:
        raise production.YouTubeProductionError('Local media command failed: '+str(result.stderr[-800:]))
    return result
"""
s=once(s,old,new)
s=once(s,'def narrate(texts,folder):','def narrate(texts,folder,heartbeat=None):')
s=once(s,"input=json.dumps(texts,ensure_ascii=True).encode('utf-8'),env=env)","input=json.dumps(texts,ensure_ascii=True).encode('utf-8'),env=env,heartbeat=heartbeat)")
s=once(s,'def render(texts,folder,identity):','def render(texts,folder,identity,heartbeat=None):\n    def media_run(cmd,**kw):return run(cmd,heartbeat=heartbeat,**kw)')
s=once(s,'    narrate(texts,folder)','    narrate(texts,folder,heartbeat=heartbeat)')
pos=s.index('def render(')
s=s[:pos]+s[pos:].replace('probe=run([','probe=media_run([').replace("        run([ffmpeg,","        media_run([ffmpeg,").replace("    run([ffmpeg,","    media_run([ffmpeg,")
changes[p]=(raw,s)
p='src/integrations/youtube_local_production.py'
raw=(root/p).read_bytes();s=raw.decode()
s=once(s,"media.render(paragraphs,folder,rev['artifact']['sha256'])","media.render(paragraphs,folder,rev['artifact']['sha256'],heartbeat=context.renew)")
changes[p]=(raw,s)
out=root/'backups'/('youtube-lease-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
out.mkdir(parents=True,exist_ok=False);manifest={}
for p,(raw,s) in changes.items():
 compile(s.lstrip('\ufeff'),p,'exec')
 dst=out/p;dst.parent.mkdir(parents=True,exist_ok=True);dst.write_bytes(raw)
 sha=hashlib.sha256(raw).hexdigest()
 if hashlib.sha256(dst.read_bytes()).hexdigest()!=sha:raise RuntimeError('Backup mismatch')
 manifest[p]=sha
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
for p,(_,s) in changes.items():(root/p).write_bytes(s.encode())
print('Lease-safe media commands installed. Backup:',out)
