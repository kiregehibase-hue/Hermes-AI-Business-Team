"""Run an independent open-content research test and save validated evidence."""
import json, hashlib
from pathlib import Path
from datetime import datetime, timezone
from integrations.secure_http_transport import SecureHTTPTransport
from integrations.youtube_research_wikipedia import make_wikipedia_research
from integrations.youtube_research import YouTubeResearchAdapter
from teams.youtube_content import validate_research_result

root=Path(__file__).resolve().parent
request=json.loads((root/'youtube-research-v3.json').read_text(encoding='utf-8'))['request_payload']
topic=request['topic']
discover,extract=make_wikipedia_research(SecureHTTPTransport(),search_query='interstellar radio communication')
result=validate_research_result(YouTubeResearchAdapter(discover,extract).research(topic),topic)
out=root/'state'/('youtube-open-research-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
content=json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8')
with out.open('xb') as f: f.write(content)
print(json.dumps({'status':result['status'],'verification_status':result['verification_status'],
 'discovered':result['discovered_count'],'extracted':result['extracted_count'],
 'sources':[(s['title'],s['attribution_url'],s['license']) for s in result['sources']],
 'path':str(out),'sha256':hashlib.sha256(content).hexdigest()},ensure_ascii=True))
