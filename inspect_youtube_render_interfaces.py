from pathlib import Path
import ast
root=Path.home()/'HermesResearch'/'youtube-viral-bot'
for filename in ('src/pipeline.py','src/remotion_bridge.py','src/video_editor.py','src/video_optimizer.py','src/viral_bot.py'):
 p=root/filename
 tree=ast.parse(p.read_text(encoding='utf-8-sig'))
 print(filename)
 for node in tree.body:
  if isinstance(node,ast.ClassDef):
   print(" ",node.name,[(x.name,ast.unparse(x.args)[:160]) for x in node.body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef))])
  elif isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
   print(" ",node.name,ast.unparse(node.args)[:160])
