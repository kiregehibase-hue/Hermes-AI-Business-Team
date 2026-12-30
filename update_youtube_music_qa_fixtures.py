from pathlib import Path
from datetime import datetime,timezone
import hashlib,json,os
root=Path(__file__).resolve().parent
p=root/'tests/test_youtube_quality_assurance.py'
s=p.read_text(encoding='utf-8')
old='''                short = self.file("short.mp4", b"short")
                payload["artifact"]'''
new='''                short = self.file("short.mp4", b"short")
                track = self.file("short.score.wav", b"test score")
                stem = self.file("short.ducked.wav", b"test stem")
                record = {"version": "hermes-synthesis-1", "track": track["path"],
                          "license": {"license": "Original test fixture", "sha256": track["sha256"]},
                          "ducked_stem": stem["path"], "ducked_stem_sha256": stem["sha256"],
                          "output_sha256": short["sha256"],
                          "audio_qa": {"accepted": True, "full_decode": True}}
                short["music"] = self.file("short.mp4.music.json", json.dumps(record).encode())
                payload["artifact"]'''
if s.count(old)!=1:raise RuntimeError('Unexpected fixture')
s=s.replace(old,new,1);compile(s,str(p),'exec')
backup=root/'backups'/('youtube-music-qa-fixtures-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
backup.mkdir(parents=True);raw=p.read_bytes();saved=backup/p.name;saved.write_bytes(raw)
digest=hashlib.sha256(raw).hexdigest()
if hashlib.sha256(saved.read_bytes()).hexdigest()!=digest:raise RuntimeError('Backup failed')
(backup/'sha256.json').write_text(json.dumps({p.name:digest}),encoding='utf-8')
tmp=p.with_suffix('.music-new');tmp.write_text(s,encoding='utf-8');os.replace(tmp,p)
print('Updated QA fixtures; backups:',backup)
