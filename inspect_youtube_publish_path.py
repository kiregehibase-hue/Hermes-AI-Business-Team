from pathlib import Path
import ast
r=Path.home()/'HermesResearch'/'youtube-viral-bot'
for name in ('src/viral_bot.py','src/youtube_auth.py'):
 s=(r/name).read_text(encoding='utf-8-sig');tree=ast.parse(s)
 print('FILE',name)
 for node in ast.walk(tree):
  if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and any(x in node.name.lower() for x in ('upload','authenticate','credentials')):
   print(ast.get_source_segment(s,node)[:6500])
