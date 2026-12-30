from pathlib import Path
from datetime import datetime,timezone
import hashlib,json,sqlite3
from contextlib import closing
root=Path(__file__).resolve().parent;p=root/'youtube_autonomous_team.py'
raw=p.read_bytes();s=raw.decode()
old=" config=cfg();analytics=None"
if s.count(old)!=1:raise RuntimeError('Unexpected scheduler anchor')
s=s.replace(old,""" config=cfg();analytics=None
 cache(c,'last_tick',{'at':iso(),'pid':os.getpid(),'mode':'exercise' if exercise else 'scheduled'})
""".rstrip()+"\n")
old=" if exercise:\n  existing="
if s.count(old)!=1:raise RuntimeError('Unexpected hold anchor')
s=s.replace(old," if cached(c,'launch_hold') and not exercise:return\n if exercise:\n  existing=")
compile(s,str(p),'exec')
d=root/'backups'/('youtube-scheduler-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
b=d/p.name;b.write_bytes(raw);h=hashlib.sha256(raw).hexdigest()
if hashlib.sha256(b.read_bytes()).hexdigest()!=h:raise RuntimeError('Backup mismatch')
(d/'manifest.json').write_text(json.dumps({'source':str(p),'sha256':h}),encoding='utf-8')
p.write_bytes(s.encode())
# Hold external actions until the scheduled task has been verified.
import youtube_autonomous_team as loop
with closing(loop.db()) as c:loop.cache(c,'launch_hold',True)
print('Scheduler prepared in held state. Verified backup',d)
