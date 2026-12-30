from pathlib import Path
root=Path.home()/'HermesResearch'/'youtube-viral-bot'
for name in ('remotion-claude-video/src/Root.tsx','remotion-claude-video/src/AIDocumentaryShort.tsx','ace_generate_song.py'):
 print("\nFILE",name)
 print((root/name).read_text(encoding="utf-8-sig")[:10000])
