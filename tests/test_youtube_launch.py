import hashlib,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import youtube_upload_recovery as uploads
import youtube_autonomous_team as loop
from integrations import youtube_seismic_editorial as editorial

class Response:
 def __init__(self,status,headers=None,body=None):
  self.status_code=status;self.headers=headers or {};self.body=body or {}
 def json(self):return self.body
class Fake:
 def __init__(self):
  self.posts=0;self.offset=0;self.done=False;self.lose_final=True
 def request(self,method,url,**kw):
  if method=='POST':
   self.posts+=1
   return Response(200,{'Location':'https://www.googleapis.com/upload/youtube/v3/videos?upload_id=fake'})
  content=kw['headers']['Content-Range']
  if content.startswith('bytes */'):
   if self.done:return Response(200,body={'id':'abcdefghijk','status':{'privacyStatus':'public'}})
   return Response(308,{'Range':f'bytes=0-{self.offset-1}'} if self.offset else {})
  self.offset+=len(kw['data'])
  if self.offset>=10:
   self.done=True
   if self.lose_final:
    self.lose_final=False;raise TimeoutError('simulated lost final response')
   return Response(200,body={'id':'abcdefghijk','status':{'privacyStatus':'public'}})
  return Response(308,{'Range':f'bytes=0-{self.offset-1}'})
class LaunchTests(unittest.TestCase):
 def test_resume_after_lost_final_response(self):
  with tempfile.TemporaryDirectory() as d,patch.object(uploads,'CHUNK',4):
   p=Path(d);video=p/'v.mp4';video.write_bytes(b'0123456789')
   f=Fake();ledger=p/'ledger.db'
   with self.assertRaises(TimeoutError):uploads.upload(f,ledger,'wid','sha',video,{},lambda _:None)
   result=uploads.upload(f,ledger,'wid','sha',video,{},lambda _:None)
   self.assertEqual(result['video_id'],'abcdefghijk');self.assertEqual(f.posts,1)
   self.assertEqual(uploads.upload(f,ledger,'wid','sha',video,{},lambda _:None),result)
   with self.assertRaises(ValueError):uploads.upload(f,ledger,'wid','different',video,{},lambda _:None)
 def test_uncertain_initiation_never_reposts(self):
  class Lost:
   def __init__(self):self.posts=0
   def request(self,*a,**kw):self.posts+=1;raise TimeoutError()
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);v=p/'v';v.write_bytes(b'x');f=Lost()
   with self.assertRaises(TimeoutError):uploads.upload(f,p/'l.db','w','s',v,{},lambda _:None)
   with self.assertRaises(RuntimeError):uploads.upload(f,p/'l.db','w','s',v,{},lambda _:None)
   self.assertEqual(f.posts,1)
 def test_session_host_rejected(self):
  for url in ('http://www.googleapis.com/upload/youtube/v3/videos','https://evil.example/upload/youtube/v3/videos'):
   with self.assertRaises(ValueError):uploads.session_url(url)
 def test_originality_similarity(self):
  a=['one two three four five six seven eight']
  self.assertEqual(editorial.similarity(a,a),1)
  self.assertEqual(editorial.similarity(a,['different words with no matching sequence here']),0)
 def test_test_video_never_publishes(self):
  with patch.object(loop,'google') as api:
   with self.assertRaises(ValueError):loop.publish(None,{'wid':'test','dry':1},{},{})
   api.assert_not_called()
if __name__=='__main__':unittest.main()
