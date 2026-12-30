"""Compare legacy and bounded QA on an existing local artifact, sequentially."""
from datetime import datetime, timezone
from pathlib import Path
import importlib.util, json, os, sys, time

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'src'))
from integrations import hermes_media_resources as resources
from integrations import youtube_background_music as music
from integrations import youtube_local_render as media

def worker(mode):
    folder=ROOT/'state/youtube-music-acceptance/20261227T140746184722Z/longform'
    ffmpeg=media.executable('ffmpeg')
    seconds=json.loads((folder/'finished.mp4.music.json').read_text(encoding='utf-8'))['audio_qa']['duration_seconds']
    if mode=='legacy':
        backup=ROOT/'backups/hermes-memory-20261227T151032273572Z/src/integrations/youtube_background_music.py'
        spec=importlib.util.spec_from_file_location('legacy_music',backup)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        fn=module.audio_qa
    else:fn=music.audio_qa
    start=time.monotonic()
    result=fn(folder/'finished.mp4',ffmpeg,seconds,folder/'narration.mp4',folder/'finished.ducked.wav')
    print(json.dumps({'qa':result,'seconds':round(time.monotonic()-start,3),'self_memory':resources.memory()}))

def main():
    if len(sys.argv)==3 and sys.argv[1]=='--worker':
        worker(sys.argv[2]);return
    root=ROOT/'state/hermes-memory-benchmarks'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    root.mkdir(parents=True,exist_ok=False);results={}
    for mode in ('legacy','bounded'):
        result=resources.run([sys.executable,'-B',str(Path(__file__).resolve()),'--worker',mode],
                             metrics_path=root/'process-metrics.jsonl',text=True,encoding='utf-8')
        if result.returncode:raise RuntimeError(mode+' QA benchmark failed: '+result.stderr[-800:])
        results[mode]=json.loads(result.stdout)
    if results['legacy']['qa']!=results['bounded']['qa']:
        raise ValueError('QA results differ; inspect before using the new implementation')
    results['identical_qa']=True
    (root/'benchmark.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
    print(json.dumps({'evidence':str(root/'benchmark.json'),'identical_qa':True,'results':results}))

if __name__=='__main__':main()
