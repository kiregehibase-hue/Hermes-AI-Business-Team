from pathlib import Path
from datetime import datetime,timezone
import json,hashlib
root=Path(__file__).resolve().parent
p=root/'src/integrations/youtube_local_production.py'
raw=p.read_bytes();s=raw.decode()
old='return story.revise(script).replace('
if s.count(old)!=1:raise RuntimeError('Unexpected revision anchor')
s=s.replace(old,'return story.revise(script, report).replace(')
compile(s,str(p),'exec')
d=root/'backups'/('youtube-revision-fix-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
d.mkdir(parents=True,exist_ok=False);(d/p.name).write_bytes(raw)
sha=hashlib.sha256(raw).hexdigest()
if hashlib.sha256((d/p.name).read_bytes()).hexdigest()!=sha:raise RuntimeError('Backup mismatch')
(d/'manifest.json').write_text(json.dumps({'source':str(p),'sha256':sha}),encoding='utf-8')
p.write_bytes(s.encode())
spec=json.loads((root/'youtube-local-production-v1.json').read_text(encoding='utf-8'))
spec['workflow_id']='last-signal-earth-local-production-v2-20261227'
with (root/'youtube-local-production-v2.json').open('x',encoding='utf-8') as f:json.dump(spec,f,ensure_ascii=False,indent=2)
print('Revision repaired; previous failed workflow preserved. Backup:',d)
