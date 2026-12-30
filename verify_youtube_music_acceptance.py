"""Recheck the two finished local acceptance videos without publishing."""
from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'src'))
from integrations import youtube_background_music as music
from integrations import youtube_local_render as media

def main():
    reports=sorted((ROOT/'state/youtube-music-acceptance').glob('*/acceptance.json'))
    if not reports:raise RuntimeError('No completed acceptance run')
    report=reports[-1];data=json.loads(report.read_text(encoding='utf-8'))
    ffmpeg=media.executable('ffmpeg')
    result={}
    for kind in ('longform','shorts'):
        video=Path(data[kind]['video'])
        record=music.verified_record(video)
        source=video.parent/'narration.mp4' if kind=='longform' else video.with_suffix('.unmixed.mp4')
        stem=video.parent/record['ducked_stem']
        seconds=record['license']['duration_seconds']
        qa=music.audio_qa(video,ffmpeg,seconds,source,stem)
        result[kind]={'video':str(video),'sha256':music.sha256(video),'audio_qa':qa,
                      'license':record['license'],'published':False}
    output=report.parent/'independent-audio-verification.json'
    with output.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2)
    print(json.dumps(result));print('Verification report:',output)
if __name__=='__main__':main()
