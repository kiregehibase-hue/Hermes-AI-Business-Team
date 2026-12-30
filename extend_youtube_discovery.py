from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
root=Path(__file__).resolve().parent;changes={}
def edit(name,fn):
 p=root/name;raw=p.read_bytes();s=fn(raw.decode());compile(s,str(p),'exec');changes[p]=(raw,s)
def rep(s,a,b):
 if s.count(a)!=1:raise RuntimeError('Unexpected anchor '+a[:80])
 return s.replace(a,b)
def sources(s):
 s=rep(s,'return 2<=age<=6 and any','return 2<=age<=28 and any')
 return s+"""

def discover_archive(now=None):
 # Separate weekly queries avoid truncated catalogs and bound request sizes.
 now=now or datetime.now(timezone.utc)
 start=now-timedelta(days=28);end=now-timedelta(days=7)
 url=USGS+'/fdsnws/event/1/query?'+urlencode({'format':'geojson','starttime':start.strftime('%Y-%m-%dT%H:%M:%S'),
  'endtime':end.strftime('%Y-%m-%dT%H:%M:%S'),'minmagnitude':4.5,'limit':2000})
 data,uh=fetch(url);others=[];hashes=[]
 for offset in (7,14,21):
  end=now-timedelta(days=offset);start=end-timedelta(days=7)
  page,h=fetch(emsc_query(start,end));hashes.append(h)
  for f in page.get('features',[]):
   try:others.append(emsc_record(f))
   except (KeyError,TypeError,ValueError):continue
 matches=[]
 for f in data.get('features',[]):
  try:
   a=usgs_record(f)
   if not eligible(a,now):continue
   bs=[b for b in others if compatible(a,b)]
   if len(bs)==1:matches.append((a,bs[0]))
  except (KeyError,TypeError,ValueError):continue
 matches.sort(key=lambda x:(-float(x[0]['mag']),x[0]['time']))
 return {'matches':matches,'usgs_response_sha256':uh,'emsc_response_sha256':hashes,'checked_at':now.isoformat()}
"""
def loop(s):
 old="""  discovery=sources.discover();angle=choose_angle(c);ids=select(c,discovery['matches'],angle)
  if ids:reserve(c,ids,angle,False)"""
 new="""  discovery=sources.discover();angle=choose_angle(c);ids=select(c,discovery['matches'],angle)
  if not ids:
   last=cached(c,'archive_checked')
   if not last or now()-datetime.fromisoformat(last['at'])>=timedelta(hours=12):
    archive=sources.discover_archive()
    cache(c,'archive_checked',{'at':iso(),'matches':len(archive['matches'])})
    ids=select(c,archive['matches'],angle)
  if ids:reserve(c,ids,angle,False)"""
 return rep(s,old,new)
edit('src/integrations/youtube_autonomy_sources.py',sources)
edit('youtube_autonomous_team.py',loop)
d=root/'backups'/('youtube-archive-discovery-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
m=[]
for i,(p,(raw,s)) in enumerate(changes.items()):
 b=d/(str(i)+'-'+p.name);b.write_bytes(raw);h=hashlib.sha256(raw).hexdigest()
 if hashlib.sha256(b.read_bytes()).hexdigest()!=h:raise RuntimeError('Backup mismatch')
 m.append({'source':str(p),'backup':str(b),'sha256':h})
(d/'manifest.json').write_text(json.dumps(m),encoding='utf-8')
for p,(_,s) in changes.items():p.write_bytes(s.encode())
print('Verified backup',d)
