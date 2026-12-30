import json,sqlite3
from pathlib import Path
p=Path(__file__).resolve().parent/'state'/'tasks.db'
c=sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)
for team,raw in c.execute("select team_id,blueprint_json from team_blueprints where team_id='youtube_content'"):
 b=json.loads(raw)
 print("BLUEPRINT",team,"roles",[(r.get("role_id"),r.get("capabilities")) for r in b.get("roles",[])])
for a,caps in c.execute("select agent_id,capabilities from team_agents where team_id='youtube_content'"):
 print("AGENT",a,caps)
