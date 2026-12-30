import json,sqlite3,subprocess
from contextlib import closing
from pathlib import Path
import youtube_autonomous_team as loop
with closing(loop.db()) as c:
 print(json.dumps({'scheduler_verified':loop.cached(c,'scheduler_verified'),
   'launch_hold':loop.cached(c,'launch_hold'),'last_tick':loop.cached(c,'last_tick'),
   'editorial_v2':loop.cached(c,'editorial_v2_exercised'),
   'dashboard':loop.cached(c,'dashboard'),
   'jobs':[dict(r) for r in c.execute('select wid,dry,state,video_id,error from jobs order by created desc')],
   'incident_count':c.execute('select count(*) from incidents').fetchone()[0]}))
q=subprocess.run(['schtasks.exe','/Query','/TN','Hermes YouTube Autonomous Team','/V','/FO','LIST'],
                 capture_output=True,text=True,timeout=45)
print('Task query exit',q.returncode)
for line in q.stdout.splitlines():
 if line.startswith(('Status:','Last Run Time:','Last Result:','Next Run Time:')):print(line)
