"""Verify the completed local video without uploading or altering source artifacts."""
import json,sqlite3,subprocess,hashlib
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from integrations import youtube_production as p, youtube_quality_assurance as qa
from integrations.youtube_local_render import executable
from youtube_awake_worker import verify_completed,candidates
ROOT=Path(__file__).resolve().parent
WID='last-signal-earth-local-production-v5-20261227'
with closing(sqlite3.connect((ROOT/'state/tasks.db').as_uri()+'?mode=ro',uri=True)) as c:
 row=c.execute('select status,stage_task_ids_json from business_workflows where workflow_id=?',(WID,)).fetchone()
 if row[0]!='completed':raise RuntimeError('Workflow not completed')
 ids=json.loads(row[1])
 def checkpoint(stage):
  return json.loads(c.execute('select payload from task_checkpoints where task_id=? order by checkpoint_number desc limit 1',(ids[stage],)).fetchone()[0])
 manifest=json.loads(qa._verify_artifact(checkpoint('longform_production')['artifact'],read=True))
 report=json.loads(qa._verify_artifact(checkpoint('quality_assurance')['artifact'],read=True))
 thumb=checkpoint('thumbnail_plan')['artifact']
 for artifact in (manifest['video'],manifest['subtitles'],thumb):qa._verify_artifact(artifact)
 video=p._safe_project_file(manifest['video']['path'])
 ffmpeg=executable('ffmpeg');ffprobe=executable('ffprobe')
 probe=subprocess.run([ffprobe,'-v','error','-show_streams','-show_format','-of','json',str(video)],capture_output=True,check=True)
 info=json.loads(probe.stdout);duration=float(info['format']['duration'])
 streams=[{k:s.get(k) for k in ('codec_type','codec_name','width','height','r_frame_rate','sample_rate','channels','duration') if k in s} for s in info['streams']]
 if not {'video','audio','subtitle'}.issubset({s['codec_type'] for s in streams}):raise RuntimeError('Missing stream')
 subprocess.run([ffmpeg,'-hide_banner','-v','error','-xerror','-nostdin','-i',str(video),'-map','0:v:0','-map','0:a:0','-f','null','-'],capture_output=True,check=True,timeout=1800)
 out=ROOT/'state'/('youtube-video-verification-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));out.mkdir()
 for i,frac in enumerate((.1,.5,.9)):
  subprocess.run([ffmpeg,'-hide_banner','-v','error','-nostdin','-ss',str(duration*frac),'-i',str(video),'-frames:v','1','-n',str(out/f'frame-{i}.png')],capture_output=True,check=True,timeout=120)
 result={'workflow_id':WID,'video':str(video),'video_sha256':manifest['video']['sha256'],'size_bytes':video.stat().st_size,
         'duration_seconds':duration,'streams':streams,'full_video_audio_decode':'passed','artifact_hashes':'passed',
         'thumbnail':str(p._safe_project_file(thumb['path'])),'subtitles':str(p._safe_project_file(manifest['subtitles']['path'])),
         'qa_status':report['status'],'qa_review_items':report['review_items'],'sample_frames':str(out),'published':False}
 with (out/'verification.json').open('x',encoding='utf-8') as f:json.dump(result,f,indent=2)
 print(json.dumps(result))
