"""Restricted YouTube API bridge. Credentials are read only and never printed."""
import json,sys,hashlib
from pathlib import Path
PROJECT=Path.home()/'HermesResearch'/'youtube-viral-bot'
def main():
 req=json.load(sys.stdin)
 from google.oauth2.credentials import Credentials
 from google.auth.transport.requests import Request
 from googleapiclient.discovery import build
 cred=Credentials.from_authorized_user_file(str(PROJECT/'token_youtube.json'))
 if not cred.valid:
  if not cred.refresh_token:raise RuntimeError('authorization_required')
  cred.refresh(Request())
 data=build('youtube','v3',credentials=cred,cache_discovery=False,static_discovery=True)
 op=req.get('operation')
 if op=='analytics':
  channel=data.channels().list(part='id,statistics,contentDetails',mine=True).execute().get('items',[])
  if len(channel)!=1:raise RuntimeError('channel_identity_ambiguous')
  ch=channel[0];out={'channel_id':ch['id'],'statistics':ch.get('statistics',{}),
     'uploads_playlist':ch['contentDetails']['relatedPlaylists']['uploads']}
  analytics=build('youtubeAnalytics','v2',credentials=cred,cache_discovery=False,static_discovery=True)
  base={'ids':'channel==MINE','startDate':req['start'],'endDate':req['end']}
  for name,params in (
    ('daily',dict(base,dimensions='day',metrics='views,estimatedMinutesWatched,subscribersGained,subscribersLost',sort='day')),
    ('videos',dict(base,dimensions='video',metrics='views,estimatedMinutesWatched,subscribersGained,subscribersLost',sort='-views',maxResults=200)),
    ('revenue',dict(base,metrics='estimatedRevenue',currency='USD'))):
   try:out[name]={'status':'available','report':analytics.reports().query(**params).execute()}
   except Exception as exc:out[name]={'status':'unavailable','error':type(exc).__name__,'http_status':getattr(getattr(exc,'resp',None),'status',None)}
  return out
 if op=='recent':
  pl=req['playlist'];items=data.playlistItems().list(part='snippet,contentDetails',playlistId=pl,maxResults=50).execute()
  ids=[x['contentDetails']['videoId'] for x in items.get('items',[]) if x.get('contentDetails',{}).get('videoId')]
  return {'videos':data.videos().list(part='snippet,status',id=','.join(ids),maxResults=50).execute().get('items',[]) if ids else []}
 if op=='publish':
  root=Path(__file__).resolve().parent/'state'/'youtube-autonomy'
  manifest=Path(req['manifest']).resolve(strict=True);manifest.relative_to(root.resolve(strict=True))
  m=json.loads(manifest.read_text(encoding='utf-8'))
  if m.get('dry_run') is not False or m.get('qa',{}).get('accepted') is not True or m.get('verification',{}).get('passed') is not True:
   raise RuntimeError('publication_gate_failed')
  if m.get('editorial_version')!=2 or m.get('qa',{}).get('full_decode') is not True:
   raise RuntimeError('publication_gate_failed')
  channels=data.channels().list(part='id',mine=True).execute().get('items',[])
  if len(channels)!=1 or channels[0]['id']!=m.get('channel_id'):raise RuntimeError('channel_identity_mismatch')
  if not m.get('workflow_id','').startswith('auto-seismic-'):raise RuntimeError('invalid_workflow')
  video=(manifest.parent/m['video']['name']).resolve(strict=True);video.relative_to(manifest.parent)
  h=hashlib.sha256()
  with video.open('rb') as f:
   for block in iter(lambda:f.read(1048576),b''):h.update(block)
  if h.hexdigest()!=m['video']['sha256']:raise RuntimeError('artifact_changed')
  if m.get('qa',{}).get('music_verified') is not True or not isinstance(m.get('music'),dict):
   raise RuntimeError('music_gate_failed')
  record=(root/m['music']['name']).resolve(strict=True);record.relative_to(root.resolve())
  if record!=Path(str(video)+'.music.json') or hashlib.sha256(record.read_bytes()).hexdigest()!=m['music']['sha256']:
   raise RuntimeError('music_gate_failed')
  mr=json.loads(record.read_text(encoding='utf-8'))
  if (mr.get('output_sha256')!=m['video']['sha256'] or mr.get('audio_qa',{}).get('accepted') is not True
      or mr.get('audio_qa',{}).get('full_decode') is not True or not mr.get('license',{}).get('license')):
   raise RuntimeError('music_gate_failed')
  body={'snippet':{'title':m['title'],'description':m['description']+'\n\nHermes reference '+m['workflow_id'],'categoryId':'28'},
        'status':{'privacyStatus':'public','selfDeclaredMadeForKids':False}}
  from google.auth.transport.requests import AuthorizedSession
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
 if op=='video_status':
  root=(Path(__file__).resolve().parent/'state'/'youtube-autonomy').resolve()
  manifest=Path(req['manifest']).resolve(strict=True);manifest.relative_to(root)
  m=json.loads(manifest.read_text(encoding='utf-8'))
  if m.get('dry_run') is not False or m.get('qa',{}).get('accepted') is not True:raise RuntimeError('publication_gate_failed')
  items=data.videos().list(part='snippet,status,processingDetails',id=req['video_id']).execute().get('items',[])
  if (len(items)!=1 or items[0]['snippet']['channelId']!=m['channel_id'] or
      ('Hermes reference '+m['workflow_id']) not in items[0]['snippet'].get('description','')):
   raise RuntimeError('video_owner_mismatch')
  return {'status':items[0].get('status',{}),'processing':items[0].get('processingDetails',{})}
 if op=='thumbnail':
  from googleapiclient.http import MediaFileUpload
  root=(Path(__file__).resolve().parent/'state'/'youtube-autonomy').resolve()
  manifest=Path(req['manifest']).resolve(strict=True);manifest.relative_to(root)
  m=json.loads(manifest.read_text(encoding='utf-8'))
  if m.get('dry_run') is not False or m.get('qa',{}).get('accepted') is not True:raise RuntimeError('publication_gate_failed')
  video=data.videos().list(part='snippet',id=req['video_id']).execute().get('items',[])
  if (len(video)!=1 or video[0]['snippet']['channelId']!=m['channel_id'] or
      ('Hermes reference '+m['workflow_id']) not in video[0]['snippet'].get('description','')):
   raise RuntimeError('video_owner_mismatch')
  thumb=(root/m['thumbnail']['name']).resolve(strict=True);thumb.relative_to(root)
  if hashlib.sha256(thumb.read_bytes()).hexdigest()!=m['thumbnail']['sha256']:raise RuntimeError('thumbnail_changed')
  data.thumbnails().set(videoId=req['video_id'],media_body=MediaFileUpload(str(thumb),mimetype='image/png')).execute()
  return {'status':'set'}
 raise RuntimeError('unsupported_operation')
try:print(json.dumps({'ok':True,'data':main()},allow_nan=False))
except Exception as exc:print(json.dumps({'ok':False,'error':type(exc).__name__,'http_status':getattr(getattr(exc,'resp',None),'status',None),'reason':str(exc) if isinstance(exc,RuntimeError) else 'request_failed'}));sys.exit(1)
