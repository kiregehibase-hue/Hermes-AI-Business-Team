from pathlib import Path
from datetime import datetime,timezone
from contextlib import closing
import hashlib,json,sqlite3
root=Path(__file__).resolve().parent
d=root/'backups'/('youtube-autonomy-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
changes={}
def edit(name,fn):
 p=root/name;raw=p.read_bytes();s=fn(raw.decode());compile(s,str(p),'exec');changes[p]=(raw,s)
def rep(s,a,b):
 if s.count(a)!=1:raise RuntimeError('Unexpected anchor '+a[:90])
 return s.replace(a,b)
def media(s):
 s=rep(s,'def render(texts,folder,identity,heartbeat=None,target_seconds=None):',
       'def render(texts,folder,identity,heartbeat=None,target_seconds=None,scene_factory=None):')
 return rep(s,'image.write_bytes(scene_png(identity,i))','image.write_bytes(scene_factory(i) if scene_factory else scene_png(identity,i))')
def router(s):
 old='        if isinstance(request, dict) and request.get("content_mode") == "local_original_story":'
 new='''        if isinstance(request, dict) and request.get("content_mode") == "autonomous_seismic":
            from integrations.youtube_autonomy_stages import execute
            return execute(stage, task, context, expected_workflow_id)

'''+old
 return rep(s,old,new)
edit('src/integrations/youtube_local_render.py',media)
edit('src/integrations/youtube_production.py',router)
manifest=[]
for i,(p,(raw,s)) in enumerate(changes.items()):
 b=d/(str(i)+'-'+p.name);b.write_bytes(raw);sha=hashlib.sha256(raw).hexdigest()
 if hashlib.sha256(b.read_bytes()).hexdigest()!=sha:raise RuntimeError('Backup mismatch')
 manifest.append({'source':str(p),'backup':str(b),'sha256':sha})
db=root/'state/tasks.db';backup=d/'tasks.db'
with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(backup)) as dst:
 src.backup(dst)
 if dst.execute('pragma integrity_check').fetchone()[0]!='ok':raise RuntimeError('Database backup invalid')
(d/'manifest.json').write_text(json.dumps({'files':manifest,'database_sha256':hashlib.sha256(backup.read_bytes()).hexdigest()}),encoding='utf-8')
for p,(_,s) in changes.items():p.write_bytes(s.encode())
print('Installed autonomy routing. Verified backup',d)
