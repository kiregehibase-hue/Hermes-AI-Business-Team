from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import os

root = Path(__file__).resolve().parent
changes = {}
def replace(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError('Unexpected anchor ' + old[:80])
    return s.replace(old, new, 1)

p = root/'youtube_autonomy_google.py'
s = p.read_text(encoding='utf-8')
s = replace(s, "  body={'snippet':", """  if m.get('qa',{}).get('music_verified') is not True or not isinstance(m.get('music'),dict):
   raise RuntimeError('music_gate_failed')
  record=(root/m['music']['name']).resolve(strict=True);record.relative_to(root.resolve())
  if record!=Path(str(video)+'.music.json') or hashlib.sha256(record.read_bytes()).hexdigest()!=m['music']['sha256']:
   raise RuntimeError('music_gate_failed')
  mr=json.loads(record.read_text(encoding='utf-8'))
  if (mr.get('output_sha256')!=m['video']['sha256'] or mr.get('audio_qa',{}).get('accepted') is not True
      or mr.get('audio_qa',{}).get('full_decode') is not True or not mr.get('license',{}).get('license')):
   raise RuntimeError('music_gate_failed')
  body={'snippet':""")
changes[p] = s
p = root/'youtube_autonomous_team.py'
s = p.read_text(encoding='utf-8')
s = replace(s, " if m['dry_run'] is not False or m['channel_id']!=config['channel_id']:raise ValueError('Publication gate failed')",
            """ if m['dry_run'] is not False or m['channel_id']!=config['channel_id']:raise ValueError('Publication gate failed')
 if m.get('qa',{}).get('music_verified') is not True or not m.get('music'):
  raise ValueError('Music gate failed')""")
changes[p] = s
backup = root/'backups'/('youtube-music-gate-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
backup.mkdir(parents=True)
manifest = {}
for p,s in changes.items():
    compile(s,str(p),'exec')
    raw=p.read_bytes(); saved=backup/p.name; saved.write_bytes(raw)
    digest=hashlib.sha256(raw).hexdigest()
    if hashlib.sha256(saved.read_bytes()).hexdigest()!=digest:
        raise RuntimeError('Backup verification failed')
    manifest[p.name]=digest
(backup/'sha256.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
for p,s in changes.items():
    tmp=p.with_suffix('.music-new');tmp.write_text(s,encoding='utf-8');os.replace(tmp,p)
print('Installed music publication gate; backups:',backup)
