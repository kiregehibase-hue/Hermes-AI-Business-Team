"""Register a limited interactive task using Windows' native task command."""
import csv,os,subprocess,xml.etree.ElementTree as ET
from datetime import datetime,timedelta,timezone
from pathlib import Path
from youtube_awake_worker import candidates,verify_completed
ROOT=Path(__file__).resolve().parent
NAME='Hermes YouTube Local Production'
def cmd(args):
 return subprocess.run(args,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=45)
def main():
 check=cmd(['schtasks.exe','/Query','/TN',NAME])
 if check.returncode==0:raise RuntimeError('Task already exists. Refusing to replace it.')
 if 'cannot find' not in (check.stderr+check.stdout).lower():raise RuntimeError('Task query failed: '+check.stderr[-500:])
 completed=[(w,ids) for w,s,ids in candidates() if s=='completed']
 if not completed:raise RuntimeError('No completed workflow to verify.')
 for wid,ids in completed:verify_completed(wid,ids)
 who=cmd(['whoami.exe','/user','/fo','csv','/nh'])
 if who.returncode:raise RuntimeError('Unable to identify current user.')
 sid=next(csv.reader(who.stdout.splitlines()))[1]
 if not sid.startswith('S-1-'):raise RuntimeError('Invalid user SID.')
 python=ROOT/'.venv/Scripts/pythonw.exe'
 if not python.is_file():raise RuntimeError('Local pythonw is unavailable.')
 ns='http://schemas.microsoft.com/windows/2004/02/mit/task'
 ET.register_namespace('',ns)
 def node(parent,name,text=None,**attrs):
  x=ET.SubElement(parent,'{'+ns+'}'+name,attrs)
  if text is not None:x.text=str(text)
  return x
 task=ET.Element('{'+ns+'}Task',{'version':'1.4'})
 reg=node(task,'RegistrationInfo');node(reg,'Description','Local YouTube production recovery and integrity checks. No publishing or wake requests.')
 triggers=node(task,'Triggers');tr=node(triggers,'TimeTrigger')
 rep=node(tr,'Repetition');node(rep,'Interval','PT30M');node(rep,'StopAtDurationEnd','false')
 node(tr,'StartBoundary',(datetime.now()+timedelta(minutes=2)).isoformat(timespec='seconds'));node(tr,'Enabled','true')
 principals=node(task,'Principals');principal=node(principals,'Principal',id='Author')
 node(principal,'UserId',sid);node(principal,'LogonType','InteractiveToken');node(principal,'RunLevel','LeastPrivilege')
 settings=node(task,'Settings')
 for key,value in [('MultipleInstancesPolicy','IgnoreNew'),('DisallowStartIfOnBatteries','false'),
  ('StopIfGoingOnBatteries','false'),('StartWhenAvailable','true'),('WakeToRun','false'),
  ('Enabled','true'),('ExecutionTimeLimit','PT4H')]:node(settings,key,value)
 actions=node(task,'Actions',Context='Author');action=node(actions,'Exec')
 node(action,'Command',str(python));node(action,'Arguments','-B "'+str(ROOT/'youtube_awake_worker.py')+'"')
 node(action,'WorkingDirectory',str(ROOT))
 dest=ROOT/'state'/('youtube-task-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.xml')
 with dest.open('xb') as f:f.write(ET.tostring(task,encoding='utf-16',xml_declaration=True))
 create=cmd(['schtasks.exe','/Create','/TN',NAME,'/XML',str(dest)])
 if create.returncode:raise RuntimeError('Task registration failed: '+(create.stderr+create.stdout)[-1000:])
 query=cmd(['schtasks.exe','/Query','/TN',NAME,'/XML'])
 if query.returncode:raise RuntimeError('Registered task could not be queried.')
 xml=ET.fromstring(query.stdout.lstrip('\ufeff'))
 def val(name):
  element=xml.find('.//{'+ns+'}'+name)
  defaults={'WakeToRun':'false','RunLevel':'LeastPrivilege','MultipleInstancesPolicy':'IgnoreNew'}
  return element.text if element is not None else defaults.get(name)

 if val('WakeToRun')!='false' or val('LogonType')!='InteractiveToken' or val('RunLevel')!='LeastPrivilege':
  raise RuntimeError('Registered settings require review.')
 print({'registered':NAME,'interval':'PT30M','wake_to_run':val('WakeToRun'),'logon_type':val('LogonType'),
        'run_level':val('RunLevel'),'multiple_instances':val('MultipleInstancesPolicy'),'xml':str(dest)})
if __name__=='__main__':main()
