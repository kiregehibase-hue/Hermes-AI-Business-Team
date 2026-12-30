"""Read-only validation of the registered local-only scheduled task."""
import subprocess,xml.etree.ElementTree as ET,json
from pathlib import Path
name='Hermes YouTube Local Production'
p=subprocess.run(['schtasks.exe','/Query','/TN',name,'/XML'],capture_output=True,text=True,timeout=45,check=True)
root=ET.fromstring(p.stdout.lstrip('\ufeff'));ns={'t':'http://schemas.microsoft.com/windows/2004/02/mit/task'}
def value(path,default=None):
 x=root.find(path,ns)
 return x.text if x is not None else default
out={'name':name,'wake_to_run':value('t:Settings/t:WakeToRun','false'),
 'start_when_available':value('t:Settings/t:StartWhenAvailable','false'),
 'multiple_instances':value('t:Settings/t:MultipleInstancesPolicy','IgnoreNew'),
 'logon_type':value('t:Principals/t:Principal/t:LogonType'),
 'run_level':value('t:Principals/t:Principal/t:RunLevel','LeastPrivilege'),
 'interval':value('t:Triggers/t:TimeTrigger/t:Repetition/t:Interval'),
 'command':value('t:Actions/t:Exec/t:Command'),
 'arguments':value('t:Actions/t:Exec/t:Arguments'),
 'working_directory':value('t:Actions/t:Exec/t:WorkingDirectory')}
assert out['wake_to_run']=='false' and out['start_when_available']=='true'
assert out['multiple_instances']=='IgnoreNew' and out['logon_type']=='InteractiveToken'
assert out['run_level']=='LeastPrivilege' and out['interval']=='PT30M'
assert Path(out['command']).name.lower()=='pythonw.exe' and 'youtube_awake_worker.py' in out['arguments']
q=subprocess.run(['schtasks.exe','/Query','/TN',name,'/FO','LIST','/V'],capture_output=True,text=True,timeout=45,check=True)
out['scheduler_status']=[line.strip() for line in q.stdout.splitlines() if line.startswith(('Status:','Last Run Time:','Last Result:','Next Run Time:'))]
print(json.dumps(out))
