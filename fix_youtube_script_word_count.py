from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
p=Path(__file__).resolve().parent/'src/integrations/youtube_production.py'
raw=p.read_bytes();s=raw.decode('utf-8')
old='    recorded_word_count = script_payload.get("word_count")'
new='    recorded_word_count = script_payload.get("word_count", script_payload.get("artifact", {}).get("word_count"))'
if s.count(old)!=1:raise RuntimeError('Unexpected script checkpoint anchor')
s=s.replace(old,new)
compile(s.lstrip('\ufeff'),str(p),'exec')
d=p.parents[2]/'backups'/('youtube-word-count-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
d.mkdir(parents=True,exist_ok=False);b=d/p.name;b.write_bytes(raw)
if hashlib.sha256(b.read_bytes()).digest()!=hashlib.sha256(raw).digest():raise RuntimeError('Backup mismatch')
(d/'manifest.json').write_text(json.dumps({'source':str(p),'sha256':hashlib.sha256(raw).hexdigest()}),encoding='utf-8')
p.write_bytes(s.encode('utf-8'))
print('Script checkpoint compatibility fixed. Backup:',d)
