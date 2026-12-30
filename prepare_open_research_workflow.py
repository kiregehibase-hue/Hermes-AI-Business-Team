import json
from pathlib import Path
root=Path(__file__).resolve().parent
spec=json.loads((root/'youtube-research-v3.json').read_text(encoding='utf-8'))
spec['workflow_id']='raw-last-signal-earth-open-research-v4-20261227'
spec['request_payload']['research_query']='interstellar radio communication'
spec['stage_specs']['research_brief']['instructions']='Collect attributed, open-content background on interstellar radio communication. Treat all extracts as unverified.'
with (root/'youtube-research-v4.json').open('x',encoding='utf-8') as f:
 json.dump(spec,f,ensure_ascii=False,indent=2)
print('Prepared new research workflow; previous checkpoints remain untouched.')
