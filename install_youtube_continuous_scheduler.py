"""Register and verify an interactive, non-waking Windows task."""
import csv,json,os,sqlite3,subprocess,time,xml.etree.ElementTree as ET
from contextlib import closing
from datetime import datetime,timedelta,timezone
from pathlib import Path
import youtube_autonomous_team as loop
ROOT=Path(__file__).resolve().parent
NAME='Hermes YouTube Autonomous Team'
NS='http://schemas.microsoft.com/windows/2004/02/mit/task'
def cmd(args):
 return subprocess.run(args,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=45,
                       creationflags=subprocess.CREATE_NO_WINDOW)
def main():
 q=cmd(['schtasks.exe','/Query','/TN',NAME])
 if q.returncode==0:raise RuntimeError('Task already exists; refusing replacement')
 if 'cannot find' not in (q.stdout+q.stderr).lower():raise RuntimeError('Task query failed')
 with closing(loop.db()) as c:
  if not loop.cached(c,'editorial_v2_exercised'):raise RuntimeError('Launch exercise not verified')
  if c.execute("select count(*) from jobs where dry=1 and state='dry_completed'").fetchone()[0]<2:
   raise RuntimeError('Repeated dry runs missing')
  loop.cache(c,'launch_hold',True)
  previous=loop.cached(c,'last_tick') or {}
 sid=next(csv.reader(cmd(['whoami.exe','/user','/fo','csv','/nh']).stdout.splitlines()))[1]
 if not sid.startswith('S-1-'):raise RuntimeError('User SID unavailable')
 python=ROOT/'.venv/Scripts/pythonw.exe'
 if not python.is_file():raise RuntimeError('Python unavailable')
 ET.register_namespace('',NS)
 def node(parent,name,text=None,**attrs):
  x=ET.SubElement(parent,'{'+NS+'}'+name,attrs)
  if text is not None:x.text=str(text)
  return x
 task=ET.Element('{'+NS+'}Task',{'version':'1.4'})
 reg=node(task,'RegistrationInfo');node(reg,'Description','Autonomous YouTube team, open data only, limited interactive worker.')
 tr=node(node(task,'Triggers'),'TimeTrigger')
 rep=node(tr,'Repetition');node(rep,'Interval','PT30M');node(rep,'StopAtDurationEnd','false')
 node(tr,'StartBoundary',(datetime.now()+timedelta(minutes=2)).isoformat(timespec='seconds'));node(tr,'Enabled','true')
 pr=node(node(task,'Principals'),'Principal',id='Author')
 node(pr,'UserId',sid);node(pr,'LogonType','InteractiveToken');node(pr,'RunLevel','LeastPrivilege')
 settings=node(task,'Settings')
 for k,v in [('MultipleInstancesPolicy','IgnoreNew'),('DisallowStartIfOnBatteries','false'),
   ('StopIfGoingOnBatteries','false'),('StartWhenAvailable','true'),('WakeToRun','false'),
   ('Enabled','true'),('ExecutionTimeLimit','PT4H')]:node(settings,k,v)
 action=node(node(task,'Actions',Context='Author'),'Exec')
 node(action,'Command',str(python));node(action,'Arguments','-B "'+str(ROOT/'youtube_autonomous_team.py')+'" --tick')
 node(action,'WorkingDirectory',str(ROOT))
 dest=loop.BASE/('scheduler-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.xml')
 with dest.open('xb') as f:f.write(ET.tostring(task,encoding='utf-16',xml_declaration=True))
 created=cmd(['schtasks.exe','/Create','/TN',NAME,'/XML',str(dest)])
 if created.returncode:raise RuntimeError('Task registration failed; launch remains held')
 q=cmd(['schtasks.exe','/Query','/TN',NAME,'/XML'])
 if q.returncode:raise RuntimeError('Task query failed; launch remains held')
 xml=ET.fromstring(q.stdout.lstrip('\ufeff'));ns={'t':NS}
 def val(path,default=None):
  x=xml.find(path,ns);return x.text if x is not None else default
 if (val('t:Principals/t:Principal/t:LogonType')!='InteractiveToken'
     or val('t:Principals/t:Principal/t:RunLevel','LeastPrivilege')!='LeastPrivilege'
     or val('t:Settings/t:WakeToRun','false')!='false'
     or val('t:Triggers/t:TimeTrigger/t:Repetition/t:Interval')!='PT30M'
     or val('t:Settings/t:MultipleInstancesPolicy','IgnoreNew')!='IgnoreNew'):
  raise RuntimeError('Task settings mismatch; launch remains held')
 # Wait for the real time trigger, with publishing held throughout.
 deadline=time.monotonic()+240
 while time.monotonic()<deadline:
  with closing(loop.db()) as c:
   tick=loop.cached(c,'last_tick') or {};dash=loop.cached(c,'dashboard') or {}
   if (tick.get('at','')>previous.get('at','') and tick.get('mode')=='scheduled'
       and dash.get('updated','')>=tick['at']):
    loop.cache(c,'scheduler_verified',{'at':loop.iso(),'task':NAME,'tick':tick['at'],
      'interactive':True,'wake_to_run':False,'interval_minutes':30})
    loop.cache(c,'launch_hold',False)
    print(json.dumps({'status':'verified_and_enabled','task':NAME,'tick':tick,'launch_hold':False}))
    return
  time.sleep(5)
 raise RuntimeError('Scheduled tick not observed; launch remains held')
if __name__=='__main__':main()
