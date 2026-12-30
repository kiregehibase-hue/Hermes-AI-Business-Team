import json,unittest,subprocess,sys
from types import SimpleNamespace
from unittest.mock import patch
from integrations.youtube_research_wikipedia import make_wikipedia_research
from integrations.youtube_research import YouTubeResearchAdapter
from integrations.youtube_research_sources import SourceIntegrationError
from integrations import youtube_local_story as story
from integrations import youtube_local_render as media
from integrations import youtube_production as production
from teams.youtube_content import validate_research_result

class Response:
 def __init__(self,data,status=200):
  self.text=json.dumps(data);self.content=self.text.encode();self.status_code=status
  self.url='https://en.wikipedia.org/w/api.php';self.headers={}

class OpenResearchTests(unittest.TestCase):
 def setUp(self):
  self.calls=[]
  def transport(url,**kw):
   self.calls.append((url,kw))
   return Response({'query':{'pages':[
     {'pageid':1,'lastrevid':11,'title':'Signal','index':1,'extract':'Actual API fixture text. '*20},
     {'pageid':2,'lastrevid':12,'title':'Ambiguous','index':2,'extract':'x'*300,'pageprops':{'disambiguation':''}},
     {'pageid':3,'lastrevid':13,'title':'Short','index':3,'extract':'short'}]}})
  self.discovery,self.extract=make_wikipedia_research(transport,search_query='radio communication')
 def test_attributed_research_validates(self):
  result=validate_research_result(YouTubeResearchAdapter(self.discovery,self.extract).research('Topic'),'Topic')
  self.assertEqual(result['extracted_count'],1)
  self.assertEqual(result['verification_status'],'not_performed')
  self.assertEqual(result['sources'][0]['revision_id'],11)
  self.assertIn('oldid=11',result['sources'][0]['attribution_url'])
  self.assertEqual(self.calls[0][1]['params']['gsrsearch'],'radio communication')
  self.assertFalse(self.calls[0][1]['allow_redirects'])
  self.assertEqual(len(self.calls),1)
 def test_forged_source_rejected(self):
  sources=self.discovery('Topic')
  forged=dict(sources[0],title='Forged')
  self.assertEqual(self.extract(forged)['fetch_status'],'invalid_url')
 def test_api_error_rejected(self):
  discover,_=make_wikipedia_research(lambda *a,**k:Response({'error':{'code':'bad'}}))
  with self.assertRaises(SourceIntegrationError):discover('Topic')
 def test_short_extract_not_usable(self):
  sources=self.discovery('Topic')
  short=next(s for s in sources if s['title']=='Short')
  self.assertEqual(self.extract(short)['evidence_status'],'not_usable')
 def test_query_limits(self):
  with self.assertRaises(SourceIntegrationError):make_wikipedia_research(lambda:None,search_query='')
  with self.assertRaises(SourceIntegrationError):self.discovery('Topic',6)

class LocalProductionTests(unittest.TestCase):
 def test_story_passes_real_contract_and_revision_changes_text(self):
  script=story.assemble()
  self.assertGreaterEqual(production._validate_script_text(script,9),1215)
  report=production._validate_analysis_report(story.analyze(script))
  self.assertEqual(report['verdict'],'PASS')
  from integrations.youtube_local_production import LocalStoryClient
  revised=LocalStoryClient().revise(script,report)
  self.assertNotEqual(script,revised)
  production._validate_script_text(revised,9)
 def test_captions_are_bounded_and_monotonic(self):
  cues=media.captions('A sentence about a signal. '*20,0,30)
  self.assertEqual(cues[0][0],0);self.assertEqual(cues[-1][1],30)
  self.assertTrue(all(a<b and len(t.splitlines())<=2 for a,b,t in cues))
  self.assertTrue(all(cues[i][1]==cues[i+1][0] for i in range(len(cues)-1)))
 def test_scene_art_is_deterministic_and_original(self):
  a=media.scene_png('identity',0)
  self.assertEqual(a,media.scene_png('identity',0))
  self.assertNotEqual(a,media.scene_png('identity',1))
  self.assertEqual(a[:8],b'\x89PNG\r\n\x1a\n')
 def test_heartbeat_wraps_subprocess(self):
  calls=[]
  r=media.run([sys.executable,'-c','print(42)'],heartbeat=lambda:calls.append(1))
  self.assertEqual(r.stdout.strip(),b'42')
  self.assertGreaterEqual(len(calls),2)
 def test_profile_rejects_unknown_requests(self):
  from integrations.youtube_local_production import check_profile
  ctx=SimpleNamespace(workflow_request_payload=lambda:{'content_mode':'other'})
  with self.assertRaises((production.YouTubeProductionError,AttributeError)):check_profile(ctx)

if __name__=='__main__':unittest.main()
