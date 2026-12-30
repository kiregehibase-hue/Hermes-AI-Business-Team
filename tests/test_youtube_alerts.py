import json,sys,tempfile,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import youtube_autonomous_team as loop
class AlertTests(unittest.TestCase):
 def test_local_alert_is_durable_and_deduplicated(self):
  with tempfile.TemporaryDirectory() as d,patch.object(loop,'BASE',Path(d)):
   with closing(loop.db()) as c:
    loop.incident(c,'self_test','simulated worker failure')
    loop.incident(c,'self_test','simulated worker failure')
    self.assertEqual(c.execute('select count(*) from incidents').fetchone()[0],1)
    lines=(Path(d)/'failure-alerts.jsonl').read_text(encoding='utf-8').splitlines()
    self.assertEqual(len(lines),1)
    self.assertEqual(json.loads(lines[0])['kind'],'self_test')
