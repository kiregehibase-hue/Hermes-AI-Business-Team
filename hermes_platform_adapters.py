"""Official publishing protocols. No network call is made without an account grant.

The coordinator persists an intent before each mutation. An interrupted mutation
is held for reconciliation, except YouTube, which uses the existing upload ledger.
"""
from dataclasses import dataclass
from datetime import datetime,timedelta,timezone
from pathlib import Path
from urllib.parse import urlsplit,quote,urlencode
import json,os,re,urllib.request,urllib.error

HOSTS={'graph.facebook.com','rupload.facebook.com','api.linkedin.com','www.linkedin.com',
       'www.linkedin-ei.com','open.tiktokapis.com','open-upload.tiktokapis.com'}
SCOPES={'instagram':{'instagram_basic','instagram_content_publish','pages_read_engagement'},
        'facebook':{'pages_show_list','pages_read_engagement','pages_manage_posts'},
        'linkedin':{'w_organization_social','r_organization_social'},
        'tiktok':{'video.publish'}}
class Blocked(ValueError):pass
class Retry(Exception):
    def __init__(self,seconds=60):self.seconds=max(1,min(int(seconds),86400))
class Uncertain(Exception):pass

@dataclass(frozen=True)
class Grant:
    platform:str
    account:str
    enabled:bool=False
    approved_at:str=''
    scopes:tuple=()
    not_before:str=''
    product_reviewed:bool=False
    creator_consent:bool=False
    consent_content_id:str=''
    privacy:str=''
    disable_comment:bool=True
    disable_duet:bool=True
    disable_stitch:bool=True

def authorize(g,content):
    if g.platform=='x':raise Blocked('X API requires paid usage; disabled by no-spend policy')
    if g.platform not in SCOPES:raise Blocked('Unsupported platform')
    if not g.enabled or not g.approved_at or not g.account:raise Blocked('Explicit account authorization required')
    if not SCOPES[g.platform].issubset(set(g.scopes)):raise Blocked('Required OAuth scopes unavailable')
    if content.get('dry_run') is not False or content.get('qa_passed') is not True:
        raise Blocked('Test or unqualified content')
    if g.platform=='tiktok':
        raise Blocked('TikTok disallows internal-only upload utilities; compliant reviewed creator product required')

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

class HTTP:
    """Tokens are read only after authorization. Signed URLs never enter logs."""
    def __init__(self,token):self.token=token;self.opener=urllib.request.build_opener(NoRedirect)
    def request(self,method,url,body=None,headers=None,file=None,offset=0,length=None,auth=True):
        u=urlsplit(url)
        if u.scheme!='https' or u.hostname not in HOSTS or u.username or u.password or u.port not in (None,443):
            raise Blocked('Untrusted API or upload host')
        h=dict(headers or {})
        if auth:h.setdefault('Authorization','Bearer '+self.token)
        data=None
        if body is not None:
            data=json.dumps(body).encode();h['Content-Type']='application/json'
        if file:
            with Path(file).open('rb') as f:
                f.seek(offset);data=f.read() if length is None else f.read(length)
            h.setdefault('Content-Type','application/octet-stream')
        req=urllib.request.Request(url,data=data,headers=h,method=method)
        try:
            with self.opener.open(req,timeout=180) as res:
                raw=res.read();return res.status,dict(res.headers),json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            return exc.code,dict(exc.headers),{}

def identifier(s):
    if not isinstance(s,str) or not re.fullmatch(r'[A-Za-z0-9:_-]{1,150}',s):raise Blocked('Invalid account or resource ID')
    return s

def timestamp(value):
    if isinstance(value,(int,float)):
        return datetime.fromtimestamp(value/1000 if value>10**11 else value,timezone.utc).isoformat()
    if isinstance(value,str):
        try:return datetime.fromisoformat(value.replace('Z','+00:00')).isoformat()
        except ValueError:return None
    return None

