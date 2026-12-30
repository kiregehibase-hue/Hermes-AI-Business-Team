from pathlib import Path
from datetime import datetime,timezone
import hashlib,json,sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'src'))
from integrations.youtube_scifi_brief import generate,validate_brief
from integrations.youtube_production import _validate_script_text
brief={'title':'The Last Signal From Earth','protagonist':'Iona','setting':'the lunar relay',
       'signal':'three low notes and a high chime','keepsake':'a red cassette recorder',
       'resource':'the reserve charge for the station lights'}
validate_brief(brief)
count=_validate_script_text(generate(brief),9)
changes={}
def edit(relative,transform):
 p=ROOT/relative;raw=p.read_bytes();s=raw.decode();updated=transform(s)
 if updated==s:raise RuntimeError('No change: '+relative)
 compile(updated,str(p),'exec');changes[p]=(raw,updated)
def replace(s,a,b):
 if s.count(a)!=1:raise RuntimeError('Unexpected anchor: '+a[:80])
 return s.replace(a,b)
def brief_support(s):
 return s+'''

def supported_request(req):
 if not isinstance(req,dict) or req.get('workflow')!='youtube_production' or req.get('content_mode')!='local_original_story':
  return False
 if req.get('target_duration_minutes')!=9 or str(req.get('output_language','')).casefold()!='english':
  return False
 topic=req.get('topic')
 if not isinstance(topic,str) or not 1<=len(topic.strip())<=500:return False
 if req.get('story_profile')=='last_signal_v1':return topic.startswith('THE LAST SIGNAL FROM EARTH:')
 if req.get('story_profile')=='scifi_brief_v1':
  try:validate_brief(req.get('story_brief'))
  except ValueError:return False
  return True
 return False
'''
edit('src/integrations/youtube_scifi_brief.py',brief_support)
def production(s):
 s=replace(s,'from integrations import youtube_local_story as story','from integrations import youtube_local_story as story\nfrom integrations import youtube_scifi_brief as scifi')
 s=replace(s,'    def generate_text(self, **kwargs): return story.assemble()',
  "    def __init__(self,brief=None): self.brief=brief\n    def generate_text(self, **kwargs): return scifi.generate(self.brief) if self.brief is not None else story.assemble()")
 start=s.index('    if (not isinstance(raw,dict)')
 end=s.index('    return req',start)
 s=s[:start]+"    if not scifi.supported_request(raw):\n        raise p.YouTubeProductionError('Unsupported local original-story profile.')\n"+s[end:]
 s=replace(s,"    result=p._validate_seo_result({","    raw=context.workflow_request_payload()\n    title=(raw['story_brief']['title']+' | A Sci-Fi Story') if raw.get('story_profile')=='scifi_brief_v1' else 'The Last Signal From Earth | A Sci-Fi Story'\n    description=('An original fictional science-fiction story about a station keeper and a mysterious signal.' if raw.get('story_profile')=='scifi_brief_v1' else 'An original cinematic science-fiction story about a lone station keeper who receives a signal from Earth.')\n    result=p._validate_seo_result({")
 s=replace(s,"'best_title':'The Last Signal From Earth | A Sci-Fi Story'","'best_title':title")
 s=replace(s,"'ranked_titles':['The Last Signal From Earth | A Sci-Fi Story']","'ranked_titles':[title]")
 s=replace(s,"'description':'An original cinematic science-fiction story about a lone station keeper who receives a signal from Earth.\\n\\nBackground reading '+credits","'description':description+'\\n\\nBackground reading '+credits") if False else s
 s=replace(s,"'description':'An original cinematic science-fiction story about a lone station keeper who receives a signal from Earth.","'description':description+'") if False else s
 old="'description':'An original cinematic science-fiction story about a lone station keeper who receives a signal from Earth.\\n\\nBackground reading\\n'+credits"
 s=replace(s,old,"'description':description+'\\n\\nBackground reading\\n'+credits")
 s=replace(s,'    client=LocalStoryClient()',"    raw=context.workflow_request_payload()\n    client=LocalStoryClient(raw.get('story_brief') if raw.get('story_profile')=='scifi_brief_v1' else None)")
 return s
edit('src/integrations/youtube_local_production.py',production)
def worker(s):
 s=replace(s,'from pathlib import Path','from pathlib import Path\nfrom integrations.youtube_scifi_brief import supported_request') if False else s
 start=s.index("   if (req.get('workflow')")
 end=s.index('   ids=json.loads',start)
 return s[:start]+"   if not supported_request(req) or json.loads(stages)!=STAGES:continue\n"+s[end:]
# Import after sys.path initialization.
old=root/'youtube_awake_worker.py'
def worker_with_import(s):
 s=worker(s)
 return replace(s,"sys.path.insert(0,str(ROOT/'src'))","sys.path.insert(0,str(ROOT/'src'))\nfrom integrations.youtube_scifi_brief import supported_request")
edit('youtube_awake_worker.py',worker_with_import)
d=ROOT/'backups'/('youtube-brief-support-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
manifest=[]
for i,(p,(raw,s)) in enumerate(changes.items()):
 b=d/(str(i)+'-'+p.name);b.write_bytes(raw);sha=hashlib.sha256(raw).hexdigest()
 if hashlib.sha256(b.read_bytes()).hexdigest()!=sha:raise RuntimeError('Backup mismatch')
 manifest.append({'source':str(p),'backup':str(b),'sha256':sha})
(d/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
for p,(_,s) in changes.items():p.write_bytes(s.encode())
spec=json.loads((ROOT/'youtube-local-production-v3.json').read_text(encoding='utf-8'))
spec['workflow_id']='last-signal-earth-local-production-v4-20261227'
spec['request_payload'].update(story_profile='scifi_brief_v1',story_brief=brief)
with (ROOT/'youtube-local-production-v4.json').open('x',encoding='utf-8') as f:json.dump(spec,f,indent=2)
print('Brief support installed. Generated words:',count,'Verified backups:',d)
