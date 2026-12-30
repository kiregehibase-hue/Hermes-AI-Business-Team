from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
root=Path(__file__).resolve().parent
p=root/'YOUTUBE_OPERATIONS.md';raw=p.read_bytes();s=raw.decode()
s=s.replace('.\\'+'.venv\\Scripts\\python.exe -B verify_finished_youtube_brief_video.py',
            '.\\'+'.venv\\Scripts\\python.exe -B verify_finished_youtube_story_video.py')
old='The v5 workflow adds target-duration narration pacing. For a different workflow,\nuse its checkpoint identity in a separate verifier copy.'
new='The v5 and v6 workflows add target-duration narration pacing. The target and story\nverifiers check those respective workflows. For a different workflow, use its\ncheckpoint identity in a separate verifier copy.'
if old not in s:raise RuntimeError('Unexpected documentation anchor')
s=s.replace(old,new)
d=root/'backups'/('youtube-operations-doc-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
b=d/p.name;b.write_bytes(raw);sha=hashlib.sha256(raw).hexdigest()
if hashlib.sha256(b.read_bytes()).hexdigest()!=sha:raise RuntimeError('Backup mismatch')
(d/'manifest.json').write_text(json.dumps({'source':str(p),'sha256':sha}),encoding='utf-8')
p.write_bytes(s.encode());print('Operations guide updated. Backup:',d)
