from pathlib import Path
r=Path.home()/'HermesResearch'/'youtube-viral-bot'
for folder in ('scripts','assets/background_music'):
 p=r/folder
 if not p.is_dir(): continue
 for f in sorted(p.iterdir()):
  if not f.is_file() or any(s in f.name.lower() for s in ('.bak','backup','before-','token','secret')): continue
  if folder=='scripts' and f.suffix.lower() in ('.json','.txt','.md') and f.stat().st_size < 2000000:
   text=f.read_text(encoding='utf-8-sig',errors='replace').casefold()
   if 'last signal from earth' in text: print('MATCH',f.relative_to(r).as_posix())
  elif folder!='scripts' and f.suffix.lower() in ('.mp3','.wav','.m4a'):
   print('AUDIO',f.relative_to(r).as_posix(),f.stat().st_size)
