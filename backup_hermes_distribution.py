from pathlib import Path
from datetime import datetime,timezone
import hashlib,json,sqlite3
from contextlib import closing
ROOT=Path(__file__).resolve().parent
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    dest=ROOT/'backups'/('hermes-distribution-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    dest.mkdir(parents=True);manifest={}
    for rel in ('youtube_autonomous_team.py',):
        source=ROOT/rel;target=dest/rel;target.write_bytes(source.read_bytes())
        if digest(source)!=digest(target):raise RuntimeError('Backup mismatch')
        manifest[rel]=digest(target)
    for rel in ('state/tasks.db','state/youtube-autonomy/operations.db',
                'state/youtube-autonomy/publication-ledger.db'):
        source=ROOT/rel
        if not source.exists():continue
        target=dest/rel;target.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as a,closing(sqlite3.connect(target)) as b:
            a.backup(b)
            if b.execute('pragma integrity_check').fetchone()[0]!='ok':raise RuntimeError('Invalid database backup')
        manifest[rel]=digest(target)
    (dest/'sha256.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(dest)
if __name__=='__main__':main()
