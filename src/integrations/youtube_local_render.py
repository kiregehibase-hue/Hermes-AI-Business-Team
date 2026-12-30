"""Local original scene artwork, narration, ambient sound and video rendering."""
import base64, hashlib, json, math, os, random, shutil, struct, subprocess, textwrap, wave, zlib
from pathlib import Path
from math import isqrt
from integrations import youtube_production as production
from integrations import youtube_background_music as music
from integrations import hermes_media_resources as resources
from integrations.youtube_longform import _find_ffprobe

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
    return h.hexdigest()

def scene_png(identity, index):
    w,h=1280,720
    seed=hashlib.sha256((identity+str(index)).encode()).digest()
    rng=random.Random(int.from_bytes(seed,'big'))
    pixels=bytearray(w*h*3)
    def rect(x,y,r,b,c):
        l,r=max(0,int(x)),min(w,int(r))
        if l>=r:return
        row=bytes(c)*(r-l)
        for yy in range(max(0,int(y)),min(h,int(b))):
            pos=(yy*w+l)*3
            pixels[pos:pos+len(row)]=row
    def circle(cx,cy,r,c):
        for dy in range(-r,r+1):
            dx=isqrt(r*r-dy*dy)
            rect(cx-dx,cy+dy,cx+dx+1,cy+dy+1,c)
    def line(x0,y0,x1,y1,c):
        n=max(abs(x1-x0),abs(y1-y0),1)
        for j in range(n+1):
            rect(x0+(x1-x0)*j/n,y0+(y1-y0)*j/n,x0+(x1-x0)*j/n+2,y0+(y1-y0)*j/n+2,c)
    for y in range(h): rect(0,y,w,y+1,(5+y//80,10+y//55,24+y//36))
    for _ in range(550):
        x,y=rng.randrange(w),rng.randrange(550)
        b=rng.randrange(85,230)
        rect(x,y,x+rng.choice((1,1,2)),y+1,(b,b,min(255,b+20)))
    cx,cy,r=(840+seed[0]%170,430+seed[1]%60,210+seed[2]%85)
    for dy in range(-r,r+1):
        dx=isqrt(r*r-dy*dy)
        v=max(0,min(95,int(60-42*dy/r)))
        rect(cx-dx,cy+dy,cx+dx+1,cy+dy+1,(9+v//3,22+v//2,40+v))
    # An illuminated horizon and the station's antenna vary with each scene.
    for x in range(w):
        y=cy-int(math.sqrt(max(0,r*r-(x-cx)**2))) if abs(x-cx)<r else h
        if y<h:rect(x,y,x+1,y+2,(80,140,166))
    bx=110+seed[3]%150
    rect(bx,600,bx+270,622,(9,16,25))
    line(bx+130,600,bx+130,510,(95,116,130))
    line(bx+80,527,bx+178,527,(108,133,149))
    line(bx+80,527,bx+130,548,(108,133,149))
    line(bx+130,548,bx+178,527,(108,133,149))
    for j in range(9):
        rect(bx+12+j*28,607,bx+22+j*28,610,(82,149,171))
    def chunk(t,d):return struct.pack('!I',len(d))+t+d+struct.pack('!I',zlib.crc32(t+d)&0xffffffff)
    raw=b''.join(b'\0'+pixels[y*w*3:(y+1)*w*3] for y in range(h))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',w,h,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(raw,6))+chunk(b'IEND',b'')

def executable(name):
    found=shutil.which(name)
    if found and Path(found).is_file() and not Path(found).is_symlink():return str(Path(found).resolve())
    base=os.environ.get('LOCALAPPDATA')
    if base:
        for p in sorted((Path(base)/'Microsoft/WinGet/Packages').glob('Gyan.FFmpeg*/ffmpeg-*/bin/'+name+'.exe')):
            if p.is_file() and not p.is_symlink():return str(p.resolve())
    raise production.YouTubeProductionError(name+' executable is unavailable.')

def run(cmd,heartbeat=None,**kw):
    result=resources.run(cmd,heartbeat=heartbeat,**kw)
    if result.returncode:
        raise production.YouTubeProductionError('Local media command failed: '+str(result.stderr[-800:]))
    return result

def narrate(texts,folder,heartbeat=None):
    # Fixed script. Narration and paths are passed as data, never as executable code.
    script=r"""$ErrorActionPreference='Stop'
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Speech
$items = ConvertFrom-Json ([Console]::In.ReadToEnd())
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
 $voice = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'en-*' } | Select-Object -First 1
 if (!$voice) { throw 'An English local speech voice is required' }
 $s.SelectVoice($voice.VoiceInfo.Name)
 $s.Rate = 0
 for ($i=0; $i -lt $items.Count; $i++) {
  $file = Join-Path $env:HERMES_NARRATION_DIR ('voice-{0:D3}.wav' -f $i)
  if (Test-Path -LiteralPath $file) { throw 'Refusing to overwrite narration' }
  $s.SetOutputToWaveFile($file)
  $s.Speak([string]$items[$i])
  $s.SetOutputToNull()
 }
} finally { $s.Dispose() }
"""
    encoded=base64.b64encode(script.encode('utf-16le')).decode()
    env=os.environ.copy();env['HERMES_NARRATION_DIR']=str(folder)
    run([executable('powershell'),'-NoProfile','-NonInteractive','-EncodedCommand',encoded],
        input=json.dumps(texts,ensure_ascii=True).encode('utf-8'),env=env,heartbeat=heartbeat)

def captions(text,start,end):
    chunks=textwrap.wrap(' '.join(text.split()),width=38,break_long_words=False,break_on_hyphens=False)
    groups=['\n'.join(chunks[i:i+2]) for i in range(0,len(chunks),2)]
    weights=[max(1,len(x.replace('\n',' '))) for x in groups]
    total=sum(weights);cursor=start;out=[]
    for i,(g,weight) in enumerate(zip(groups,weights)):
        stop=end if i==len(groups)-1 else cursor+(end-start)*weight/total
        out.append((cursor,stop,g));cursor=stop
    return out

def timestamp(seconds):
    ms=round(seconds*1000);h,ms=divmod(ms,3600000);m,ms=divmod(ms,60000);s,ms=divmod(ms,1000)
    return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'

def tempo_plan(durations,target_seconds=None):
    if not durations or any(not math.isfinite(d) or not 0.5<=d<=600 for d in durations):
        raise production.YouTubeProductionError('Invalid narration duration.')
    if target_seconds is None:return 1.0,0.0,list(durations)
    padding=0.5
    available=target_seconds-padding*len(durations)
    if not math.isfinite(available) or available<=0:
        raise production.YouTubeProductionError('Invalid target duration.')
    tempo=sum(durations)/available
    if not 0.75<=tempo<=1.35:
        raise production.YouTubeProductionError('Target duration requires an unnatural narration speed.')
    return tempo,padding,[d/tempo+padding for d in durations]

def scene_signature(image,voice,tempo,padding,duration):
    return {'profile':'h264-720p24-ultrafast-crf27-aac96-v1',
            'image_sha256':digest(image),'voice_sha256':digest(voice),
            'tempo':tempo,'padding':padding,'duration':duration}

def restore_scene(folder,clip,signature):
    """Copy a verified completed scene from an earlier attempt without modifying it."""
    if not folder.name.startswith('video.attempt-'):return False
    for prior in sorted(folder.parent.glob('video.attempt-*')):
        if prior.name>=folder.name or prior.is_symlink() or not prior.is_dir():continue
        candidate=prior/clip.name;checkpoint=prior/(clip.stem+'.checkpoint.json')
        if not candidate.is_file() or not checkpoint.is_file() or candidate.is_symlink() or checkpoint.is_symlink():continue
        try:saved=json.loads(checkpoint.read_text(encoding='utf-8'))
        except (ValueError,OSError):continue
        if not isinstance(saved,dict) or saved.get('signature')!=signature or saved.get('sha256')!=digest(candidate):continue
        with candidate.open('rb') as src,clip.open('xb') as dst:shutil.copyfileobj(src,dst,1024*1024)
        if digest(clip)!=saved['sha256']:raise ValueError('Restored scene integrity failed')
        return True
    return False

def render(texts,folder,identity,heartbeat=None,target_seconds=None,scene_factory=None):
    def media_run(cmd,**kw):return run(cmd,heartbeat=heartbeat,**kw)
    folder.mkdir(parents=False,exist_ok=False)
    ffmpeg,ffprobe=executable('ffmpeg'),_find_ffprobe()
    narrate(texts,folder,heartbeat=heartbeat)
    durations=[]
    for i in range(len(texts)):
        with wave.open(str(folder/f'voice-{i:03d}.wav'),'rb') as wav:
            durations.append(wav.getnframes()/wav.getframerate())
    tempo,padding,planned=tempo_plan(durations,target_seconds)
    cues=[];offset=0.0;clips=[]
    for i,txt in enumerate(texts):
        image=folder/f'scene-{i:03d}.png';image.write_bytes(scene_factory(i) if scene_factory else scene_png(identity,i))
        voice=folder/f'voice-{i:03d}.wav'
        duration=planned[i]
        if not 0.5 <= duration <= 600: raise production.YouTubeProductionError('Invalid narration duration.')
        clip=folder/f'clip-{i:03d}.mp4'
        signature=scene_signature(image,voice,tempo,padding,duration)
        if not restore_scene(folder,clip,signature):
         media_run([ffmpeg,'-hide_banner','-loglevel','error','-nostdin','-n','-loop','1','-framerate','24','-i',str(image),
             '-i',str(voice),'-filter_complex',
             f"[0:v]zoompan=z='min(max(zoom,pzoom)+0.00004,1.06)':d=1:s=1280x720:fps=24,setsar=1[v];[1:a]atempo={tempo:.8f},apad=pad_dur={padding:.3f},volume=0.85[a]",
             '-map','[v]','-map','[a]','-t',str(duration),'-c:v','libx264','-preset','ultrafast','-crf','27',
             '-threads','2','-pix_fmt','yuv420p','-r','24','-c:a','aac','-ar','24000','-b:a','96k',str(clip)])
        probe=media_run([ffprobe,'-v','error','-show_entries','format=duration','-of','json',str(clip)])
        actual=float(json.loads(probe.stdout)['format']['duration'])
        if not math.isfinite(actual) or abs(actual-duration)>1.5:raise production.YouTubeProductionError('Scene duration mismatch.')
        with (folder/(clip.stem+'.checkpoint.json')).open('x',encoding='utf-8') as f:
            json.dump({'signature':signature,'sha256':digest(clip),'duration_seconds':actual},f,allow_nan=False)
        cues.extend(captions(txt,offset,offset+min(duration,actual)))
        offset+=actual;clips.append(clip.name)
    listing=folder/'concat.txt'
    listing.write_text(''.join("file '"+n+"'\n" for n in clips),encoding='utf-8')
    subs=folder/'captions.srt'
    subs.write_text(''.join(f'{i}\n{timestamp(a)} --> {timestamp(b)}\n{txt}\n\n' for i,(a,b,txt) in enumerate(cues,1)),encoding='utf-8')
    video=folder/'narration.mp4'
    media_run([ffmpeg,'-hide_banner','-loglevel','error','-nostdin','-n','-f','concat','-safe','1','-i',str(listing),
         '-i',str(subs),'-map','0:v:0','-map','0:a:0','-map','1:0','-c:v','copy','-c:a','copy','-c:s','mov_text',
         '-movflags','+faststart',str(video)])
    duration_probe=media_run([ffprobe,'-v','error','-show_entries','format=duration','-of','json',str(video)])
    mix_seconds=float(json.loads(duration_probe.stdout)['format']['duration'])
    narration=video;video=folder/'finished.mp4'
    music.mix(narration,video,mix_seconds,identity,str(texts[0])[:160],'longform',ffmpeg,heartbeat)
    probe=media_run([ffprobe,'-v','error','-show_streams','-show_format','-of','json',str(video)])
    data=json.loads(probe.stdout);streams=data['streams']
    vs=next((s for s in streams if s.get('codec_type')=='video'),{})
    aud=next((s for s in streams if s.get('codec_type')=='audio'),{})
    sub=next((s for s in streams if s.get('codec_type')=='subtitle'),{})
    actual=float(data['format']['duration'])
    if (vs.get('codec_name')!='h264' or vs.get('width')!=1280 or vs.get('height')!=720
        or aud.get('codec_name')!='aac' or sub.get('codec_name')!='mov_text' or abs(actual-offset)>2):
        raise production.YouTubeProductionError('Finished video failed technical QA.')
    if target_seconds is not None and abs(actual-target_seconds)>2:
        raise production.YouTubeProductionError('Finished video missed its target duration.')
    return video,subs,{'narration_tempo':round(tempo,6),'target_seconds':target_seconds,'duration_seconds':round(actual,3),'width':1280,'height':720,'fps':24,
                       'video_codec':'h264','audio_codec':'aac','subtitle_cues':len(cues)}
