"""One-time, backed-up integration of mandatory locally composed music."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import os

root = Path(__file__).resolve().parent
changes = {}

def load(name):
    p = root / name
    return p, p.read_text(encoding='utf-8')

def once(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError('Unexpected source anchor: ' + old[:100])
    return s.replace(old, new, 1)

p,s = load('src/integrations/youtube_local_render.py')
s = once(s, 'from integrations import youtube_production as production',
         'from integrations import youtube_production as production\nfrom integrations import youtube_background_music as music')
start = s.index('        # Original, non-melodic ambient sound bed synthesized locally.')
end = s.index('        clip=folder/', start)
s = s[:start] + s[end:]
s = once(s, "'-i',str(voice),'-f','lavfi','-i',bed,'-filter_complex',", "'-i',str(voice),'-filter_complex',")
s = once(s, "[1:a]atempo={tempo:.8f},apad=pad_dur={padding:.3f},volume=0.85[voice];[2:a]volume=0.075[bed];[voice][bed]amix=inputs=2:duration=first:normalize=0[a]",
         "[1:a]atempo={tempo:.8f},apad=pad_dur={padding:.3f},volume=0.85[a]")
s = once(s, "    video=folder/'finished.mp4'\n", "    video=folder/'narration.mp4'\n")
s = once(s, "    probe=media_run([ffprobe,'-v','error','-show_streams','-show_format','-of','json',str(video)])",
         """    duration_probe=media_run([ffprobe,'-v','error','-show_entries','format=duration','-of','json',str(video)])
    mix_seconds=float(json.loads(duration_probe.stdout)['format']['duration'])
    narration=video;video=folder/'finished.mp4'
    music.mix(narration,video,mix_seconds,identity,str(texts[0])[:160],'longform',ffmpeg,heartbeat)
    probe=media_run([ffprobe,'-v','error','-show_streams','-show_format','-of','json',str(video)])""")
changes[p] = s

p,s = load('src/integrations/youtube_autonomy_stages.py')
s = once(s, "obj={'video':ref(video),'subtitles':ref(subs),'media':meta}",
         "obj={'video':ref(video),'subtitles':ref(subs),'music':ref(Path(str(video)+'.music.json')),'media':meta}")
s = once(s, "  prod=get('longform_production');video=resolve_ref(prod['video']);resolve_ref(prod['subtitles'])",
         """  prod=get('longform_production');video=resolve_ref(prod['video']);resolve_ref(prod['subtitles'])
  from integrations import youtube_background_music as music
  record=resolve_ref(prod['music'])
  if record!=Path(str(video)+'.music.json') or not music.verified_record(video)['audio_qa']['accepted']:
   raise ValueError('Music gate failed')""")
s = once(s, "'duration_seconds':float(info['format']['duration']),'evidence_match':True,'thumbnail_verified':True}",
         "'duration_seconds':float(info['format']['duration']),'evidence_match':True,'thumbnail_verified':True,'music_verified':True}")
s = once(s, "'video':{'name':video.relative_to(d).as_posix(),'sha256':digest(video)},",
         "'video':{'name':video.relative_to(d).as_posix(),'sha256':digest(video)},'music':prod['music'],")
changes[p] = s

p,s = load('src/integrations/youtube_local_production.py')
s = once(s, "'audio_provenance':'Local Windows speech and original synthesized ambient tones',",
         """'music':ref(Path(str(video)+'.music.json')),
      'audio_provenance':'Local Windows speech and original locally synthesized instrumental score',""")
changes[p] = s

p,s = load('src/integrations/youtube_production.py')
s = once(s, '    for index, clip in enumerate(selected, start=1):',
         '    from integrations import youtube_background_music as music\n\n    for index, clip in enumerate(selected, start=1):')
s = once(s, '        command = [\n            ffmpeg,\n            "-hide_banner", "-loglevel", "error", "-nostdin", "-n",',
         """        inherited = Path(str(source) + '.music.json').is_file()
        raw_path = output_path if inherited else output_path.with_suffix('.unmixed.mp4')
        command = [
            ffmpeg,
            "-hide_banner", "-loglevel", "error", "-nostdin", "-n",""")
s = once(s, '            str(output_path),\n        ]\n\n        try:\n            result = subprocess.run(',
         '            str(raw_path),\n        ]\n\n        try:\n            result = subprocess.run(')
s = once(s, '        if output_path.is_symlink() or not output_path.is_file():',
         """        try:
            if inherited:
                music.inherit(source, output_path, clip["duration_seconds"], ffmpeg, clip["start_seconds"])
            else:
                music.mix(raw_path, output_path, clip["duration_seconds"],
                          workflow_id + ':' + str(index), source_text, 'shorts', ffmpeg)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            raise YouTubeProductionError("Shorts music or audio QA failed.") from exc

        if output_path.is_symlink() or not output_path.is_file():""")
s = once(s, '            "audio_codec": "aac",\n            "average_rms_db": clip',
         """            "audio_codec": "aac",
            "music": {"path": Path(str(output_path) + '.music.json').relative_to(PROJECT_ROOT).as_posix(),
                      "size_bytes": Path(str(output_path) + '.music.json').stat().st_size,
                      "sha256": digest_file(Path(str(output_path) + '.music.json'))},
            "average_rms_db": clip""")
changes[p] = s

p,s = load('src/integrations/youtube_longform.py')
s = once(s, '    relative_manifest = manifest_path.relative_to(',
         """    from integrations import youtube_background_music as music
    from integrations.youtube_local_render import executable
    music_video = output_dir / f"{task_hash}.attempt-{attempt:03d}.music.mp4"
    if Path(str(video) + '.music.json').is_file():
        music_record = music.verified_record(video)
        music_video = video
    else:
        music_record = music.mix(video, music_video, duration, workflow_id, str(assets.get("video_path")),
                                 "longform", executable("ffmpeg"))
    relative_manifest = manifest_path.relative_to(""")
s = once(s, '        "production_method": "verified_existing_artifact_reuse",\n        "video": {\n            "path": assets["video_path"],\n            "sha256": expected_video_hash,\n            "size_bytes": video_before.st_size,',
         """        "production_method": "verified_existing_artifact_with_music",
        "music": {"path": Path(str(music_video) + '.music.json').relative_to(production.PROJECT_ROOT).as_posix(),
                  "sha256": _sha256(Path(str(music_video) + '.music.json')),
                  "size_bytes": Path(str(music_video) + '.music.json').stat().st_size},
        "video": {
            "path": music_video.relative_to(production.PROJECT_ROOT).as_posix(),
            "sha256": _sha256(music_video),
            "size_bytes": music_video.stat().st_size,""")
changes[p] = s

p,s = load('src/integrations/youtube_quality_assurance.py')
s = once(s, '                        _verify_artifact(data.get("subtitles"))',
         """                        _verify_artifact(data.get("subtitles"))
                        from integrations import youtube_background_music as music
                        record = data.get("music")
                        _verify_artifact(record)
                        video_path = _file(data["video"]["path"])
                        if _file(record["path"]) != Path(str(video_path) + '.music.json'):
                            _fail("music record does not match video.")
                        music.verified_record(video_path)""")
s = once(s, '                        for short in shorts:\n                            _verify_artifact(short)',
         """                        for short in shorts:
                            _verify_artifact(short)
                            from integrations import youtube_background_music as music
                            _verify_artifact(short.get("music"))
                            video_path = _file(short["path"])
                            if _file(short["music"]["path"]) != Path(str(video_path) + '.music.json'):
                                _fail("music record does not match Short.")
                            music.verified_record(video_path)""")
changes[p] = s

stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
backup = root/'backups'/('youtube-music-' + stamp)
backup.mkdir(parents=True)
manifest = {}
for p,s in changes.items():
    compile(s, str(p), 'exec')
    raw = p.read_bytes()
    relative = p.relative_to(root)
    saved = backup/relative
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    if hashlib.sha256(saved.read_bytes()).hexdigest() != digest:
        raise RuntimeError('Backup verification failed')
    manifest[relative.as_posix()] = digest
(backup/'sha256.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
for p,s in changes.items():
    tmp = p.with_suffix('.music-new')
    tmp.write_text(s, encoding='utf-8')
    os.replace(tmp, p)
print('Installed; verified backups:', backup)
