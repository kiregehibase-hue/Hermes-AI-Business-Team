"""Small isolated render fixture. Never registers a workflow or calls publishing."""
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
import json, sys, time, wave

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'src'))
from integrations import youtube_local_render as media
from integrations import youtube_background_music as music
from integrations import hermes_media_resources as usage

def voice(texts,folder,heartbeat=None):
    source=ROOT/'state/youtube-music-acceptance/20261227T140746184722Z/longform'
    for i,_ in enumerate(texts):
        with wave.open(str(source/f'voice-{i:03d}.wav'),'rb') as original:
            params=original.getparams()
            pcm=original.readframes(params.framerate*8)
        with (folder/f'voice-{i:03d}.wav').open('xb') as raw, wave.open(raw,'wb') as out:
            out.setparams(params);out.writeframes(pcm)

def main():
    import ctypes
    class Status(ctypes.Structure):
        _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(n,ctypes.c_ulonglong) for n in
            ('total','available','page_total','page_available','virtual_total','virtual_available','extended')]
    status=Status();status.length=ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) or status.available<384*1024**2:
        raise RuntimeError('Insufficient memory even for the small isolated fixture')
    root=ROOT/'state/hermes-memory-sanity'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    root.mkdir(parents=True,exist_ok=False)
    original=media.run;encodes=[]
    def instrument(cmd,**kw):
        if 'libx264' in cmd:encodes.append(1)
        return original(cmd,**kw)
    def interrupt(cmd,**kw):
        if 'libx264' in cmd:
            encodes.append(1)
            if len(encodes)==2:raise InterruptedError('Controlled fixture interruption')
        return original(cmd,**kw)
    texts=['First isolated scene.','Second isolated scene.']
    factory=lambda i:media.scene_png('memory-fixture',i)
    started=time.monotonic()
    with usage.metrics_scope(root/'media-resources.jsonl'),patch.object(media,'narrate',side_effect=voice):
        with patch.object(media,'run',side_effect=interrupt):
            try:media.render(texts,root/'video.attempt-001','fixture',scene_factory=factory)
            except InterruptedError:pass
            else:raise AssertionError('Fixture interruption was not reached')
        assert (root/'video.attempt-001/clip-000.checkpoint.json').is_file()
        encodes.clear()
        with patch.object(media,'run',side_effect=instrument):
            video,subs,_=media.render(texts,root/'video.attempt-002','fixture',scene_factory=factory)
        assert len(encodes)==1, 'Expected one restored scene and one new encode'
        qa=music.verified_record(video)['audio_qa']
        assert qa['accepted'] and qa['full_decode']
    result={'fixture_only':True,'published':False,'restored_scenes':1,'new_scene_encodes':len(encodes),
            'seconds':round(time.monotonic()-started,3),'video':str(video),'subtitles':str(subs),
            'audio_qa':qa,'available_bytes_before':status.available}
    (root/'acceptance.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))

if __name__=='__main__':main()
