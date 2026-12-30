from pathlib import Path
import re
root=Path.home()/'HermesResearch'/'youtube-viral-bot'
for p in sorted((root/'tests').glob('test_*.py')):
 print(p.name)
 for i,line in enumerate(p.read_text(encoding='utf-8-sig').splitlines(),1):
  if re.search(r'(https?://|requests\.|urlopen|subprocess\.|\.write_|open\(|os\.remove|unlink\(|rmtree\(|upload|publish|dotenv)',line,re.I):
   print(" ",i,line.strip()[:180])
for folder in ('exports/final','raw_footage'):
 p=root/folder
 if p.is_dir():
  print("MEDIA",folder,[(x.relative_to(root).as_posix(),x.stat().st_size) for x in sorted(p.iterdir()) if x.is_file() and x.suffix.lower() in ('.mp4','.srt','.mov')][:30])
