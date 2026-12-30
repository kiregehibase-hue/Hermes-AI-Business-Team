from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
root=Path(__file__).resolve().parent;p=root/'src/integrations/youtube_seismic_art.py';raw=p.read_bytes();s=raw.decode()
old="  for i,e in enumerate(events):\n   x=x0+(e['lon']+180)"
new="  for i,record in enumerate(events):\n   e=record['usgs']\n   x=x0+(e['lon']+180)"
if s.count(old)!=1:raise RuntimeError('Unexpected chart anchor')
s=s.replace(old,new);compile(s,str(p),'exec')
d=root/'backups'/('youtube-chart-fix-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
b=d/p.name;b.write_bytes(raw);h=hashlib.sha256(raw).hexdigest()
if hashlib.sha256(b.read_bytes()).hexdigest()!=h:raise RuntimeError('Backup mismatch')
(d/'manifest.json').write_text(json.dumps({'source':str(p),'sha256':h}),encoding='utf-8')
p.write_bytes(s.encode());print('Verified backup',d)
