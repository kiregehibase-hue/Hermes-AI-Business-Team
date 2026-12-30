import subprocess
name='Hermes YouTube Local Production'
try:
 p=subprocess.run(['schtasks.exe','/Query','/TN',name,'/FO','LIST','/V'],capture_output=True,text=True,timeout=30)
 print('exit',p.returncode)
 print(p.stdout[:5000]);print(p.stderr[:1500])
except subprocess.TimeoutExpired:
 print('Task Scheduler query timed out after 30 seconds')
