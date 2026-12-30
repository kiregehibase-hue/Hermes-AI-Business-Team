import math,unittest
from integrations.youtube_local_render import tempo_plan
from integrations.youtube_production import YouTubeProductionError
class TimingTests(unittest.TestCase):
 def test_target_is_distributed(self):
  tempo,pad,durations=tempo_plan([40,45,35],150)
  self.assertAlmostEqual(sum(durations),150)
  self.assertEqual(pad,.5)
  self.assertTrue(.75<=tempo<=1.35)
 def test_no_target_preserves_durations(self):
  self.assertEqual(tempo_plan([10,20]),(1.,0.,[10,20]))
 def test_unreasonable_slowdown_rejected(self):
  with self.assertRaises(YouTubeProductionError):tempo_plan([10],540)
 def test_invalid_audio_rejected(self):
  with self.assertRaises(YouTubeProductionError):tempo_plan([math.nan],540)
