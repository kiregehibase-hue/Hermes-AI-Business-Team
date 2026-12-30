"""Exercise the registered local-only scheduled worker and verify its log."""
import subprocess,time,json
from pathlib import Path
root=Path(__file__).resolve().parent
log=root/'logs/youtube-awake-worker.jsonl'
before=log.stat().st_size if log.exists() else 0
name='Hermes YouTube Local Production'
p=subprocess.run(['schtasks.exe','/Run','/TN',name],capture_output=True,text=True,timeout=45)
if p.returncode:raise RuntimeError('Task start failed: '+p.stderr[-500:])
end=time.monotonic()+120
while time.monotonic()<end:
 if log.exists() and log.stat().st_size>before:
  with log.open(encoding='utf-8') as f:record=json.loads(f.readlines()[-1])
  if record.get('external_actions') is not False:raise RuntimeError('Unexpected worker actions.')
  if not any(r.get('status')=='verified_completed' for r in record['results']):raise RuntimeError('Completed workflow was not verified.')
  print(json.dumps({'scheduled_worker':'passed','report':record}));break
 time.sleep(2)
else:raise RuntimeError('Scheduled worker did not write its log within 120 seconds.')
