from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
root=Path(__file__).resolve().parent;p=root/'youtube_autonomy_google.py'
raw=p.read_bytes();s=raw.decode()
def rep(a,b):
 global s
 if s.count(a)!=1:raise RuntimeError('Unexpected anchor '+a[:70])
 s=s.replace(a,b)
rep("  video=(manifest.parent/m['video']['name']).resolve(strict=True);video.relative_to(manifest.parent)",
"""  channels=data.channels().list(part='id',mine=True).execute().get('items',[])
  if len(channels)!=1 or channels[0]['id']!=m.get('channel_id'):raise RuntimeError('channel_identity_mismatch')
  if not m.get('workflow_id','').startswith('auto-seismic-'):raise RuntimeError('invalid_workflow')
  video=(manifest.parent/m['video']['name']).resolve(strict=True);video.relative_to(manifest.parent)""")
rep("'description':m['description'],'categoryId':'28'","'description':m['description']+'\\n\\nHermes reference '+m['workflow_id'],'categoryId':'28'")
rep("  thumb=Path(req['path']).resolve(strict=True);thumb.relative_to(root)",
"""  manifest=Path(req['manifest']).resolve(strict=True);manifest.relative_to(root)
  m=json.loads(manifest.read_text(encoding='utf-8'))
  if m.get('dry_run') is not False or m.get('qa',{}).get('accepted') is not True:raise RuntimeError('publication_gate_failed')
  video=data.videos().list(part='snippet',id=req['video_id']).execute().get('items',[])
  if len(video)!=1 or video[0]['snippet']['channelId']!=m['channel_id']:raise RuntimeError('video_owner_mismatch')
  thumb=(root/m['thumbnail']['name']).resolve(strict=True);thumb.relative_to(root)
  if hashlib.sha256(thumb.read_bytes()).hexdigest()!=m['thumbnail']['sha256']:raise RuntimeError('thumbnail_changed')""")
compile(s,str(p),'exec')
d=root/'backups'/('youtube-google-gate-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
b=d/p.name;b.write_bytes(raw);h=hashlib.sha256(raw).hexdigest()
if hashlib.sha256(b.read_bytes()).hexdigest()!=h:raise RuntimeError('Backup mismatch')
(d/'manifest.json').write_text(json.dumps({'source':str(p),'sha256':h}),encoding='utf-8')
p.write_bytes(s.encode());print('Verified backup',d)
