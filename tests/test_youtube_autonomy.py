"""Unit tests use synthetic fixtures only. They never invoke publishing."""
import unittest,sys,tempfile,sqlite3,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import youtube_autonomous_team as loop
from integrations import youtube_autonomy_sources as s
from integrations import youtube_autonomy_stages as st
from integrations import youtube_seismic_art as art
from unittest.mock import patch
def fixture(i=0):
 a={'id':'usfixture'+str(i),'time':'2026-12-23T01:00:00+00:00','lat':-40+i,'lon':20+i,'mag':5.0+i*.1,
    'status':'reviewed','type':'earthquake','tsunami':0,'network':'us','sources':',us,','place':'Ocean Ridge '+str(i),'url':'https://earthquake.usgs.gov/fixture'}
 b={'id':'emsc'+str(i),'time':a['time'],'lat':a['lat']+.01,'lon':a['lon'],'mag':a['mag'],
    'authority':'EMSC','event_type':'ke'}
 return {'passed':True,'usgs':a,'emsc':b,'checks':{'distance_km':1.1,'time_difference_seconds':0,'magnitude_difference':0},
         'sources':[{'sha256':'a'*64},{'sha256':'b'*64}]}
class Tests(unittest.TestCase):
 def test_cross_catalog_guard(self):
  e=fixture();self.assertTrue(s.compatible(e['usgs'],e['emsc']))
  self.assertFalse(s.compatible(e['usgs'],dict(e['emsc'],authority='USGS')))
  self.assertFalse(s.compatible(dict(e['usgs'],sources=',emsc,'),e['emsc']))
  self.assertFalse(s.compatible(e['usgs'],dict(e['emsc'],mag=6)))
 def test_scripts_and_revision(self):
  events=[fixture(i) for i in range(3)]
  for angle in ('magnitude','location'):
   draft=st.draft(events,angle);rev=st.revise(draft)
   self.assertTrue(st.analyze(draft,events,angle=angle)['passed'])
   self.assertTrue(st.analyze(rev,events,True,angle)['passed'])
   self.assertNotEqual(draft,rev)
 def test_duplicate_rejected(self):
  with self.assertRaises(ValueError):st.validate_events([fixture()]*3)
 def test_charts_are_png(self):
  for i in range(6):
   self.assertTrue(art.chart([fixture(j) for j in range(3)],i,'location').startswith(b'\x89PNG'))
 def test_dry_run_cannot_publish(self):
  with self.assertRaises(ValueError):loop.publish(None,{'wid':'test','dry':1}, {}, {})
 def test_reservations_deduplicate(self):
  with tempfile.TemporaryDirectory() as d,patch.object(loop,'BASE',Path(d)):
   c=loop.db()
   try:
    ids=['a','b','c'];loop.reserve(c,ids,'magnitude',True)
    matches=[(dict(id=x,place=x,mag=5,time=x,lat=0,lon=0),{}) for x in ids]
    self.assertEqual(loop.select(c,matches,'magnitude'),[])
   finally:c.close()
 def test_unknown_evidence_rejected(self):
  events=[fixture(i) for i in range(3)];events[0]['passed']=False
  with self.assertRaises(ValueError):st.draft(events)
if __name__=='__main__':unittest.main()
