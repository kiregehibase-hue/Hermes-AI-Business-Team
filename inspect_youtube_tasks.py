import json, sqlite3
from pathlib import Path
db=Path(__file__).resolve().parent/'state'/'tasks.db'
c=sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)
for wid, mapping in c.execute("select workflow_id,stage_task_ids_json from business_workflows"):
 for stage, tid in json.loads(mapping or "{}").items():
  row=c.execute("select status,attempts,last_error from tasks where task_id=?",(tid,)).fetchone()
  checkpoints=[]
  for num, raw in c.execute("select checkpoint_number,payload from task_checkpoints where task_id=? order by checkpoint_number",(tid,)):
   p=json.loads(raw)
   checkpoints.append({"number":num,"keys":sorted(p) if isinstance(p,dict) else [],"status":p.get("status") if isinstance(p,dict) else None})
  print(wid,stage,tid, row, checkpoints)
