import urllib.request,json,datetime
from urllib.parse import urlencode
urls=['https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_week.geojson']
now=datetime.datetime.now(datetime.timezone.utc)
q=urlencode({'format':'json','starttime':(now-datetime.timedelta(days=2)).strftime('%Y-%m-%dT%H:%M:%S'),'endtime':now.strftime('%Y-%m-%dT%H:%M:%S'),'minmag':4.5,'limit':30})
urls+=['https://www.seismicportal.eu/fdsnws/event/1/query?'+q,'https://seismicportal.eu/fdsnws/event/1/query?'+q]
for url in urls:
 try:
  req=urllib.request.Request(url,headers={'User-Agent':'HermesResearch/1.0 (open science research)'})
  with urllib.request.urlopen(req,timeout=25) as r: data=json.load(r);print('OK',url.split('?')[0],len(data.get('features',[]))); print(json.dumps(data.get('features',[{}])[0])[:2000])
 except Exception as e:print('ERROR',url.split('?')[0],type(e).__name__,str(e)[:500])
