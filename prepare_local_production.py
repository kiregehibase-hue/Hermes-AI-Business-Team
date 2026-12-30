import json,sqlite3
from pathlib import Path
from teams.youtube_content import validate_research_result
root=Path(__file__).resolve().parent
db=root/'state/tasks.db'
source='raw-last-signal-earth-open-research-v4-20261227'
with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as c:
 row=c.execute('select stage_task_ids_json,stage_progress_json,request_payload_json from business_workflows where workflow_id=?',(source,)).fetchone()
 ids,progress,request=map(json.loads,row)
 if progress.get('research_brief')!='completed':raise RuntimeError('Research is not completed')
 tid=ids['research_brief']
 status=c.execute('select status from tasks where task_id=?',(tid,)).fetchone()[0]
 if status!='completed':raise RuntimeError('Research task is incomplete')
 checkpoint=json.loads(c.execute('select payload from task_checkpoints where task_id=? order by checkpoint_number desc limit 1',(tid,)).fetchone()[0])
 validate_research_result(checkpoint['research_result'],request['topic'])
 team=json.loads(c.execute("select blueprint_json from team_blueprints where team_id='youtube_content'").fetchone()[0])
stages=['script','script_analysis','script_revision','script_reanalysis','seo','longform_production','thumbnail_plan','quality_assurance']
payload={'schema_version':1,'workflow':'youtube_production','topic':request['topic'],
 'target_duration_minutes':request['target_duration_minutes'],'output_language':request['output_language'],
 'content_mode':'local_original_story','story_profile':'last_signal_v1',
 'research_handoff':{'source_workflow_id':source,'source_task_id':tid}}
spec={'workflow_id':'last-signal-earth-local-production-v1-20261227','objective':'Produce the original local story and verify its artifacts.',
 'team':team,'stages':stages,'request_payload':payload,
 'stage_specs':{s:{'role_id':'production','title':s.replace('_',' ').title(),
  'instructions':'Produce and verify the local original story. No external publishing or spending.',
  'required_capabilities':['youtube:production'],'max_retries':1} for s in stages}}
with (root/'youtube-local-production-v1.json').open('x',encoding='utf-8') as f:json.dump(spec,f,ensure_ascii=False,indent=2)
print('Prepared local production specification from completed research.')
