import io,json,sys,tempfile,unittest,urllib.error
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import youtube_autonomous_team as loop
from integrations import youtube_autonomy_sources as sources
class Gates(unittest.TestCase):
 def test_repetitive_video_is_held_before_api_call(self):
  with tempfile.TemporaryDirectory() as d,patch.object(loop,'BASE',Path(d)),patch.object(loop,'google') as api:
   root=Path(d);text=['A unique but identical draft with enough words to compare.']
   old=root/'prior.json';old.write_text(json.dumps({'narration':text}),encoding='utf-8')
   m={'dry_run':False,'channel_id':'channel','editorial_version':2,'narration':text,'qa':{'music_verified':True},'music':{'name':'fixture'}}
   with closing(loop.db()) as c:
    loop.cache(c,'editorial_v2_exercised',True)
    for wid,dry,state in [('test1',1,'dry_completed'),('test2',1,'dry_completed'),
                          ('old',0,'published'),('new',0,'ready')]:
     c.execute('insert into jobs(wid,ids,angle,dry,state,manifest,created,updated) values(?,?,?,?,?,?,?,?)',
               (wid,'[]','magnitude',dry,state,str(old) if wid=='old' else None,loop.iso(),loop.iso()))
    c.commit()
    row=c.execute("select * from jobs where wid='new'").fetchone()
    with patch.object(loop,'final_manifest',return_value=(root/'new.json',m)):
     loop.publish(c,row,{'channel_id':'channel','daily':{'status':'available'}},
                  {'channel_id':'channel','publish_interval_days':2})
    self.assertEqual(c.execute("select state from jobs where wid='new'").fetchone()[0],'held')
    api.assert_not_called()
 def test_transient_source_retry(self):
  class Opener:
   def __init__(self):self.calls=0
   def open(self,*a,**kw):
    self.calls+=1
    if self.calls==1:raise urllib.error.URLError('temporary')
    return io.BytesIO(b'{"features":[]}')
  opener=Opener()
  with patch('urllib.request.build_opener',return_value=opener),patch('time.sleep'):
   result,sha=sources.fetch(sources.FEED)
  self.assertEqual(result,{'features':[]});self.assertEqual(opener.calls,2);self.assertEqual(len(sha),64)
if __name__=='__main__':unittest.main()
