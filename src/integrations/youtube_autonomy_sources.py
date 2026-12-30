"""Open seismic catalog discovery and conservative cross-catalog verification."""
import hashlib,json,math,urllib.request,urllib.error
from datetime import datetime,timedelta,timezone
from urllib.parse import urlencode
USGS='https://earthquake.usgs.gov'
EMSC='https://www.seismicportal.eu'
FEED=USGS+'/earthquakes/feed/v1.0/summary/4.5_week.geojson'
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):return None
def fetch(url):
 if not (url==FEED or url.startswith(USGS+'/fdsnws/event/1/query?') or url.startswith(EMSC+'/fdsnws/event/1/query?')):
  raise ValueError('Endpoint not allowed')
 req=urllib.request.Request(url,headers={'User-Agent':'HermesOpenScience/1.0','Accept':'application/json'})
 import time
 for attempt in range(3):
  try:
   with urllib.request.build_opener(NoRedirect).open(req,timeout=25) as r:
    raw=r.read(16*1024*1024+1)
   break
  except urllib.error.HTTPError as exc:
   if exc.code not in (429,500,502,503,504) or attempt==2:raise
   time.sleep(2**(attempt+1))
  except (urllib.error.URLError,TimeoutError,ConnectionError):
   if attempt==2:raise
   time.sleep(2**(attempt+1))
 if len(raw)>16*1024*1024:raise ValueError('Response exceeds limit')
 return json.loads(raw),hashlib.sha256(raw).hexdigest()
def stamp(value):
 if isinstance(value,(int,float)) and not isinstance(value,bool):return datetime.fromtimestamp(value/1000,timezone.utc)
 return datetime.fromisoformat(value.replace('Z','+00:00')).astimezone(timezone.utc)
def distance(a,b):
 lat1,lon1,lat2,lon2=map(math.radians,(a['lat'],a['lon'],b['lat'],b['lon']))
 h=math.sin((lat2-lat1)/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
 return 12742*math.asin(min(1,math.sqrt(h)))
def usgs_record(f):
 p=f['properties'];lon,lat,_=f['geometry']['coordinates'][:3]
 return {'id':f['id'],'time':stamp(p['time']).isoformat(),'lat':lat,'lon':lon,'mag':p['mag'],
         'mag_type':p.get('magType'),'place':p['place'],'status':p.get('status'),'type':p.get('type'),
         'tsunami':p.get('tsunami'),'network':p.get('net'),'sources':p.get('sources',''),
         'url':p.get('url')}
def emsc_record(f):
 p=f['properties'];return {'id':f['id'],'time':stamp(p['time']).isoformat(),'lat':p['lat'],'lon':p['lon'],
  'mag':p['mag'],'mag_type':p.get('magtype'),'authority':p.get('auth'),'catalog':p.get('source_catalog'),
  'event_type':p.get('evtype')}
def compatible(a,b):
 try:
  if (a['status']!='reviewed' or a['type']!='earthquake' or a['tsunami']!=0 or a['network']!='us'
      or 'emsc' in str(a['sources']).lower() or b['authority']!='EMSC' or b['event_type']!='ke'
      or not 4.5<=float(a['mag'])<6 or not 4<=float(b['mag'])<6.5):return False
  return (abs((stamp(a['time'])-stamp(b['time'])).total_seconds())<=35 and distance(a,b)<=80
          and abs(float(a['mag'])-float(b['mag']))<=0.4)
 except (KeyError,ValueError,TypeError,OverflowError):return False
def eligible(a,now):
 try:
  age=(now-stamp(a['time'])).total_seconds()/86400
  place=a['place'].lower()
  return 2<=age<=28 and any(w in place for w in ('ridge','rise','ocean','south sandwich islands region','southeast indian','pacific-antarctic'))
 except (KeyError,TypeError,ValueError):return False
def emsc_query(start,end):
 return EMSC+'/fdsnws/event/1/query?'+urlencode({'format':'json','starttime':start.strftime('%Y-%m-%dT%H:%M:%S'),
  'endtime':end.strftime('%Y-%m-%dT%H:%M:%S'),'minmag':4,'limit':1000})
def discover(now=None):
 now=now or datetime.now(timezone.utc)
 u,uh=fetch(FEED);e,eh=fetch(emsc_query(now-timedelta(days=7),now))
 others=[]
 for f in e.get('features',[]):
  try:others.append(emsc_record(f))
  except (KeyError,TypeError,ValueError):continue
 matches=[]
 for f in u.get('features',[]):
  try:
   a=usgs_record(f)
   if not eligible(a,now):continue
   bs=[b for b in others if compatible(a,b)]
   if len(bs)==1:matches.append((a,bs[0]))
  except (KeyError,TypeError,ValueError):continue
 matches.sort(key=lambda x:(-float(x[0]['mag']),x[0]['time']))
 return {'matches':matches,'usgs_response_sha256':uh,'emsc_response_sha256':eh,'checked_at':now.isoformat()}
def verify(event_id,now=None):
 now=now or datetime.now(timezone.utc)
 if not isinstance(event_id,str) or not event_id.isalnum() or len(event_id)>40:raise ValueError('Invalid event ID')
 uurl=USGS+'/fdsnws/event/1/query?'+urlencode({'format':'geojson','eventid':event_id})
 data,uh=fetch(uurl)
 if data.get('id')!=event_id:raise ValueError('USGS identity mismatch')
 a=usgs_record(data)
 if not eligible(a,now):raise ValueError('Event outside selection policy')
 t=stamp(a['time']);eurl=emsc_query(t-timedelta(seconds=60),t+timedelta(seconds=60))
 edata,eh=fetch(eurl);matches=[]
 for f in edata.get('features',[]):
  try:
   b=emsc_record(f)
   if compatible(a,b):matches.append(b)
  except (KeyError,TypeError,ValueError):continue
 if len(matches)!=1:raise ValueError('Independent catalog match missing or ambiguous')
 b=matches[0]
 return {'passed':True,'usgs':a,'emsc':b,'checked_at':now.isoformat(),
   'sources':[{'url':uurl,'sha256':uh,'license':'USGS public domain data','credit':'USGS Earthquake Hazards Program'},
              {'url':eurl,'sha256':eh,'license':'CC BY 4.0','credit':'EMSC-CSEM SeismicPortal https://www.seismicportal.eu',
               'license_url':'https://creativecommons.org/licenses/by/4.0/'}],
   'checks':{'time_difference_seconds':abs((stamp(a['time'])-stamp(b['time'])).total_seconds()),
             'distance_km':round(distance(a,b),2),'magnitude_difference':round(abs(a['mag']-b['mag']),2)},
   'limitation':'Independent catalog solutions can share station observations.'}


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
