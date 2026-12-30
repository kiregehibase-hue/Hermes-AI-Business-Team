from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
root=Path(__file__).resolve().parent;changes={}
def edit(name,fn):
 p=root/name;raw=p.read_bytes();s=fn(raw.decode());compile(s,str(p),'exec');changes[p]=(raw,s)
def rep(s,a,b):
 if s.count(a)!=1:raise RuntimeError('Unexpected anchor '+a[:75])
 return s.replace(a,b)
def stages(s):
 s=rep(s,'def draft(events):','def draft(events,angle="magnitude"):')
 s=rep(s,' return parts\ndef revise(parts):',''' if angle=='location':
  parts[0]="How far apart are two catalog locations for the same earthquake? We compare three matched USGS and EMSC solutions, starting with the positions and then checking the magnitude estimates."
  parts[4]="The location differences shown on the chart are great circle distances calculated from the two sets of latitude and longitude coordinates. They measure separation between catalog positions, not the size of the earthquake. The two agencies can share station observations, so close agreement does not prove independent measurements. Compare these distances with the time differences before deciding whether two entries describe the same event."
 elif angle!='magnitude':raise ValueError('Unknown editorial angle')
 return parts
def revise(parts):''')
 s=rep(s,'def analyze(parts,events,revision=False):','def analyze(parts,events,revision=False,angle="magnitude"):')
 s=rep(s,' expected=revise(draft(events)) if revision else draft(events)',' expected=revise(draft(events,angle)) if revision else draft(events,angle)')
 s=rep(s," d=jobdir(wid);attempt=task.attempts"," angle=req.get('angle','magnitude')\n if angle not in ('magnitude','location'):raise ValueError('Invalid editorial angle')\n d=jobdir(wid);attempt=task.attempts")
 s=rep(s,"obj={'paragraphs':draft(events)}","obj={'paragraphs':draft(events,angle)}")
 s=rep(s,"obj=analyze(get('script')['paragraphs'],get('research')['events'])","obj=analyze(get('script')['paragraphs'],get('research')['events'],angle=angle)")
 s=rep(s,"obj=analyze(get('script_revision')['paragraphs'],get('research')['events'],True)","obj=analyze(get('script_revision')['paragraphs'],get('research')['events'],True,angle)")
 s=rep(s,"title='Earth Signals | 3 earthquakes compared | '+date","title='Earth Signals | '+('Magnitude' if angle=='magnitude' else 'Location')+' comparison | '+date")
 s=s.replace("analyze(parts,events,True)['passed']","analyze(parts,events,True,angle)['passed']") if s.count("analyze(parts,events,True)['passed']")==2 else s
 # Both production and QA use the same editorial contract.
 if "analyze(parts,events,True)['passed']" in s:raise RuntimeError('Unpatched analysis')
 s=rep(s,'scene_factory=lambda i:art.chart(events,i)','scene_factory=lambda i:art.chart(events,i,angle)')
 return s
def art(s):
 s=rep(s,'def chart(events,index):','def chart(events,index,angle="magnitude"):')
 s=rep(s,' elif index==4:\n  text(',''' elif index==4 and angle=='location':
  text('LOCATION SEPARATION',75,155,5)
  for i,e in enumerate(events):
   y=255+i*110;text('EVENT '+str(i+1),75,y,3)
   v=e['checks']['distance_km'];rect(340,y,int(v*8),22,cyan);text(str(v)+' KM',350+int(v*8),y+30,3,gold)
  text('GREAT CIRCLE DISTANCE',75,635,3,cyan)
 elif index==4:
  text(''')
 return s
edit('src/integrations/youtube_autonomy_stages.py',stages)
edit('src/integrations/youtube_seismic_art.py',art)
d=root/'backups'/('youtube-editorial-angles-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
m=[]
for i,(p,(raw,s)) in enumerate(changes.items()):
 b=d/(str(i)+'-'+p.name);b.write_bytes(raw);h=hashlib.sha256(raw).hexdigest()
 if hashlib.sha256(b.read_bytes()).hexdigest()!=h:raise RuntimeError('Backup mismatch')
 m.append({'source':str(p),'sha256':h,'backup':str(b)})
(d/'manifest.json').write_text(json.dumps(m),encoding='utf-8')
for p,(_,s) in changes.items():p.write_bytes(s.encode())
print('Verified backup',d)
