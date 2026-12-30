"""Install read-only YouTube processing-state checks with verified source backups."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import os

ROOT = Path(__file__).resolve().parent
stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
backup = ROOT / 'backups' / ('youtube-publication-tracking-' + stamp)
backup.mkdir(parents=True)
changes = {}

def replace(text, old, new):
    if text.count(old) != 1:
        raise RuntimeError('Unexpected source anchor: ' + old[:80])
    return text.replace(old, new, 1)

bridge = ROOT / 'youtube_autonomy_google.py'
loop = ROOT / 'youtube_autonomous_team.py'
s = bridge.read_text(encoding='utf-8')
s = replace(s, " if op=='thumbnail':", """ if op=='video_status':
  root=(Path(__file__).resolve().parent/'state'/'youtube-autonomy').resolve()
  manifest=Path(req['manifest']).resolve(strict=True);manifest.relative_to(root)
  m=json.loads(manifest.read_text(encoding='utf-8'))
  if m.get('dry_run') is not False or m.get('qa',{}).get('accepted') is not True:raise RuntimeError('publication_gate_failed')
  items=data.videos().list(part='snippet,status,processingDetails',id=req['video_id']).execute().get('items',[])
  if (len(items)!=1 or items[0]['snippet']['channelId']!=m['channel_id'] or
      ('Hermes reference '+m['workflow_id']) not in items[0]['snippet'].get('description','')):
   raise RuntimeError('video_owner_mismatch')
  return {'status':items[0].get('status',{}),'processing':items[0].get('processingDetails',{})}
 if op=='thumbnail':""")
changes[bridge] = s
s = loop.read_text(encoding='utf-8')
s = replace(s, "state='published' if privacy=='public' else 'uploaded_private'", "state='processing' if privacy=='public' else 'uploaded_private'")
s = replace(s, "('published','publishing','publication_uncertain','uploaded_private')", "('published','processing','publishing','publication_uncertain','uploaded_private')")
s = replace(s, "('planned','running','retry','ready','publishing','publication_uncertain')", "('planned','running','retry','ready','processing','publishing','publication_uncertain')")
s = replace(s, 'def collect(c,config):', """def refresh_publications(c):
 for row in c.execute("select wid,manifest,video_id,state from jobs where state in ('processing','published','uploaded_private') and video_id is not null").fetchall():
  try:
   result=google('video_status',manifest=row['manifest'],video_id=row['video_id'])
   status=result.get('status',{});processing=result.get('processing',{})
   upload=status.get('uploadStatus');progress=processing.get('processingStatus');privacy=status.get('privacyStatus')
   cache(c,'publication_status:'+row['wid'],{'at':iso(),'upload':upload,'processing':progress,'privacy':privacy})
   if upload in ('failed','rejected','deleted') or progress=='failed':
    setjob(c,row['wid'],state='publication_failed',error='YouTube processing failed or video rejected')
    incident(c,'publication_failed',row['wid'])
   elif upload=='processed' or progress=='succeeded':
    state='published' if privacy=='public' else 'uploaded_private' if privacy in ('private','unlisted') else None
    if state and state!=row['state']:setjob(c,row['wid'],state=state,error=None if state=='published' else 'Not public')
   elif row['state']=='published' and privacy in ('private','unlisted'):
    setjob(c,row['wid'],state='uploaded_private',error='Not public')
  except Exception as exc:incident(c,'publication_status_unavailable',row['wid']+' '+type(exc).__name__)
def collect(c,config):""")
s = replace(s, ' # Normal operation creates fresh work, then advances only this team\'s bounded queue.', " if analytics:refresh_publications(c)\n # Normal operation creates fresh work, then advances only this team's bounded queue.")
s = replace(s, 'hours=sum(r[2] for r in target_rows)/60 if daily else None', 'hours=sum(r[2] for r in target_rows)/60 if target_rows else None')
s = replace(s, 'views=sum(r[1] for r in target_rows) if daily else None', 'views=sum(r[1] for r in target_rows) if target_rows else None')
s = replace(s, "('dry_completed','ready','published','uploaded_private')", "('dry_completed','ready','processing','published','uploaded_private')")
changes[loop] = s
manifest = {}
for path, content in changes.items():
    compile(content, str(path), 'exec')
    original = path.read_bytes()
    saved = backup / path.name
    saved.write_bytes(original)
    digest = hashlib.sha256(original).hexdigest()
    if hashlib.sha256(saved.read_bytes()).hexdigest() != digest:
        raise RuntimeError('Backup verification failed')
    manifest[path.name] = digest
(backup / 'sha256.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
for path, content in changes.items():
    temp = path.with_suffix('.launch-new')
    temp.write_text(content, encoding='utf-8')
    os.replace(temp, path)
print('Installed; verified backups:', backup)
