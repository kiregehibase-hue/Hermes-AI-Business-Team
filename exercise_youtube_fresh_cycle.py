"""Discover a new topic and run the existing pipeline in nonpublishing mode."""
import json
from contextlib import closing
import youtube_autonomous_team as loop
def main():
 with loop.exclusive(),closing(loop.db()) as c:
  config=loop.cfg();loop.collect(c,config)
  angle=loop.choose_angle(c)
  found=loop.sources.discover()
  ids=loop.select(c,found['matches'],angle)
  if not ids:
   found=loop.sources.discover_archive()
   ids=loop.select(c,found['matches'],angle)
  if len(ids)!=3:raise RuntimeError('No new unreserved topic available')
  wid=loop.reserve(c,ids,angle,True)
  row=c.execute('select * from jobs where wid=?',(wid,)).fetchone()
  loop.process(c,row,config)
  row=c.execute('select * from jobs where wid=?',(wid,)).fetchone()
  if row['state']!='dry_completed':raise RuntimeError('Fresh production did not complete')
  manifest=json.loads(loop.Path(row['manifest']).read_text(encoding='utf-8'))
  if manifest.get('dry_run') is not True or manifest.get('editorial_version')!=2:
   raise RuntimeError('Invalid dry-run manifest')
  loop.dashboard(c)
  print(json.dumps({'status':'passed','workflow_id':wid,'event_ids':ids,
                    'automatic_selection':True,'new_workflow':True,'published':False}))
if __name__=='__main__':main()
