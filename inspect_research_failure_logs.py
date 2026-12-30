from pathlib import Path
import sqlite3,json,re
root=Path(__file__).resolve().parent
with sqlite3.connect((root/'state/tasks.db').as_uri()+'?mode=ro',uri=True) as c:
 for row in c.execute("select w.workflow_id,t.status,t.attempts,t.last_error from business_workflows w join tasks t on t.task_id in (select value from json_each(w.stage_task_ids_json)) where w.team_id='youtube_content' order by w.updated_at desc"):
  print('TASK',row)
p=Path.home()/'HermesResearch'/'youtube-viral-bot'/'logs'
if p.is_dir():
 for f in sorted(p.glob('*.log'),key=lambda p:p.stat().st_mtime,reverse=True)[:5]:
  print('LOG',f.name)
  for line in f.read_text(encoding='utf-8',errors='replace').splitlines()[-500:]:
   if re.search(r'(research.*(fail|error|source)|extract.*(fail|error)|crossref)',line,re.I):
    line=re.sub(r'(?i)(api[_-]?key|token|authorization|password)\s*[:=]\s*\S+',r'\1=[redacted]',line)
    print(line[:350])
