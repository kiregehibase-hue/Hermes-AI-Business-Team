from pathlib import Path
from datetime import datetime,timezone
import hashlib,json
root=Path(__file__).resolve().parent;p=root/'youtube_autonomy_google.py'
raw=p.read_bytes();s=raw.decode()
start=s.index('  from googleapiclient.http import MediaFileUpload\n')
end=s.index(" if op=='thumbnail':",start)
s=s[:start]+"""  from google.auth.transport.requests import AuthorizedSession
  from youtube_upload_recovery import upload
  def reconcile(wid):
   playlist=data.channels().list(part='contentDetails',mine=True).execute()['items'][0]['contentDetails']['relatedPlaylists']['uploads']
   items=data.playlistItems().list(part='contentDetails',playlistId=playlist,maxResults=50).execute().get('items',[])
   ids=[x['contentDetails']['videoId'] for x in items if x.get('contentDetails',{}).get('videoId')]
   videos=data.videos().list(part='snippet,status',id=','.join(ids)).execute().get('items',[]) if ids else []
   matches=[v for v in videos if ('Hermes reference '+wid) in v.get('snippet',{}).get('description','')
            and v['snippet'].get('channelId')==m['channel_id']]
   if len(matches)!=1:return None
   return {'video_id':matches[0]['id'],'privacy':matches[0]['status']['privacyStatus']}
  return upload(AuthorizedSession(cred),root/'publication-ledger.db',m['workflow_id'],
                m['video']['sha256'],video,body,reconcile)
""" .replace("  return upload(", "  return upload(")+s[end:]
# The upload body was previously constructed below the replaced import.
anchor='  from google.auth.transport.requests import AuthorizedSession\n'
body="""  body={'snippet':{'title':m['title'],'description':m['description']+'\\n\\nHermes reference '+m['workflow_id'],'categoryId':'28'},
        'status':{'privacyStatus':'public','selfDeclaredMadeForKids':False}}
"""
if s.count(anchor)!=1:raise RuntimeError('Unexpected bridge anchor')
s=s.replace(anchor,body+anchor)
compile(s,str(p),'exec')
d=root/'backups'/('youtube-upload-bridge-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(parents=True)
b=d/p.name;b.write_bytes(raw);h=hashlib.sha256(raw).hexdigest()
if hashlib.sha256(b.read_bytes()).hexdigest()!=h:raise RuntimeError('Backup mismatch')
(d/'manifest.json').write_text(json.dumps({'source':str(p),'sha256':h}),encoding='utf-8')
p.write_bytes(s.encode());print('Verified backup',d)
