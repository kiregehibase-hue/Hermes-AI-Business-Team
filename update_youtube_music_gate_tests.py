from pathlib import Path
from datetime import datetime,timezone
import hashlib,json,os
root=Path(__file__).resolve().parent
p=root/'tests/test_youtube_launch_gates.py';s=p.read_text(encoding='utf-8')
old="'editorial_version':2,'narration':text}"
if s.count(old)!=1:raise RuntimeError('Unexpected test fixture')
s=s.replace(old,"'editorial_version':2,'narration':text,'qa':{'music_verified':True},'music':{'name':'fixture'}}",1)
compile(s,str(p),'exec')
backup=root/'backups'/('youtube-music-gate-tests-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
backup.mkdir(parents=True);raw=p.read_bytes();saved=backup/p.name;saved.write_bytes(raw)
digest=hashlib.sha256(raw).hexdigest()
if hashlib.sha256(saved.read_bytes()).hexdigest()!=digest:raise RuntimeError('Backup failed')
(backup/'sha256.json').write_text(json.dumps({p.name:digest}),encoding='utf-8')
tmp=p.with_suffix('.music-new');tmp.write_text(s,encoding='utf-8');os.replace(tmp,p)
print('Updated gate fixture; backups:',backup)
