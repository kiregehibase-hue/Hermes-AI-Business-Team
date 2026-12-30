"""Install local original-story routing with a verified source backup."""
from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
root=Path(__file__).resolve().parent
p=root/'src/integrations/youtube_production.py'
raw=p.read_bytes();s=raw.decode('utf-8');n='\r\n' if '\r\n' in s else '\n'
anchor='        if stage == "script":'
if s.count(anchor)!=1:raise RuntimeError('Unexpected router shape')
addition=n.join([
'        request = context.workflow_request_payload()',
'        if isinstance(request, dict) and request.get("content_mode") == "local_original_story":',
'            from integrations.youtube_local_production import execute',
'            return execute(stage, task, context, expected_workflow_id)',
'',''])
s=s.replace(anchor,addition+anchor,1)
compile(s.lstrip('\ufeff'),str(p),'exec')
out=root/'backups'/('youtube-local-production-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
out.mkdir(parents=True,exist_ok=False)
copy=out/p.name;copy.write_bytes(raw)
if hashlib.sha256(copy.read_bytes()).digest()!=hashlib.sha256(raw).digest():raise RuntimeError('Backup verification failed')
(out/'manifest.json').write_text(json.dumps({str(p.relative_to(root)):hashlib.sha256(raw).hexdigest()},indent=2),encoding='utf-8')
p.write_bytes(s.encode('utf-8'))
print('Local production routing installed; verified backup:',out)
