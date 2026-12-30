"""Safe, bounded awake-only worker for explicitly registered local story workflows."""
import argparse,hashlib,json,os,sqlite3,subprocess,sys
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'src'))
from integrations.youtube_scifi_brief import supported_request
STAGES=['script','script_analysis','script_revision','script_reanalysis','seo',
        'longform_production','thumbnail_plan','quality_assurance']

def candidates():
 db=ROOT/'state/tasks.db'
 with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as c:
  rows=c.execute("select workflow_id,status,stages_json,request_payload_json,stage_task_ids_json from business_workflows where team_id='youtube_content'").fetchall()
  out=[]
  for wid,status,stages,request,mapping in rows:
   req=json.loads(request or '{}')
   if not supported_request(req) or json.loads(stages)!=STAGES:continue
   ids=json.loads(mapping or '{}')
   if status in ('planned','running'):
    for tid in ids.values():
     task=c.execute('select status,attempts,max_retries from tasks where task_id=?',(tid,)).fetchone()
     if not task or task[0] in ('failed','cancelled','canceled') or (task[0]=='running' and task[1]>=task[2]+1):
      status='recovery_attention';break
   out.append((wid,status,ids))
  return out

def verify_completed(wid,ids):
 from integrations import youtube_quality_assurance as qa
 from integrations import youtube_production as p
 with closing(sqlite3.connect((ROOT/'state/tasks.db').as_uri()+'?mode=ro',uri=True)) as c:
  def checkpoint(stage):
   tid=ids.get(stage)
   row=c.execute('select payload from task_checkpoints where task_id=? order by checkpoint_number desc limit 1',(tid,)).fetchone()
   if not row:raise ValueError('Missing checkpoint: '+stage)
   data=json.loads(row[0])
   if data.get('workflow_id')!=wid or data.get('task_id')!=tid:raise ValueError('Checkpoint identity mismatch')
   return data
  report=checkpoint('quality_assurance')
  qa._verify_artifact(report['artifact'],read=True)
  manifest=checkpoint('longform_production')
  data=json.loads(qa._verify_artifact(manifest['artifact'],read=True))
  qa._verify_artifact(data['video']);qa._verify_artifact(data['subtitles'])
  thumb=checkpoint('thumbnail_plan');qa._verify_artifact(thumb['artifact'])
 return {'status':'verified_completed','workflow_id':wid,'video_sha256':data['video']['sha256']}

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--check',action='store_true');args=ap.parse_args()
 results=[]
 for wid,status,ids in candidates():
  if status=='completed':
   try:results.append(verify_completed(wid,ids))
   except Exception as exc:results.append({'workflow_id':wid,'status':'integrity_attention','error':type(exc).__name__})
  elif status in ('planned','running'):
   if args.check:results.append({'workflow_id':wid,'status':'eligible'});continue
   env=os.environ.copy();env['PYTHONPATH']=str(ROOT/'src');env['PYTHONUTF8']='1';env['PYTHONDONTWRITEBYTECODE']='1'
   r=subprocess.run([sys.executable,'-B','-m','master','workflow','resume',wid],cwd=ROOT,env=env,
                    capture_output=True,text=True,encoding='utf-8',errors='replace')
   try:out=json.loads(r.stdout)
   except ValueError:out={}
   results.append({'workflow_id':wid,'status':out.get('status','command_failed'),'exit_code':r.returncode})
  else:results.append({'workflow_id':wid,'status':'blocked','workflow_status':status})
 report={'time':datetime.now(timezone.utc).isoformat(),'results':results,'external_actions':False}
 if not args.check:
  folder=ROOT/'logs';folder.mkdir(exist_ok=True)
  with (folder/'youtube-awake-worker.jsonl').open('a',encoding='utf-8') as f:f.write(json.dumps(report)+'\n')
 print(json.dumps(report))
 return 1 if any(r['status'] in ('integrity_attention','command_failed','worker_failed') for r in results) else 0

if __name__=='__main__':raise SystemExit(main())
