import unittest
from integrations import youtube_scifi_brief as brief
from integrations.youtube_production import _validate_script_text
BASE={'title':'The Last Signal From Earth','protagonist':'Iona','setting':'the lunar relay',
      'signal':'three low notes and a high chime','keepsake':'a red cassette recorder',
      'resource':'the reserve charge for the station lights'}
def request(b):
 return {'workflow':'youtube_production','content_mode':'local_original_story','story_profile':'scifi_brief_v1',
         'topic':'A fictional signal','target_duration_minutes':9,'output_language':'English','story_brief':b}
class BriefTests(unittest.TestCase):
 def test_generation_and_revision(self):
  from integrations.youtube_local_production import LocalStoryClient
  s=brief.generate(BASE);r=LocalStoryClient(BASE).revise(s,{})
  self.assertNotEqual(s,r)
  self.assertGreaterEqual(_validate_script_text(s,9),1215)
  self.assertGreaterEqual(_validate_script_text(r,9),1215)
  self.assertIn('Iona',s)
 def test_brief_changes_output(self):
  b=dict(BASE,protagonist='Ren')
  self.assertNotEqual(brief.generate(BASE),brief.generate(b))
  self.assertIn('Ren',brief.generate(b))
 def test_rejects_control_characters(self):
  self.assertFalse(brief.supported_request(request(dict(BASE,title='Title\nInjected'))))
 def test_rejects_unknown_fields(self):
  self.assertFalse(brief.supported_request(request(dict(BASE,command='upload'))))
 def test_rejects_unsupported_duration(self):
  self.assertFalse(brief.supported_request(dict(request(BASE),target_duration_minutes=30)))
 def test_accepts_valid_brief(self):
  self.assertTrue(brief.supported_request(request(BASE)))
