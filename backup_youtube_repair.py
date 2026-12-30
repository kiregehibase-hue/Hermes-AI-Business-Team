"""Create a verified, non-overwriting local backup before development."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib, json, sqlite3
root=Path(__file__).resolve().parent
out=root/'backups'/('youtube-repair-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
out.mkdir(parents=True,exist_ok=False)
manifest={}
files=['src/integrations/youtube_research.py','src/integrations/youtube_research_runtime.py',
       'src/integrations/youtube_research_sources.py','src/integrations/youtube_research_crossref.py',
       'src/integrations/secure_http_transport.py','src/integrations/youtube_production.py',
       'src/integrations/youtube_quality_assurance.py','src/master/business_coordinator.py',
       'src/master/cli.py','src/orchestration/worker_runner.py','src/orchestration/automation_scheduler.py']
for name in files:
 data=(root/name).read_bytes()
 dst=out/name
 dst.parent.mkdir(parents=True,exist_ok=True)
 dst.write_bytes(data)
 digest=hashlib.sha256(data).hexdigest()
 if hashlib.sha256(dst.read_bytes()).hexdigest()!=digest: raise RuntimeError('Backup mismatch: '+name)
 manifest[name]=digest
db=root/'state/tasks.db'
with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as src, sqlite3.connect(out/'tasks.db') as dst:
 src.backup(dst)
 if dst.execute('pragma integrity_check').fetchone()[0]!='ok': raise RuntimeError('Invalid database backup')
manifest['tasks.db']=hashlib.sha256((out/'tasks.db').read_bytes()).hexdigest()
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
print('Verified backup',out)