def metadata(platform,title,description,tags):
    tags=['#'+re.sub(r'[^A-Za-z0-9_]','',t.lstrip('#')) for t in tags]
    tags=list(dict.fromkeys(t for t in tags if len(t)>1))[:5]
    limits={'youtube':100,'instagram':2200,'facebook':5000,'tiktok':2200,'linkedin':3000,'x':280}
    if platform not in limits:raise Blocked('Unsupported platform')
    caption=(description+' '+' '.join(tags)).strip()
    if 'EMSC' in description and 'CC BY 4.0' in description:
        credit='EMSC-CSEM SeismicPortal (CC BY 4.0) https://creativecommons.org/licenses/by/4.0/'
        limit=limits[platform]-(len(title)+1 if platform in ('instagram','tiktok','facebook','linkedin') else 0)
        if platform in ('instagram','facebook','linkedin','tiktok') and len(caption)>limit:
            caption=caption[:max(0,limit-len(credit)-2)].rstrip()+'\n'+credit
    if platform=='youtube':return {'title':title[:100],'description':caption[:5000],'tags':[x[1:] for x in tags]}
    if platform in ('instagram','tiktok'):return {'caption':(title+'\n'+caption)[:limits[platform]]}
    return {'text':(title+'\n'+caption)[:limits[platform]]}

