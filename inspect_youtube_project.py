from pathlib import Path
import os, subprocess, ast
root=Path.home()/'HermesResearch'/'youtube-viral-bot'
skip={'.git','.venv','node_modules','__pycache__','backups','.pytest_cache','exports','logs','models','assets','raw_footage','memory','.next','dist','build'}
print('ROOT',root,root.is_dir())
for base,dirs,files in os.walk(root,followlinks=False):
 dirs[:]=sorted(d for d in dirs if d not in skip and not d.startswith('.'))
 for f in sorted(files):
  if any(x in f.lower() for x in ['.bak','backup','secret','token','credential','.env','before-']): continue
  p=Path(base)/f
  if p.suffix.lower() in {'.py','.ts','.tsx','.js','.json','.md','.yaml','.yml','.toml','.txt'}:
   print(p.relative_to(root),p.stat().st_size)
try:
 r=subprocess.run(['git','-C',str(root),'status','--short','--untracked-files=no'],capture_output=True,text=True,timeout=30)
 print('GIT',r.returncode,r.stdout[:12000],r.stderr[:1000])
except Exception as e: print('GIT ERROR',str(e))
