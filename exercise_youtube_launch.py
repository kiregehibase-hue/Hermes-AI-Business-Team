"""One fresh, automatically selected dry cycle with a real worker interruption."""
import json,os,sqlite3,sys,time,uuid
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
import youtube_autonomous_team as loop

def main():
 with loop.exclusive(),closing(loop.db()) as c:
  config=loop.cfg()
  loop.collect(c,config)
  found=loop.sources.discover()
  ids=loop.select(c,found['matches'],'location')
  reused=False
  if not ids:
   # A dry exercise may reuse catalog events. They remain reserved from live work.
   candidates=[];places=set()
   for a,b in found['matches']:
    if a['place'] not in places:
     candidates.append(a['id']);places.add(a['place'])
    if len(candidates)==3:break
   ids=candidates;reused=True
  if len(ids)!=3:raise RuntimeError('Insufficient verified discovery candidates')
  wid='auto-seismic-'+uuid.uuid4().hex[:24]
  with c:
   c.execute('insert into jobs(wid,ids,angle,dry,state,created,updated) values(?,?,?,?,?,?,?)',
             (wid,json.dumps(ids),'location',1,'planned',loop.iso(),loop.iso()))
   c.executemany('insert or ignore into event_reservations values(?,?)',[(i,wid) for i in ids])
  def row():return c.execute('select * from jobs where wid=?',(wid,)).fetchone()
  os.environ['HERMES_DRY_INTERRUPT_STAGE']='script'
  try:loop.process(c,row(),config)
  finally:os.environ.pop('HERMES_DRY_INTERRUPT_STAGE',None)
  marker=loop.jobdir(wid)/'interrupted-script.marker'
  if not marker.is_file():raise RuntimeError('Worker did not reach interruption point')
  tid=marker.read_text(encoding='utf-8')
  dbpath=loop.ROOT/'state/tasks.db'
  def snapshot():
   with closing(sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True)) as db:
    task=db.execute('select attempts,lease_expires_at,status from tasks where task_id=?',(tid,)).fetchone()
    cp=db.execute('select checkpoint_number,payload from task_checkpoints where task_id=? order by checkpoint_number desc limit 1',(tid,)).fetchone()
    return task,cp
  task,cp=snapshot()
  if not cp or not task[1]:raise RuntimeError('Interrupted lease or checkpoint missing')
  before=cp
  expiry=datetime.fromisoformat(task[1])
  delay=max(0,(expiry-datetime.now(timezone.utc)).total_seconds()+3)
  if delay>330:raise RuntimeError('Unexpected lease duration')
  time.sleep(delay)
  loop.process(c,row(),config)
  after_task,after_cp=snapshot()
  if row()['state']!='dry_completed' or after_task[0]<2 or after_cp!=before:
   raise RuntimeError('Checkpoint recovery not demonstrated')
  manifest=json.loads(Path(row()['manifest']).read_text(encoding='utf-8'))
  if manifest.get('editorial_version')!=2 or manifest.get('dry_run') is not True:
   raise RuntimeError('Editorial gate not demonstrated')
  loop.cache(c,'editorial_v2_exercised',{'wid':wid,'checkpoint_recovered':True,
              'at':loop.iso(),'reused_discovery_evidence':reused})
  print(json.dumps({'status':'passed','workflow_id':wid,'dry_run':True,
       'checkpoint_recovered':True,'attempts':after_task[0],'reused_discovery_evidence':reused,
       'published':False}))
if __name__=='__main__':main()
