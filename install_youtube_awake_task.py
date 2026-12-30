"""Register a limited, interactive Windows task without replacing existing tasks."""
import base64,os,shutil,subprocess
from pathlib import Path
root=Path(__file__).resolve().parent
python=root/'.venv/Scripts/pythonw.exe'
if not python.is_file():python=root/'.venv/Scripts/python.exe'
if not python.is_file():raise RuntimeError('Project Python is unavailable.')
script=r"""$ErrorActionPreference='Stop'
$name='Hermes YouTube Local Production'
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { throw 'Task already exists; refusing to replace it.' }
$identity=[System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action=New-ScheduledTaskAction -Execute $env:HERMES_TASK_PYTHON -Argument ('-B "'+$env:HERMES_TASK_SCRIPT+'"') -WorkingDirectory $env:HERMES_TASK_ROOT
$trigger=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) -RepetitionInterval (New-TimeSpan -Minutes 30)
$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal=New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'Local-only YouTube production recovery and artifact integrity checks. Does not wake the PC or publish.' | Out-Null
$t=Get-ScheduledTask -TaskName $name
@{Name=$t.TaskName;State=[string]$t.State;WakeToRun=$t.Settings.WakeToRun;LogonType=[string]$t.Principal.LogonType;RunLevel=[string]$t.Principal.RunLevel} | ConvertTo-Json
"""
env=os.environ.copy()
env.update(HERMES_TASK_PYTHON=str(python),HERMES_TASK_SCRIPT=str(root/'youtube_awake_worker.py'),HERMES_TASK_ROOT=str(root))
encoded=base64.b64encode(script.encode('utf-16le')).decode()
p=subprocess.run([shutil.which('powershell') or 'powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',encoded],
                 env=env,capture_output=True,text=True,timeout=60)
if p.returncode:raise RuntimeError(p.stderr[-1200:])
print(p.stdout)
