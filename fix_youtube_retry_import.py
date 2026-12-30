from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
root=Path(__file__).resolve().parent;p=root/'src/integrations/youtube_autonomy_sources.py'
raw=p.read_bytes();s=raw.decode()
if s.count(' import time,urllib.error')!=1:raise RuntimeError('Unexpected import')
s=s.replace(' import time,urllib.error',' import time')
s=s.replace('import hashlib,json,math,urllib.request','import hashlib,json,math,urllib.request,urllib.error')
compile(s,str(p),'exec')
d=root/'backups'/('youtube-retry-import-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
b=d/p.name;b.write_bytes(raw);h=hashlib.sha256(raw).hexdigest()
if hashlib.sha256(b.read_bytes()).hexdigest()!=h:raise RuntimeError('Backup mismatch')
(d/'manifest.json').write_text(json.dumps({'source':str(p),'sha256':h}),encoding='utf-8')
p.write_bytes(s.encode());print('Verified backup',d)
