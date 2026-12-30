from pathlib import Path
from datetime import datetime,timezone
import json,hashlib
root=Path(__file__).resolve().parent
changes={}
p=root/'youtube_awake_worker.py';raw=p.read_bytes();s=raw.decode()
s=s.replace('import argparse,hashlib,json,os,sqlite3,subprocess,sys','import argparse,hashlib,json,os,sqlite3,subprocess,sys\nfrom contextlib import closing')
s=s.replace("with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as c:","with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as c:")
s=s.replace("with sqlite3.connect((ROOT/'state/tasks.db').as_uri()+'?mode=ro',uri=True) as c:","with closing(sqlite3.connect((ROOT/'state/tasks.db').as_uri()+'?mode=ro',uri=True)) as c:")
changes[p]=(raw,s)
p=root/'tests/test_youtube_worker_contract.py';raw=p.read_bytes();s=raw.decode()
s=s.replace('import json,sqlite3,tempfile,unittest','import json,sqlite3,tempfile,unittest\nfrom contextlib import closing')
s=s.replace("with sqlite3.connect(root/'state/tasks.db') as c:","with closing(sqlite3.connect(root/'state/tasks.db')) as c:")
s=s.replace("   with patch.object(awake,'ROOT',root):","    c.commit()\n   with patch.object(awake,'ROOT',root):")
changes[p]=(raw,s)
d=root/'backups'/('youtube-sqlite-close-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
manifest=[]
for i,(p,(raw,s)) in enumerate(changes.items()):
 compile(s,str(p),'exec');b=d/(str(i)+'-'+p.name);b.write_bytes(raw);sha=hashlib.sha256(raw).hexdigest()
 if hashlib.sha256(b.read_bytes()).hexdigest()!=sha:raise RuntimeError('Backup mismatch')
 manifest.append({'source':str(p),'backup':str(b),'sha256':sha})
(d/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
for p,(_,s) in changes.items():p.write_bytes(s.encode())
print('Closed SQLite handles safely. Verified backup',d)
