from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
ROOT=Path(__file__).resolve().parent
changes={}
p=ROOT/'src/integrations/youtube_scifi_brief.py';raw=p.read_bytes();s=raw.decode()
s+='''

def revise(script,report):
 from integrations.youtube_local_story import revise as clean
 result=clean(script,report)
 for before,after in (
  ('The thought should have made the mystery smaller.','The explanation reduced the possibilities without making the room feel any less empty.'),
  ('The reserve meter was honest about that much.','The reserve meter showed exactly what a reply would cost.'),
  ('For a long while nothing came back.','For a long while nothing came back from the source.')):
  result=result.replace(before,after)
 return result
'''
changes[p]=(raw,s)
p=ROOT/'src/integrations/youtube_local_production.py';raw=p.read_bytes();s=raw.decode()
old='    def revise(self, script, report, research_context=None):\n'
if s.count(old)!=1:raise RuntimeError('Revision anchor mismatch')
s=s.replace(old,old+'        if self.brief is not None: return scifi.revise(script,report)\n')
changes[p]=(raw,s)
d=ROOT/'backups'/('youtube-brief-revision-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
manifest=[]
for i,(p,(raw,s)) in enumerate(changes.items()):
 compile(s,str(p),'exec');b=d/(str(i)+'-'+p.name);b.write_bytes(raw);sha=hashlib.sha256(raw).hexdigest()
 if hashlib.sha256(b.read_bytes()).hexdigest()!=sha:raise RuntimeError('Backup mismatch')
 manifest.append({'source':str(p),'backup':str(b),'sha256':sha})
(d/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
for p,(_,s) in changes.items():p.write_bytes(s.encode())
print('Brief revision installed. Verified backups:',d)
