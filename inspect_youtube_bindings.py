import json,sqlite3,hashlib
from pathlib import Path
p=Path(__file__).resolve().parent/'state'/'tasks.db'
c=sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)
for wid, specs, req, ids in c.execute('select workflow_id,stage_specs_json,request_payload_json,stage_task_ids_json from business_workflows'):
 specs,req,ids=[json.loads(x or '{}') for x in (specs,req,ids)]
 for stage,tid in ids.items():
  row=c.execute('select description,result,assigned_agent,required_capabilities from tasks where task_id=?',(tid,)).fetchone()
  if not row: continue
  desc,result,agent,caps=row
  try: d=json.loads(desc); d={'type':type(d).__name__,'keys':sorted(d) if isinstance(d,dict) else []}
  except Exception: d={'type':'text','equals_spec_instructions':desc==specs.get(stage,{}).get('instructions'),'length':len(desc or '')}
  try: r=json.loads(result); r={'type':type(r).__name__,'keys':sorted(r) if isinstance(r,dict) else [],'status':r.get('status') if isinstance(r,dict) else None}
  except Exception: r={'type':'text'}
  print(wid,stage,'description',d,'result',r,'agent',agent,'caps',caps,'request',sorted(req))
