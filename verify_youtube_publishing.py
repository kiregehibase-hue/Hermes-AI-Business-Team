"""Verify the existing YouTube uploader with a fake upload and read-only OAuth check."""
import argparse,hashlib,json,sys
from pathlib import Path
root=Path(__file__).resolve().parent
project=Path.home()/'HermesResearch'/'youtube-viral-bot'
parser=argparse.ArgumentParser()
parser.add_argument('--video',required=True,type=Path)
parser.add_argument('--check-account',action='store_true')
args=parser.parse_args()
if not args.video.is_file():raise ValueError('A local video artifact is required.')
sys.path.insert(0,str(project/'src'))
from youtube_auth import YouTubeAuth

class Request:
 def __init__(self):self.called=False
 def next_chunk(self):
  if self.called:raise RuntimeError('Unexpected repeated upload')
  self.called=True
  return None,{'id':'MOCK_NOT_UPLOADED'}
class FakeYouTube:
 def __init__(self):self.body=None;self.calls=0
 def videos(self):return self
 def insert(self,*,part,body,media_body):
  self.calls+=1;self.body=body
  if part!='snippet,status' or body['status']['privacyStatus']!='private':raise RuntimeError('Unsafe upload request')
  return Request()
fake=FakeYouTube()
auth=YouTubeAuth.__new__(YouTubeAuth);auth.youtube=fake
result=auth.upload_video(args.video,'Local verification','No public upload',[],privacy_status='private')
assert result=='MOCK_NOT_UPLOADED' and fake.calls==1
report={'mock_upload':'passed','privacy':'private','actual_upload':False,'crossposting':False}
if args.check_account:
 token=project/'token_youtube.json'
 before=hashlib.sha256(token.read_bytes()).hexdigest()
 from google.oauth2.credentials import Credentials
 from google.auth.transport.requests import Request as GoogleRequest
 from googleapiclient.discovery import build
 credentials=Credentials.from_authorized_user_file(str(token))
 scopes=('https://www.googleapis.com/auth/youtube.upload','https://www.googleapis.com/auth/youtube',
         'https://www.googleapis.com/auth/youtube.force-ssl')
 if not any(credentials.has_scopes([scope]) for scope in scopes):
  raise RuntimeError('Existing authorization does not include an upload scope.')
 if not credentials.valid:
  if not credentials.refresh_token:raise RuntimeError('Existing authorization requires a new sign-in.')
  credentials.refresh(GoogleRequest())  # memory only; never rewrite the token file
 service=build('youtube','v3',credentials=credentials,cache_discovery=False,static_discovery=True)
 response=service.channels().list(part='id',mine=True).execute()
 if not response.get('items'):raise RuntimeError('No authorized YouTube channel returned.')
 assert before==hashlib.sha256(token.read_bytes()).hexdigest()
 report.update(account_read_only='passed',upload_scope_present=True,token_file_unchanged=True)
print(json.dumps(report))
