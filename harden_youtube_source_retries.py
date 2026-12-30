from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
root=Path(__file__).resolve().parent;p=root/'src/integrations/youtube_autonomy_sources.py'
raw=p.read_bytes();s=raw.decode()
old=""" with urllib.request.build_opener(NoRedirect).open(req,timeout=25) as r:
  raw=r.read(16*1024*1024+1)"""
new=""" import time,urllib.error
 for attempt in range(3):
  try:
   with urllib.request.build_opener(NoRedirect).open(req,timeout=25) as r:
    raw=r.read(16*1024*1024+1)
   break
  except urllib.error.HTTPError as exc:
   if exc.code not in (429,500,502,503,504) or attempt==2:raise
   time.sleep(2**(attempt+1))
  except (urllib.error.URLError,TimeoutError,ConnectionError):
   if attempt==2:raise
   time.sleep(2**(attempt+1))"""
if s.count(old)!=1:raise RuntimeError('Unexpected fetch anchor')
s=s.replace(old,new);compile(s,str(p),'exec')
d=root/'backups'/('youtube-source-retries-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
b=d/p.name;b.write_bytes(raw);h=hashlib.sha256(raw).hexdigest()
if hashlib.sha256(b.read_bytes()).hexdigest()!=h:raise RuntimeError('Backup mismatch')
(d/'manifest.json').write_text(json.dumps({'source':str(p),'sha256':h}),encoding='utf-8')
p.write_bytes(s.encode());print('Verified backup',d)