class Adapter:
    def __init__(self,grant,content,io,save):
        authorize(grant,content);self.g=grant;self.v=content;self.io=io;self.save=save
    def call(self,s,method,url,*,mutation=False,**kw):
        if mutation:
            s['inflight']=s['phase'];self.save(s)
        try:
            code,headers,data=self.io.request(method,url,**kw)
        except Exception:
            if mutation:raise Uncertain('Mutation outcome unknown')
            raise Retry(60)
        if code==429:
            s.pop('inflight',None);self.save(s)
            try:delay=int(headers.get('Retry-After',60))
            except (ValueError,TypeError):delay=60
            raise Retry(delay)
        if code>=500:
            if mutation:raise Uncertain('Server outcome unknown')
            raise Retry(60)
        if not 200<=code<300:
            s.pop('inflight',None);self.save(s);raise Blocked('API HTTP '+str(code))
        if isinstance(data,dict) and data.get('error'):
            e=data['error']
            if not isinstance(e,dict) or e.get('code') not in ('ok',0):
                if mutation:raise Uncertain('API returned an error after mutation')
                raise Blocked('API error')
        return headers,data
    def finish(self,s,phase,**fields):
        s.pop('inflight',None);s.update(fields);s['phase']=phase;self.save(s);return s
    def step(self,s):
        if s.get('inflight'):raise Uncertain('Interrupted mutation requires reconciliation')
        p=self.g.platform
        if p in ('instagram','facebook'):return self.meta(s)
        if p=='linkedin':return self.linkedin(s)
        if p=='tiktok':return self.tiktok(s)
        raise Blocked('Unsupported platform')
    def meta(self,s):
        p=self.g.platform;a=identifier(self.g.account)
        base='https://graph.facebook.com/v27.0/';phase=s['phase']
        caption=metadata(p,self.v['title'],self.v['description'],self.v.get('tags',[]))
        if phase=='identity':
            _,d=self.call(s,'GET',base+a+'?fields=id')
            if str(d.get('id'))!=a:raise Blocked('Account identity mismatch')
            return self.finish(s,'create')
        if p=='instagram':
            if phase=='create':
                _,d=self.call(s,'POST',base+a+'/media',mutation=True,
                    body={'media_type':'REELS','upload_type':'resumable','caption':caption['caption']})
                return self.finish(s,'upload',container=identifier(d.get('id')))
            if phase=='upload':
                url='https://rupload.facebook.com/ig-api-upload/v27.0/'+identifier(s['container'])
                _,d=self.call(s,'POST',url,mutation=True,file=self.v['video'],
                    headers={'Authorization':'OAuth '+self.io.token,'offset':'0','file_size':str(Path(self.v['video']).stat().st_size)})
                if d.get('success') is not True:raise Uncertain('Upload not confirmed')
                return self.finish(s,'wait')
            if phase=='wait':
                _,d=self.call(s,'GET',base+identifier(s['container'])+'?fields=status_code')
                if d.get('status_code')=='FINISHED':return self.finish(s,'publish')
                if d.get('status_code') in ('ERROR','EXPIRED'):raise Blocked('Container failed')
                raise Retry(60)
            if phase=='publish':
                _,d=self.call(s,'POST',base+a+'/media_publish',mutation=True,body={'creation_id':s['container']})
                return self.finish(s,'verify',post_id=identifier(d.get('id')))
            if phase=='verify':
                _,d=self.call(s,'GET',base+identifier(s['post_id'])+'?fields=id,permalink,media_product_type,timestamp')
                if d.get('id')!=s['post_id'] or d.get('media_product_type')!='REELS' or not d.get('permalink'):
                    raise Retry(60)
                return self.finish(s,'published',url=d['permalink'],published_at=timestamp(d.get('timestamp')))
        else:
            if phase=='create':
                _,d=self.call(s,'POST',base+a+'/video_reels',mutation=True,body={'upload_phase':'start'})
                return self.finish(s,'upload',container=identifier(d.get('video_id')))
            if phase=='upload':
                vid=identifier(s['container']);size=Path(self.v['video']).stat().st_size
                _,d=self.call(s,'POST','https://rupload.facebook.com/video-upload/v27.0/'+vid,mutation=True,
                    file=self.v['video'],headers={'Authorization':'OAuth '+self.io.token,'offset':'0','file_size':str(size)})
                if d.get('success') is not True:raise Uncertain('Upload not confirmed')
                return self.finish(s,'publish')
            if phase=='publish':
                _,d=self.call(s,'POST',base+a+'/video_reels',mutation=True,
                    body={'upload_phase':'finish','video_id':s['container'],'video_state':'PUBLISHED','description':caption['text']})
                if d.get('success') is not True:raise Uncertain('Publish not confirmed')
                return self.finish(s,'verify',post_id=s['container'])
            if phase=='verify':
                _,d=self.call(s,'GET',base+identifier(s['post_id'])+'?fields=status,permalink_url')
                st=d.get('status',{});pub=st.get('publishing_phase',{})
                if pub.get('publish_status')=='published' and pub.get('status')=='completed':
                    return self.finish(s,'published',url=d.get('permalink_url') or 'https://www.facebook.com/reel/'+s['post_id'],
                                       published_at=timestamp(pub.get('publish_time')))
                if st.get('video_status') in ('error','upload_failed','expired'):raise Blocked('Facebook processing failed')
                raise Retry(60)
        raise Blocked('Invalid Meta phase')
    def linkedin(self,s):
        a=identifier(self.g.account)
        if not re.fullmatch(r'urn:li:organization:\d+',a):raise Blocked('Organization URN required')
        h={'Linkedin-Version':'202609','X-Restli-Protocol-Version':'2.0.0'}
        base='https://api.linkedin.com/rest/';phase=s['phase'];size=Path(self.v['video']).stat().st_size
        if phase=='identity':
            _,d=self.call(s,'GET',base+'organizations/'+a.rsplit(':',1)[1],headers=h)
            if str(d.get('id'))!=a.rsplit(':',1)[1]:raise Blocked('Organization mismatch')
            return self.finish(s,'create')
        if phase=='create':
            _,d=self.call(s,'POST',base+'videos?action=initializeUpload',mutation=True,headers=h,
                body={'initializeUploadRequest':{'owner':a,'fileSizeBytes':size,'uploadCaptions':False,'uploadThumbnail':False}})
            v=d['value'];return self.finish(s,'upload',video=v['video'],parts=v['uploadInstructions'],
                                            upload_token=v.get('uploadToken',''),etags=[])
        if phase=='upload':
            i=len(s['etags']);parts=s['parts']
            if i>=len(parts):return self.finish(s,'finalize')
            part=parts[i];start=int(part['firstByte']);end=int(part['lastByte'])
            if not 0<=start<=end<size:raise Blocked('Invalid upload part')
            headers,_=self.call(s,'PUT',part['uploadUrl'],mutation=True,file=self.v['video'],
                offset=start,length=end-start+1,auth=False)
            etag=headers.get('ETag') or headers.get('etag')
            if not etag:raise Uncertain('Missing upload part ID')
            return self.finish(s,'upload',etags=s['etags']+[etag])
        if phase=='finalize':
            self.call(s,'POST',base+'videos?action=finalizeUpload',mutation=True,headers=h,
                body={'finalizeUploadRequest':{'video':s['video'],'uploadToken':s['upload_token'],'uploadedPartIds':s['etags']}})
            return self.finish(s,'wait')
        if phase=='wait':
            _,d=self.call(s,'GET',base+'videos/'+quote(s['video'],safe=''),headers=h)
            if d.get('status')=='AVAILABLE':return self.finish(s,'publish')
            if d.get('status')=='PROCESSING_FAILED':raise Blocked('LinkedIn processing failed')
            raise Retry(60)
        if phase=='publish':
            headers,_=self.call(s,'POST',base+'posts',mutation=True,headers=h,body={
                'author':a,'commentary':metadata('linkedin',self.v['title'],self.v['description'],self.v.get('tags',[]))['text'],
                'visibility':'PUBLIC','distribution':{'feedDistribution':'MAIN_FEED','targetEntities':[],'thirdPartyDistributionChannels':[]},
                'content':{'media':{'id':s['video']}},'lifecycleState':'PUBLISHED','isReshareDisabledByAuthor':False})
            post=headers.get('x-restli-id') or headers.get('X-RestLi-Id')
            if not post:raise Uncertain('Missing LinkedIn post ID')
            return self.finish(s,'verify',post_id=post)
        if phase=='verify':
            _,d=self.call(s,'GET',base+'posts/'+quote(s['post_id'],safe=''),headers=h)
            if d.get('id')!=s['post_id'] or d.get('lifecycleState')!='PUBLISHED':raise Retry(60)
            return self.finish(s,'published',url='https://www.linkedin.com/feed/update/'+s['post_id']+'/',
                               published_at=timestamp(d.get('publishedAt')))
        raise Blocked('Invalid LinkedIn phase')
    def tiktok(self,s):
        base='https://open.tiktokapis.com/v2/post/publish/';phase=s['phase']
        size=Path(self.v['video']).stat().st_size
        if phase=='identity':
            _,d=self.call(s,'POST',base+'creator_info/query/')
            d=d['data']
            if d.get('creator_username')!=self.g.account or self.g.privacy not in d.get('privacy_level_options',[]):
                raise Blocked('TikTok account or privacy mismatch')
            if self.v['duration']>d.get('max_video_post_duration_sec',0):raise Blocked('TikTok duration exceeded')
            for key,value in [('comment_disabled',self.g.disable_comment),('duet_disabled',self.g.disable_duet),
                              ('stitch_disabled',self.g.disable_stitch)]:
                if d.get(key) and not value:raise Blocked('TikTok interaction setting unavailable')
            return self.finish(s,'create')
        if phase=='create':
            chunk=size if size<=64_000_000 else 10_000_000
            count=max(1,size//chunk)
            _,d=self.call(s,'POST',base+'video/init/',mutation=True,body={
                'post_info':{'title':metadata('tiktok',self.v['title'],self.v['description'],self.v.get('tags',[]))['caption'],
                  'privacy_level':self.g.privacy,'disable_comment':self.g.disable_comment,
                  'disable_duet':self.g.disable_duet,'disable_stitch':self.g.disable_stitch,
                  'brand_content_toggle':False,'brand_organic_toggle':False},
                'source_info':{'source':'FILE_UPLOAD','video_size':size,'chunk_size':chunk,'total_chunk_count':count}})
            return self.finish(s,'upload',publish_id=d['data']['publish_id'],upload_url=d['data']['upload_url'],
                               chunk=chunk,count=count,index=0)
        if phase=='upload':
            i=s['index'];start=i*s['chunk'];end=size-1 if i==s['count']-1 else start+s['chunk']-1
            self.call(s,'PUT',s['upload_url'],mutation=True,auth=False,file=self.v['video'],offset=start,length=end-start+1,
                headers={'Content-Type':'video/mp4','Content-Range':f'bytes {start}-{end}/{size}'})
            return self.finish(s,'verify' if i+1==s['count'] else 'upload',index=i+1)
        if phase=='verify':
            _,d=self.call(s,'POST',base+'status/fetch/',body={'publish_id':s['publish_id']})
            d=d['data']
            if d.get('status')=='FAILED':raise Blocked('TikTok processing failed')
            ids=d.get('publicaly_available_post_id') or []
            if d.get('status')=='PUBLISH_COMPLETE' and ids:
                vid=str(ids[0]);return self.finish(s,'published',post_id=vid,url='https://www.tiktok.com/@'+self.g.account+'/video/'+vid)
            raise Retry(60)
        raise Blocked('Invalid TikTok phase')
