import sqlite3,json
from pathlib import Path
db=Path(__file__).resolve().parent/'state/tasks.db'
with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as c:
 row=c.execute("select status,stage_progress_json,stage_task_ids_json from business_workflows where workflow_id=?",('last-signal-earth-local-production-v1-20261227',)).fetchone()
 if row:
  print('WORKFLOW',row[0],row[1])
  for stage,tid in json.loads(row[2]).items():
   print(stage,c.execute('select status,attempts,last_error,lease_expires_at from tasks where task_id=?',(tid,)).fetchone())
