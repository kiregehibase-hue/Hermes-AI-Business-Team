from pathlib import Path
from datetime import datetime,timezone
import json,hashlib
root=Path(__file__).resolve().parent
p=root/'src/integrations/youtube_local_production.py'
raw=p.read_bytes();s=raw.decode()
old='def execute(stage,task,context,wid):'
if s.count(old)!=1:raise RuntimeError('Unexpected execution anchor')
s=s.replace(old,'def _execute(stage,task,context,wid):')
s+='\n\ndef execute(stage,task,context,wid):\n    result=_execute(stage,task,context,wid)\n    return result if isinstance(result,str) else json.dumps(result,allow_nan=False)\n'
compile(s,str(p),'exec')
d=root/'backups'/('youtube-worker-contract-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
d.mkdir(parents=True,exist_ok=False);(d/p.name).write_bytes(raw)
sha=hashlib.sha256(raw).hexdigest()
if hashlib.sha256((d/p.name).read_bytes()).hexdigest()!=sha:raise RuntimeError('Backup mismatch')
(d/'manifest.json').write_text(json.dumps({'source':str(p),'sha256':sha}),encoding='utf-8')
p.write_bytes(s.encode())
spec=json.loads((root/'youtube-local-production-v2.json').read_text(encoding='utf-8'))
spec['workflow_id']='last-signal-earth-local-production-v3-20261227'
with (root/'youtube-local-production-v3.json').open('x',encoding='utf-8') as f:json.dump(spec,f,ensure_ascii=False,indent=2)
print('Worker result contract repaired; verified backup',d)
