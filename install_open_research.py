"""Install open-content research wiring with verified backups."""
from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
root=Path(__file__).resolve().parent
stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
backup=root/'backups'/('youtube-open-wiring-'+stamp)
backup.mkdir(parents=True,exist_ok=False)
changes={}
def once(s,a,b):
 if s.count(a)!=1: raise RuntimeError('Unexpected anchor: '+a[:70])
 return s.replace(a,b,1)
p='src/integrations/youtube_research_runtime.py'
raw=(root/p).read_bytes();s=raw.decode('utf-8');n='\r\n' if '\r\n' in s else '\n'
s=once(s,'from integrations.youtube_research_crossref import',
       'from integrations.youtube_research_wikipedia import make_wikipedia_research'+n+'from integrations.youtube_research_crossref import')
s=once(s,'    discovery_provider: str = "crossref",','    discovery_provider: str = "crossref",'+n+'    search_query: str | None = None,')
s=once(s,'    if discovery_provider == "crossref":','    if discovery_provider == "wikipedia":'+n+'        discover_sources, extract_source = make_wikipedia_research(transport, search_query=search_query)'+n+'    elif discovery_provider == "crossref":')
s=once(s,'    extract_source = make_extract_source(transport)','    if discovery_provider != "wikipedia":'+n+'        extract_source = make_extract_source(transport)')
changes[p]=(raw,s)
p='src/master/cli.py'
raw=(root/p).read_bytes();s=raw.decode('utf-8');n='\r\n' if '\r\n' in s else '\n'
s=once(s,'    adapter = build_youtube_research_adapter()',n.join([
'    request = context.workflow_request_payload() if callable(getattr(context, "workflow_request_payload", None)) else None',
'    query = request.get("research_query") if isinstance(request, dict) else None',
'    adapter = build_youtube_research_adapter(discovery_provider="wikipedia", search_query=query)']))
changes[p]=(raw,s)
manifest={}
for p,(raw,s) in changes.items():
 compile(s.lstrip('\ufeff'),p,'exec')
 dst=backup/p;dst.parent.mkdir(parents=True,exist_ok=True);dst.write_bytes(raw)
 digest=hashlib.sha256(raw).hexdigest()
 if hashlib.sha256(dst.read_bytes()).hexdigest()!=digest: raise RuntimeError('Backup verification failed')
 manifest[p]=digest
(backup/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
for p,(_,s) in changes.items(): (root/p).write_bytes(s.encode('utf-8'))
print('Installed open-content research wiring. Verified backup:',backup)
