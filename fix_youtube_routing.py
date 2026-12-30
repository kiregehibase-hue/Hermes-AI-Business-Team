from pathlib import Path
from datetime import datetime,timezone
import json,hashlib
root=Path(__file__).resolve().parent
p=root/'src/integrations/youtube_production.py'
raw=p.read_bytes();s=raw.decode()
old='request = context.workflow_request_payload()\r\n'
if s.count(old)!=1:raise RuntimeError('Unexpected routing anchor count '+str(s.count(old)))
s=s.replace(old,'request = context.workflow_request_payload() if callable(getattr(context, "workflow_request_payload", None)) else None\r\n')
compile(s,str(p),'exec')
d=root/'backups'/('youtube-routing-fix-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
d.mkdir(parents=True,exist_ok=False);(d/p.name).write_bytes(raw)
sha=hashlib.sha256(raw).hexdigest()
if hashlib.sha256((d/p.name).read_bytes()).hexdigest()!=sha:raise RuntimeError('Backup mismatch')
(d/'manifest.json').write_text(json.dumps({'source':str(p),'sha256':sha}),encoding='utf-8')
p.write_bytes(s.encode())
print('Routing repaired; verified backup',d)
