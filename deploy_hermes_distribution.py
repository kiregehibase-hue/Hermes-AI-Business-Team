"""Install the distribution dispatcher into the existing scheduled worker."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib, json, os, py_compile, shutil

ROOT = Path(__file__).resolve().parent
def digest(data):
    return hashlib.sha256(data).hexdigest()

def main():
    worker = ROOT / 'youtube_autonomous_team.py'
    old = worker.read_bytes()
    before = b'if not args.report:run(c,args.exercise)'
    after = (b'if args.exercise:run(c,True)' + (b'\r\n' if b'\r\n' in old else b'\n')
             + b'   elif not args.report:' + (b'\r\n' if b'\r\n' in old else b'\n')
             + b'    from hermes_daily_distribution import tick' + (b'\r\n' if b'\r\n' in old else b'\n')
             + b'    tick(c)')
    if before not in old and b'from hermes_daily_distribution import tick' in old:
        print('Distribution dispatcher already installed.')
        return
    if old.count(before) != 1:
        raise RuntimeError('Worker entry point differs from the inspected version')
    new = old.replace(before, after)
    compile(new, str(worker), 'exec')
    for name in ('hermes_daily_distribution.py','hermes_platform_adapters.py','hermes_credentials.py'):
        compile((ROOT/name).read_bytes(), name, 'exec')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup = ROOT/'backups'/('hermes-dispatch-'+stamp)
    backup.mkdir(parents=True, exist_ok=False)
    saved = backup/worker.name
    shutil.copy2(worker,saved)
    if digest(saved.read_bytes()) != digest(old):
        raise RuntimeError('Backup verification failed')
    manifest = {'original':str(worker),'backup':str(saved),'sha256_before':digest(old),
                'sha256_after':digest(new),'created_utc':stamp}
    (backup/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    temp = ROOT/('youtube_autonomous_team.dispatch-'+stamp+'.tmp')
    with temp.open('xb') as f:
        f.write(new)
        f.flush()
        os.fsync(f.fileno())
    if worker.read_bytes() != old or digest(temp.read_bytes()) != digest(new):
        raise RuntimeError('Worker changed during installation')
    os.replace(temp,worker)
    if digest(worker.read_bytes()) != digest(new):
        raise RuntimeError('Installed worker verification failed')
    print(json.dumps(manifest))

if __name__ == '__main__':
    main()
