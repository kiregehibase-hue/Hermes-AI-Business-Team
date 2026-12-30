"""Check real open-data discovery against a snapshot, without production or publishing."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import json, sqlite3
import youtube_autonomous_team as loop

def main():
    root=loop.ROOT/'state'/'hermes-distribution-acceptance'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    root.mkdir(parents=True,exist_ok=False)
    source=loop.BASE/'operations.db'
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src, \
         closing(sqlite3.connect(root/'snapshot.db')) as dst:
        src.backup(dst)
        dst.row_factory=sqlite3.Row
        found=loop.sources.discover()
        angle=loop.choose_angle(dst)
        ids=loop.select(dst,found['matches'],angle)
        if not ids:
            found=loop.sources.discover_archive()
            ids=loop.select(dst,found['matches'],angle)
        if not ids:
            raise RuntimeError('No unused independently matched topic available')
        verified=[loop.sources.verify(i) for i in ids]
        if not all(v.get('passed') is True for v in verified):
            raise RuntimeError('Source verification failed')
        wid=loop.reserve(dst,ids,angle,True)
        evidence={'workflow_id':wid,'dry_run':True,'published':False,'angle':angle,
                  'selected_ids':ids,'verification':verified,'checked_at':loop.iso()}
        (root/'acceptance.json').write_text(json.dumps(evidence,indent=2),encoding='utf-8')
        print(json.dumps({'evidence':str(root/'acceptance.json'),'selected':len(ids),'verified':len(verified),
                          'workflow_created':wid,'published':False}))

if __name__=='__main__':
    main()
