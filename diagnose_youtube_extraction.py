"""Diagnose live public-source discovery and extraction without storing article text."""
import json, sqlite3, traceback
from urllib.parse import urlsplit
from pathlib import Path
from datetime import datetime, timezone
from integrations.secure_http_transport import SecureHTTPTransport
from integrations.youtube_research_crossref import make_crossref_discover_sources
from integrations.youtube_research_sources import make_extract_source, _request

root=Path(__file__).resolve().parent
out=root/'logs'/('research-diagnostic-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.jsonl')
out.parent.mkdir(exist_ok=True)
transport=SecureHTTPTransport()
with out.open('x',encoding='utf-8') as log:
 def trace(url,**kw):
  try:
   r=transport(url,**kw)
   log.write(json.dumps({'host':urlsplit(url).hostname,'path':urlsplit(url).path[:180],
      'status':r.status_code,'bytes':len(r.content),'content_type':r.headers.get('Content-Type'),
      'redirect_host':urlsplit(r.headers.get('Location','')).hostname})+'\n');log.flush()
   return r
  except Exception as e:
   log.write(json.dumps({'host':urlsplit(url).hostname,'error':type(e).__name__,'detail':str(e),
                        'cause':type(e.__cause__).__name__ if e.__cause__ else None})+'\n');log.flush();raise
 for query in ('interstellar radio communication','The Last Signal From Earth'):
  try:
   sources=make_crossref_discover_sources(trace)(query,max_results=5)
   log.write(json.dumps({'provider':'crossref','query':query,'sources':[(x['title'],x['url']) for x in sources]})+'\n')
   for src in sources[:3]:
    r=make_extract_source(trace)(src)
    log.write(json.dumps({'source':src['url'],'status':r['fetch_status'],'length':r['content_length'],
                         'reason':r.get('error_reason')})+'\n')
  except Exception as e:
   log.write(json.dumps({'provider':'crossref','error':type(e).__name__,'detail':str(e)})+'\n')
 try:
  r=trace('https://en.wikipedia.org/w/api.php',params={'action':'query','generator':'search',
     'gsrsearch':'interstellar radio communication','gsrlimit':3,'prop':'extracts|info',
     'explaintext':1,'exintro':1,'inprop':'url','format':'json'})
  data=json.loads(r.text)
  pages=data.get('query',{}).get('pages',{})
  log.write(json.dumps({'provider':'wikipedia','pages':[(p.get('title'),len(p.get('extract','')),p.get('fullurl')) for p in pages.values()]})+'\n')
 except Exception as e:
  log.write(json.dumps({'provider':'wikipedia','error':type(e).__name__,'detail':str(e)})+'\n')
print('Diagnostic log:',out)
print(out.read_text(encoding='utf-8'))
