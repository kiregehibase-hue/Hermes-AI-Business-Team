"""Snapshot files and live SQLite databases before memory optimizations."""
from datetime import datetime, timezone
from pathlib import Path
from contextlib import closing
import hashlib, json, shutil, sqlite3

ROOT=Path(__file__).resolve().parent
FILES=('youtube_autonomous_team.py','hermes_daily_distribution.py',
       'src/integrations/youtube_local_render.py','src/integrations/youtube_background_music.py',
       'src/integrations/youtube_autonomy_stages.py')
DBS=('state/tasks.db','state/youtube-autonomy/operations.db',
     'state/youtube-autonomy/publication-ledger.db','state/content-distribution/distribution.db')

def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

def main():
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    dest=ROOT/'backups'/('hermes-memory-'+stamp);dest.mkdir(parents=True,exist_ok=False)
    records=[]
    for name in FILES:
        src=ROOT/name;out=dest/name;out.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(src,out);sha=digest(src)
        if digest(out)!=sha:raise ValueError('File backup verification failed')
        records.append({'path':name,'sha256':sha,'kind':'file'})
    for name in DBS:
        src=ROOT/name
        if not src.exists():continue
        out=dest/name;out.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(src.as_uri()+'?mode=ro',uri=True)) as a, closing(sqlite3.connect(out)) as b:
            a.backup(b)
            if b.execute('pragma integrity_check').fetchone()[0]!='ok':raise ValueError('Database backup failed')
        records.append({'path':name,'sha256':digest(out),'kind':'sqlite snapshot'})
    (dest/'manifest.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
    print(dest)

if __name__=='__main__':main()
