import json,sys
sys.path.insert(0,'src')
from integrations import youtube_autonomy_sources as s
d=s.discover();print('matches',len(d['matches']))
for a,b in d['matches'][:5]:
 try:
  v=s.verify(a['id']);print(json.dumps({'id':a['id'],'place':a['place'],'checks':v['checks']}))
 except Exception as e:print('ERROR',a['id'],type(e).__name__,str(e)[:200])
