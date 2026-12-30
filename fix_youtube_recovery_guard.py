from pathlib import Path
from datetime import datetime,timezone
import json,hashlib
root=Path(__file__).resolve().parent
p=root/'youtube_awake_worker.py'
raw=p.read_bytes();s=raw.decode()
old="   out.append((wid,status,ids))"
new="""   if status in ('planned','running'):
    for tid in ids.values():
     task=c.execute('select status,attempts,max_retries from tasks where task_id=?',(tid,)).fetchone()
     if not task or task[0] in ('failed','cancelled','canceled') or (task[0]=='running' and task[1]>=task[2]+1):
      status='recovery_attention';break
   out.append((wid,status,ids))"""
if s.count(old)!=1:raise RuntimeError('Unexpected worker anchor')
s=s.replace(old,new)
compile(s,str(p),'exec')
d=root/'backups'/('youtube-worker-recovery-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
d.mkdir(parents=True,exist_ok=False);(d/p.name).write_bytes(raw)
sha=hashlib.sha256(raw).hexdigest()
if hashlib.sha256((d/p.name).read_bytes()).hexdigest()!=sha:raise RuntimeError('Backup mismatch')
(d/'manifest.json').write_text(json.dumps({'source':str(p),'sha256':sha}),encoding='utf-8')
p.write_bytes(s.encode())
print('Worker recovery guard installed; verified backup',d)
