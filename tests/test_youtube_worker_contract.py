import json,sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from integrations import youtube_local_production as local
import youtube_awake_worker as awake

class WorkerContractTests(unittest.TestCase):
 def test_dict_results_are_serialized(self):
  with patch.object(local,'_execute',return_value={'status':'completed'}):
   self.assertEqual(json.loads(local.execute('stage',None,None,'id'))['status'],'completed')
 def test_string_results_are_preserved(self):
  with patch.object(local,'_execute',return_value='{"status":"completed"}'):
   self.assertEqual(local.execute('stage',None,None,'id'),'{"status":"completed"}')
 def test_failed_tasks_block_automatic_recovery(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);(root/'state').mkdir()
   with closing(sqlite3.connect(root/'state/tasks.db')) as c:
    c.execute('create table business_workflows(workflow_id,status,stages_json,request_payload_json,stage_task_ids_json,team_id)')
    c.execute('create table tasks(task_id,status,attempts,max_retries)')
    req={'workflow':'youtube_production','content_mode':'local_original_story','story_profile':'last_signal_v1',
         'topic':'THE LAST SIGNAL FROM EARTH: test','target_duration_minutes':9,'output_language':'English'}
    c.execute('insert into business_workflows values(?,?,?,?,?,?)',('id','running',json.dumps(awake.STAGES),json.dumps(req),json.dumps({'script':'task'}),'youtube_content'))
    c.execute('insert into tasks values(?,?,?,?)',('task','failed',2,1))
    c.commit()
   with patch.object(awake,'ROOT',root):
    self.assertEqual(awake.candidates()[0][1],'recovery_attention')
 def test_eligible_tasks_remain_eligible(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);(root/'state').mkdir()
   with closing(sqlite3.connect(root/'state/tasks.db')) as c:
    c.execute('create table business_workflows(workflow_id,status,stages_json,request_payload_json,stage_task_ids_json,team_id)')
    c.execute('create table tasks(task_id,status,attempts,max_retries)')
    req={'workflow':'youtube_production','content_mode':'local_original_story','story_profile':'last_signal_v1',
         'topic':'THE LAST SIGNAL FROM EARTH: test','target_duration_minutes':9,'output_language':'English'}
    c.execute('insert into business_workflows values(?,?,?,?,?,?)',('id','running',json.dumps(awake.STAGES),json.dumps(req),json.dumps({'script':'task'}),'youtube_content'))
    c.execute('insert into tasks values(?,?,?,?)',('task','running',1,1))
    c.commit()
   with patch.object(awake,'ROOT',root):
    self.assertEqual(awake.candidates()[0][1],'running')
if __name__=='__main__':unittest.main()
