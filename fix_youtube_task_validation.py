from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
root=Path(__file__).resolve().parent
p=root/'register_youtube_task_native.py';raw=p.read_bytes();s=raw.decode()
old=" def val(name):return xml.find('.//{'+ns+'}'+name).text"
new=""" def val(name):
  element=xml.find('.//{'+ns+'}'+name)
  defaults={'WakeToRun':'false','RunLevel':'LeastPrivilege','MultipleInstancesPolicy':'IgnoreNew'}
  return element.text if element is not None else defaults.get(name)
"""
if s.count(old)!=1:raise RuntimeError('Unexpected task validation anchor')
s=s.replace(old,new);compile(s,str(p),'exec')
d=root/'backups'/('youtube-task-validation-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
b=d/p.name;b.write_bytes(raw);sha=hashlib.sha256(raw).hexdigest()
if hashlib.sha256(b.read_bytes()).hexdigest()!=sha:raise RuntimeError('Backup mismatch')
(d/'manifest.json').write_text(json.dumps({'source':str(p),'sha256':sha}),encoding='utf-8')
p.write_bytes(s.encode())
print('Task validation handles omitted Windows defaults. Backup:',d)
