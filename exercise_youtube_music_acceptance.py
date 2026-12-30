"""Local-only acceptance renders. Never registers or publishes a workflow."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import shutil
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT/'src'))
from integrations import youtube_local_render as media
from integrations import youtube_background_music as music
from integrations import youtube_seismic_art as art
from integrations import youtube_production as production

def write(path, value):
    with path.open('x', encoding='utf-8') as f:
        json.dump(value, f, allow_nan=False)

class Context:
    def __init__(self, checkpoints):
        self.checkpoints=checkpoints
        self.result=None
    def workflow_stage_checkpoint(self, stage):
        return self.checkpoints.get(stage)
    def checkpoint(self, payload):
        self.result=payload

def main():
    run=ROOT/'state'/'youtube-music-acceptance'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    run.mkdir(parents=True)
    previous=ROOT/'state/youtube-autonomy/jobs/auto-seismic-465aa49ad49f9e8f201629b6'
    parts=json.loads((previous/'script_revision.attempt-001.json').read_text(encoding='utf-8'))['paragraphs']
    events=json.loads((previous/'research.attempt-001.json').read_text(encoding='utf-8'))['events']
    print('Long-form render started:',run,flush=True)
    video,subs,meta=media.render(parts,run/'longform','music-acceptance-longform',
        target_seconds=180,scene_factory=lambda i:art.chart(events,i,'magnitude'))
    long_record=music.verified_record(video)
    print('Long-form accepted:',json.dumps(long_record['audio_qa']),flush=True)
    # A private fixture project makes the real Shorts stage use the exact same
    # validation and rendering paths without touching the connected project.
    home=run/'fixture-home'
    project=home/'HermesResearch'/'youtube-viral-bot'
    footage=project/'raw_footage';footage.mkdir(parents=True)
    source=footage/'earthquake-catalog-comparison.mp4'
    narration=video.parent/'narration.mp4'
    try:os.link(narration,source)
    except OSError:shutil.copy2(narration,source)
    ffmpeg=media.executable('ffmpeg')
    samples=music.decode(source,ffmpeg)[:5*music.RATE]
    rms=20*math.log10(math.sqrt(sum(x*x for x in samples)/len(samples))/32768)
    peak=20*math.log10(max(abs(x) for x in samples)/32768)
    wid='music-acceptance-shorts'
    common={'schema_version':1,'workflow':'youtube_production','workflow_id':wid,
            'status':'completed','external_actions_performed':[],'publishing_performed':False}
    relative=source.relative_to(project).as_posix()
    validation=dict(common,kind='youtube_source_video_validation',task_id='source',
        stage='source_video_validation',source_video_path=relative,
        source_video_sha256=music.sha256(source),source_video_size_bytes=source.stat().st_size,
        duration_seconds=meta['duration_seconds'])
    report=dict(common,kind='youtube_highlight_analysis',task_id='highlights',
        source_validation_task_id='source',source_video_sha256=music.sha256(source),
        source_video_path=relative,duration_seconds=meta['duration_seconds'],
        measurement_method='ffmpeg_astats_per_frame_overall_rms',
        evidence_status='measured_audio_metrics_not_engagement_verified',
        candidate_highlights=[{'start_seconds':0,'end_seconds':5,'average_rms_db':rms,
                               'peak_rms_db':peak,'measurement_count':len(samples)}])
    report_path=project/'highlights.json';write(report_path,report)
    artifact={'path':report_path.relative_to(project).as_posix(),
              'size_bytes':report_path.stat().st_size,'sha256':music.sha256(report_path)}
    highlight=dict(common,kind='youtube_highlight_analysis',task_id='highlights',
        stage='highlight_analysis',source_validation_task_id='source',
        source_video_path=relative,source_video_sha256=music.sha256(source),
        evidence_status=report['evidence_status'],artifact=artifact)
    ctx=Context({'source_video_validation':{'task_id':'source','checkpoint_number':1,'payload':validation},
                 'highlight_analysis':{'task_id':'highlights','checkpoint_number':1,'payload':highlight}})
    task=SimpleNamespace(task_id='shorts-task',attempts=1,assigned_agent='local-test')
    print('Shorts stage started',flush=True)
    with patch.object(production,'PROJECT_ROOT',project),patch.object(Path,'home',return_value=home):
        result=production._execute_shorts_production_stage(task,ctx,wid)
    short=project/result['shorts'][0]['path']
    short_record=music.verified_record(short)
    print('Short accepted:',json.dumps(short_record['audio_qa']),flush=True)
    summary={'longform':{'video':str(video),'subtitles':str(subs),'music':long_record},
             'shorts':{'video':str(short),'music':short_record},'published':False}
    write(run/'acceptance.json',summary)
    print('Acceptance report:',run/'acceptance.json',flush=True)

if __name__=='__main__':
    main()
