import json
import sqlite3
from pathlib import Path
db = Path(__file__).resolve().parent / "state" / "tasks.db"
connection = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
for row in connection.execute("SELECT workflow_id, team_id, status, stages_json, stage_progress_json, stage_specs_json, request_payload_json FROM business_workflows ORDER BY updated_at DESC LIMIT 20"):
    wid, team, status, stages, progress, specs, request = row
    stages, progress, specs, request = [json.loads(x) if x else None for x in (stages, progress, specs, request)]
    print(json.dumps({"workflow": wid, "team": team, "status": status, "stages": stages,
                      "progress": progress, "capabilities": {k: v.get("required_capabilities") for k,v in (specs or {}).items()},
                      "request_keys": sorted(request) if isinstance(request,dict) else []}))
print("SCHEDULES", list(connection.execute("SELECT schedule_id,status,recurrence_kind FROM automation_schedules")))
