"""Offline production stages for the explicitly selected original-story profile."""
import hashlib,json,re
from integrations import youtube_production as p
from integrations import youtube_local_story as story
from integrations import youtube_scifi_brief as scifi
from integrations import youtube_local_render as media

class LocalStoryClient:
    def __init__(self,brief=None): self.brief=brief
    def generate_text(self, **kwargs): return scifi.generate(self.brief) if self.brief is not None else story.assemble()
    def analyze(self, script, research_context=None): return story.analyze(script,research_context)
    def revise(self, script, report, research_context=None):
        if self.brief is not None: return scifi.revise(script,report)
        return story.revise(script, report).replace("She wanted the signal to be a person.",
            "She wanted a person on the other end.").replace(
            "For a moment, the discovery comforted her.",
            "For a moment, the discovery comforted her.")

def check_profile(context):
    raw=context.workflow_request_payload()
    req=p._load_production_request(context)
    if not scifi.supported_request(raw):
        raise p.YouTubeProductionError('Unsupported local original-story profile.')
    return req

def local_seo(task,context,wid):
    req=check_profile(context)
    rev,_=p._load_upstream_artifact(context,'script_revision',wid)
    review,_=p._load_upstream_artifact(context,'script_reanalysis',wid)
    if (review.get('input_revision_task_id')!=rev['task_id']
        or review.get('input_revision_sha256')!=rev['artifact']['sha256']):
        raise p.YouTubeProductionError('SEO revision lineage mismatch.')
    hand=p._load_research_handoff(context,req)
    sources=hand['research_result']['sources']
    credits='\n'.join(s['title']+' — Wikipedia contributors, '+s.get('attribution_url',s['url'])
                      +' (CC BY-SA 4.0)' for s in sources if s.get('search_provider')=='wikipedia')
    raw=context.workflow_request_payload()
    title=(raw['story_brief']['title']+' | A Sci-Fi Story') if raw.get('story_profile')=='scifi_brief_v1' else 'The Last Signal From Earth | A Sci-Fi Story'
    description=('An original fictional science-fiction story about a station keeper and a mysterious signal.' if raw.get('story_profile')=='scifi_brief_v1' else 'An original cinematic science-fiction story about a lone station keeper who receives a signal from Earth.')
    result=p._validate_seo_result({
        'best_title':title,
        'description':description+'\n\nBackground reading\n'+credits,
        'tags':['science fiction','original sci-fi story','cinematic storytelling','space mystery'],
        'keywords':[{'keyword':'original sci-fi story'}],
        'ranked_titles':[title],
        'scores':{},'evidence_status':'local_editorial_metadata_unverified'})
    path=p._seo_output_path(wid,task.task_id)
    if path.exists() or path.is_symlink():
        return p._load_verified_existing_seo(path,task,context,wid,rev,review,req)
    content=json.dumps(result,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()
    try:
        with path.open('xb') as f:f.write(content)
    except FileExistsError as exc:raise p.YouTubeProductionError('SEO output already exists.') from exc
    sha=hashlib.sha256(content).hexdigest()
    relative=path.relative_to(p.PROJECT_ROOT).as_posix()
    context.checkpoint({'schema_version':1,'kind':'youtube_production_stage','workflow':p.WORKFLOW,
      'workflow_id':wid,'task_id':task.task_id,'assigned_agent':getattr(task,'assigned_agent',None),
      'stage':'seo','status':'artifact_created','topic':req['topic'],'niche':req['niche'],
      'input_revision_task_id':rev['task_id'],'input_revision_sha256':rev['artifact']['sha256'],
      'input_reanalysis_task_id':review['task_id'],'input_reanalysis_sha256':review['artifact']['sha256'],
      'artifact':{'path':relative,'size_bytes':len(content),'sha256':sha},
      'evidence_status':'ai_generated_unverified','external_actions_performed':[],'publishing_performed':False})
    return p._seo_result_json(wid,task.task_id,relative,sha)

def local_video(task,context,wid):
    req=check_profile(context)
    rev,script=p._load_upstream_artifact(context,'script_revision',wid)
    review,report=p._load_upstream_artifact(context,'script_reanalysis',wid)
    analysis=p._validate_analysis_report(json.loads(report.decode()))
    if (review.get('input_revision_task_id')!=rev['task_id']
        or review.get('input_revision_sha256')!=rev['artifact']['sha256'] or analysis['verdict']!='PASS'):
        raise p.YouTubeProductionError('Video requires a passing, matching revision review.')
    text=script.decode('utf-8')
    paragraphs=[x.strip() for x in re.split(r'\n\s*\n',text) if x.strip() and not x.lstrip().startswith('#')]
    if not 5<=len(paragraphs)<=30:raise p.YouTubeProductionError('Invalid scene count.')
    attempt=getattr(task,'attempts',None)
    if type(attempt) is not int or not 1<=attempt<=999999:raise p.YouTubeProductionError('Invalid attempt.')
    key=hashlib.sha256(wid.encode()).hexdigest()[:24]
    tk=hashlib.sha256(task.task_id.encode()).hexdigest()[:32]
    parent=p._safe_project_directory('state','youtube_production',key)
    folder=parent/f'{tk}.attempt-{attempt:03d}.local-video'
    video,subs,meta=media.render(paragraphs,folder,rev['artifact']['sha256'],heartbeat=context.renew,target_seconds=req['duration']*60)
    def ref(path):
        return {'path':path.relative_to(p.PROJECT_ROOT).as_posix(),'size_bytes':path.stat().st_size,'sha256':media.digest(path)}
    vr,sr=ref(video),ref(subs)
    manifest={'schema_version':1,'kind':'youtube_longform_registration','workflow':p.WORKFLOW,
      'workflow_id':wid,'task_id':task.task_id,'production_method':'local_original_render',
      'input_revision_sha256':rev['artifact']['sha256'],'video':dict(vr,**{k:v for k,v in meta.items() if k!='subtitle_cues'}),
      'subtitles':dict(sr,cue_count=meta['subtitle_cues'],readability_status='review_required',
                       visual_caption_qa_status='not_assessed'),
      'music':ref(Path(str(video)+'.music.json')),
      'audio_provenance':'Local Windows speech and original locally synthesized instrumental score',
      'external_actions_performed':[],'publishing_performed':False}
    mp=folder/'manifest.json'
    with mp.open('x',encoding='utf-8') as f:json.dump(manifest,f,ensure_ascii=False,allow_nan=False)
    mr=ref(mp)
    context.checkpoint({'schema_version':1,'kind':'youtube_longform_registration','workflow':p.WORKFLOW,
      'workflow_id':wid,'task_id':task.task_id,'assigned_agent':getattr(task,'assigned_agent',None),
      'stage':'longform_production','status':'completed','artifact':mr,'video':vr,'subtitles':sr,
      'production_method':'local_original_render','external_actions_performed':[],'publishing_performed':False})
    return {'status':'completed','stage':'longform_production','manifest':mr,'video':vr,'publishing_performed':False}

def _execute(stage,task,context,wid):
    check_profile(context)
    raw=context.workflow_request_payload()
    client=LocalStoryClient(raw.get('story_brief') if raw.get('story_profile')=='scifi_brief_v1' else None)
    factory=lambda:client
    if stage=='script':return p._execute_script_stage(task,context,wid,factory)
    if stage=='script_analysis':return p._execute_script_analysis_stage(task,context,wid,factory,lambda c:c)
    if stage=='script_revision':return p._execute_script_revision_stage(task,context,wid,factory,lambda c:c)
    if stage=='script_reanalysis':return p._execute_script_reanalysis_stage(task,context,wid,factory,lambda c:c)
    if stage=='seo':return local_seo(task,context,wid)
    if stage=='longform_production':return local_video(task,context,wid)
    if stage=='thumbnail_plan':
        from integrations.youtube_thumbnail import execute_thumbnail_stage
        return execute_thumbnail_stage(task,context,wid)
    if stage=='quality_assurance':
        from integrations.youtube_quality_assurance import execute_quality_assurance
        return execute_quality_assurance(task,context,wid)
    raise p.YouTubeProductionError('Unsupported local story stage.')


def execute(stage,task,context,wid):
    result=_execute(stage,task,context,wid)
    return result if isinstance(result,str) else json.dumps(result,allow_nan=False)
