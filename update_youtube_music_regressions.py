from pathlib import Path
from datetime import datetime, timezone
import hashlib,json,os
root=Path(__file__).resolve().parent
changes={}
def replace(s,old,new):
    if s.count(old)!=1 and not (old.startswith('        with (') and old in s):
        raise RuntimeError('Unexpected anchor: '+old[:80])
    return s.replace(old,new,1)

p=root/'tests/test_youtube_shorts_production.py';s=p.read_text(encoding='utf-8')
s=replace(s,'        with (\n            patch.object(Path, "home", return_value=self.home),',
'''        def fake_music(source, output, seconds, *args, **kwargs):
            output.write_bytes(source.read_bytes())
            Path(str(output) + '.music.json').write_text('{}', encoding='utf-8')
            durations[str(output)] = durations[str(source)]

        with (
            patch("integrations.youtube_background_music.mix", side_effect=fake_music),
            patch.object(Path, "home", return_value=self.home),''')
changes[p]=s
p=root/'src/integrations/youtube_longform.py';s=p.read_text(encoding='utf-8')
s=replace(s, '        "video_sha256": expected_video_hash,',
          '        "video_sha256": _sha256(music_video),')
idx=s.index('    return {\n        "status": "completed",',s.index('music_video ='))
tail=s[idx:]
tail=replace(tail,'        "production_method": "verified_existing_artifact_reuse",',
             '        "production_method": "verified_existing_artifact_with_music",')
s=s[:idx]+tail
changes[p]=s
p=root/'tests/test_youtube_longform.py';s=p.read_text(encoding='utf-8')
s=replace(s,'        with (\n            patch.object(Path, "home", return_value=self.home),',
'''        def fake_music(source, output, *args, **kwargs):
            output.write_bytes(b"locally-mixed-video-fixture")
            Path(str(output) + '.music.json').write_text('{}', encoding='utf-8')
            return {}

        with (
            patch("integrations.youtube_background_music.mix", side_effect=fake_music),
            patch("integrations.youtube_local_render.executable", return_value="ffmpeg"),
            patch.object(Path, "home", return_value=self.home),''')
s=replace(s,'            "verified_existing_artifact_reuse",','            "verified_existing_artifact_with_music",')
s=replace(s,'        self.assertEqual(checkpoint["video_sha256"], self.video_hash)',
          '        self.assertNotEqual(checkpoint["video_sha256"], self.video_hash)')
s=replace(s,'        self.assertEqual(manifest["video"]["sha256"], self.video_hash)',
          '        self.assertEqual(manifest["video"]["sha256"], checkpoint["video_sha256"])')
changes[p]=s
backup=root/'backups'/('youtube-music-regressions-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
backup.mkdir(parents=True);manifest={}
for p,s in changes.items():
    compile(s,str(p),'exec');raw=p.read_bytes();rel=p.relative_to(root);saved=backup/rel
    saved.parent.mkdir(parents=True,exist_ok=True);saved.write_bytes(raw)
    digest=hashlib.sha256(raw).hexdigest()
    if hashlib.sha256(saved.read_bytes()).hexdigest()!=digest:raise RuntimeError('Backup verification failed')
    manifest[rel.as_posix()]=digest
(backup/'sha256.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
for p,s in changes.items():
    tmp=p.with_suffix('.music-new');tmp.write_text(s,encoding='utf-8');os.replace(tmp,p)
print('Updated regression fixtures and derived video identity; backups:',backup)
