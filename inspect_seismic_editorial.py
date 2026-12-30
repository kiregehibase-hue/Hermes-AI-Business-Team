import json,sys
from pathlib import Path
sys.path.insert(0,'src')
from integrations import youtube_seismic_editorial as ed
for p in (Path('state/youtube-autonomy/jobs')).glob('*/research.attempt-001.json'):
 e=json.loads(p.read_text())['events']
 for angle in ('magnitude','location'):
  text=ed.revise(ed.generate(e,angle))
  print(p.parent.name,angle,len(' '.join(text).split()),round(ed.similarity(text,ed.generate(e,'location' if angle=='magnitude' else 'magnitude')),3))
