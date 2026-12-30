from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
root=Path(__file__).resolve().parent
p=root/'src/integrations/youtube_seismic_editorial.py';raw=p.read_bytes();s=raw.decode()
anchor=' parts.append(analysis)\n'
addition=""" # Derive a distinct, inspectable observation from the three event locations.
 pairs=[(source.distance(events[i]['usgs'],events[j]['usgs']),i+1,j+1)
        for i in range(3) for j in range(i+1,3)]
 nearest=min(pairs);farthest=max(pairs)
 times=[source.stamp(e['usgs']['time']) for e in events]
 hours=(max(times)-min(times)).total_seconds()/3600
 analysis+=(f' Among the USGS positions, events {nearest[1]} and {nearest[2]} are '
            f'{nearest[0]:.0f} kilometres apart. Events {farthest[1]} and {farthest[2]} '
            f'are {farthest[0]:.0f} kilometres apart. The listed origins span '
            f'{hours:.1f} hours. Those distances compare different events, while the '
            f'catalog differences compare two solutions for one event.')
"""
if s.count(anchor)!=1:raise RuntimeError('Unexpected editorial anchor')
s=s.replace(anchor,addition+anchor);compile(s,str(p),'exec')
d=root/'backups'/('youtube-editorial-analysis-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
b=d/p.name;b.write_bytes(raw);h=hashlib.sha256(raw).hexdigest()
if hashlib.sha256(b.read_bytes()).hexdigest()!=h:raise RuntimeError('Backup mismatch')
(d/'manifest.json').write_text(json.dumps({'source':str(p),'sha256':h}),encoding='utf-8')
p.write_bytes(s.encode());print('Verified backup',d)
