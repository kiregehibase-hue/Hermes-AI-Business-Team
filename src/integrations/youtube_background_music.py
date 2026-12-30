"""Original, sample-free instrumental scores and verified, ducked video mixes.

All composition and synthesis runs locally. No network, models or recordings are used.
"""
from array import array
import hashlib
import json
import math
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import wave
from contextlib import ExitStack
from itertools import islice
from integrations import hermes_media_resources as resources

RATE = 24000
VERSION = 'hermes-synthesis-1'


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def _write_json(path, data):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(data, stream, indent=2, allow_nan=False)


def _write_wave(path, samples):
    with Path(path).open('xb') as raw:
        with wave.open(raw, 'wb') as out:
            out.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
            source=iter(samples)
            while True:
                pcm=array('h',(max(-32767,min(32767,round(x*32767))) for x in islice(source,65536)))
                if not pcm:break
                if sys.byteorder!='little':pcm.byteswap()
                out.writeframesraw(pcm.tobytes())


def compose(path, seconds, identity, topic, format_name, heartbeat=None):
    """Create a deterministic, sectioned score using only synthesized oscillators."""
    if not math.isfinite(seconds) or not 1 <= seconds <= 1800:
        raise ValueError('Invalid score duration')
    if format_name not in ('longform', 'shorts'):
        raise ValueError('Invalid format')
    seed = hashlib.sha256((VERSION + '\0' + identity + '\0' + topic).encode()).digest()
    rng = random.Random(int.from_bytes(seed, 'big'))
    short = format_name == 'shorts'
    words = topic.lower()
    mood = ('reflective' if any(w in words for w in ('history', 'quiet', 'nature', 'meditation'))
            else 'urgent' if any(w in words for w in ('warning', 'disaster', 'crisis', 'emergency'))
            else 'curious')
    base_bpm = {'reflective': 68, 'urgent': 94, 'curious': 78}[mood]
    bpm = base_bpm + (28 if short else 0) + seed[0] % 7
    beat = 60 / bpm
    root = (50, 53, 55, 57)[seed[1] % 4]
    # Diatonic voicings, with alternate progressions for successive sections.
    chords = ((0, 3, 7, 10), (-5, -2, 2, 5), (3, 7, 10, 14), (-2, 2, 5, 9),
              (5, 8, 12, 15), (0, 3, 7, 14))
    progressions = ((0, 1, 2, 3), (4, 2, 0, 1), (0, 3, 4, 5))
    count = round(seconds * RATE)
    samples = array('f', [0]) * count
    cache = {}

    def note(midi, start, length, voice, gain):
        pos = round(start * RATE)
        n = min(round(length * RATE), count - pos)
        if n <= 0 or pos < 0:
            return
        key = (midi, round(length * RATE), voice)
        if key not in cache:
            size = key[1]
            freq = 440 * 2 ** ((midi - 69) / 12)
            step = 2 * math.pi * freq / RATE
            attack = {'pad': .22, 'pluck': .012, 'bass': .025}[voice] * RATE
            release = {'pad': .4, 'pluck': .09, 'bass': .08}[voice] * RATE
            buf = array('f')
            for i in range(size):
                env = min(1, i / attack, (size - 1 - i) / release)
                phase = step * i
                if voice == 'pad':
                    value = .72 * math.sin(phase) + .18 * math.sin(2*phase) + .10 * math.sin(phase*1.003)
                elif voice == 'pluck':
                    value = (math.sin(phase) + .32*math.sin(2*phase) + .12*math.sin(3*phase)) * math.exp(-4*i/size)
                else:
                    value = math.sin(phase) + .2*math.sin(2*phase)
                buf.append(value * max(0, env))
            cache[key] = buf
        buf = cache[key]
        for i in range(n):
            samples[pos+i] += buf[i] * gain

    bar = 4 * beat
    for bar_index in range(math.ceil(seconds / bar)):
        if heartbeat and bar_index % 8 == 0:
            heartbeat()
        section = (bar_index // (4 if short else 8)) % len(progressions)
        progression = progressions[section]
        chord = chords[progression[bar_index % len(progression)]]
        start = bar_index * bar
        for interval in chord[1:]:
            note(root + interval + 12, start, bar * .98, 'pad', .095)
        for b in ((0, 2) if short or section == 1 else (0,)):
            note(root + chord[0] - 12, start + b*beat, beat*1.65, 'bass', .17)
        steps = (0, .5, 1.5, 2, 2.75, 3.5) if short else (0, 1.5, 2.5, 3.25)
        for j, b in enumerate(steps):
            interval = chord[(j + rng.randrange(2) + bar_index) % len(chord)]
            note(root + interval + 12, start + b*beat, beat*(.42 if short else .65), 'pluck', .12)
    fade_in, fade_out = (0.35, 1.0) if short else (1.5, 2.5)
    peak = max(abs(x) for x in samples)
    if not peak:
        raise ValueError('Silent score')
    # Conservative score level before speech-driven ducking.
    scale = .24 / peak
    for i in range(count):
        samples[i] *= scale * min(1, i/(RATE*fade_in), (count-1-i)/(RATE*fade_out))
    _write_wave(path, samples)
    return {'generator': VERSION, 'source': 'original locally synthesized instrumental',
            'license': 'Original procedural composition; no third-party samples or recordings',
            'attribution': 'Original instrumental generated locally by Hermes',
            'sha256': sha256(path), 'bpm': bpm, 'format': format_name,
            'duration_seconds': seconds, 'sections': len(progressions), 'mood': mood, 'topic': topic}


def _run(command):
    result = resources.run(command)
    if result.returncode:
        raise ValueError('Audio command failed: ' + result.stderr[-600:].decode(errors='replace'))
    return result.stdout


def decode(path, ffmpeg, channels=1):
    raw = _run([ffmpeg, '-hide_banner', '-v', 'error', '-xerror', '-nostdin', '-i', str(path),
                '-map', '0:a:0', '-ac', str(channels), '-ar', str(RATE), '-f', 's16le', '-'])
    pcm = array('h'); pcm.frombytes(raw)
    if sys.byteorder != 'little':
        pcm.byteswap()
    if not pcm:
        raise ValueError('Missing audio samples')
    return pcm


def _legacy_audio_qa(path, ffmpeg, seconds, reference=None, ducked=None):
    """Decode the entire finished stream and measure peak, gaps and speech balance."""
    pcm = decode(path, ffmpeg, 2)
    duration = len(pcm) / (RATE*2)
    peak = max(abs(x) for x in pcm) / 32768
    rms = math.sqrt(sum(x*x for x in pcm) / len(pcm)) / 32768
    # Detect sustained flat tops independently on each channel. This is a
    # clipping/distortion indicator, not a general perceptual distortion test.
    flat_tops = 0
    for channel in (0, 1):
        previous = None
        run = 0
        for i in range(channel, len(pcm), 2):
            value = pcm[i]
            run = run + 1 if value == previous and abs(value) >= 27853 else 0
            if run == 4:
                flat_tops += 1
            previous = value
    frame = RATE // 10
    stereo_frame = frame * 2
    gap = longest = 0
    for i in range(0, len(pcm), stereo_frame):
        block = pcm[i:i+stereo_frame]
        level = math.sqrt(sum(x*x for x in block)/len(block))/32768
        gap = gap + .1 if level < 10**(-55/20) else 0
        longest = max(longest, gap)
    if abs(duration-seconds) > .25 or peak >= .99 or flat_tops or not .004 <= rms <= .45 or longest > 3:
        raise ValueError('Audio QA rejected duration, peak, loudness or silence')
    result = {'full_decode': True, 'duration_seconds': round(duration, 3),
              'peak_dbfs': round(20*math.log10(max(peak, 1e-9)), 2),
              'rms_dbfs': round(20*math.log10(max(rms, 1e-9)), 2),
              'longest_quiet_seconds': round(longest, 2),
              'clipped_samples': sum(abs(x) >= 32767 for x in pcm),
              'flat_top_runs': flat_tops, 'accepted': True}
    if reference and ducked:
        voice, bed = decode(reference, ffmpeg), decode(ducked, ffmpeg)
        if abs(len(voice)/RATE-duration) > .25 or abs(len(bed)/RATE-duration) > .25:
            raise ValueError('Narration or music synchronization failed')
        snrs = []
        for i in range(0, min(len(voice), len(bed)), frame):
            v, m = voice[i:i+frame], bed[i:i+frame]
            ve = sum(x*x for x in v)/len(v); me = sum(x*x for x in m)/len(m)
            if ve > (32768*10**(-35/20))**2 and me > 0:
                snrs.append(10*math.log10(ve/me))
        if not snrs:
            raise ValueError('No measurable narration activity')
        snrs.sort(); low = snrs[len(snrs)//10]
        if low < 8:
            raise ValueError('Narration-to-music balance failed')
        result['speech_to_music_p10_db'] = round(low, 2)
        final = decode(path, ffmpeg)
        length = min(len(final), len(bed))
        dot = sum(final[i]*bed[i] for i in range(length))
        energy = math.sqrt(sum(final[i]**2 for i in range(length))*sum(bed[i]**2 for i in range(length)))
        correlation = dot/energy if energy else 0
        if correlation < .025:
            raise ValueError('Music is not detectable in the final audio')
        result['music_correlation'] = round(correlation, 4)
        result['synchronization_verified'] = True
    return result

def _pcm_spool(stack, path, ffmpeg, channels):
    # Only this process's newly created temporary handles are removed on close.
    spool=stack.enter_context(tempfile.TemporaryFile())
    result=resources.run([ffmpeg,'-hide_banner','-v','error','-xerror','-nostdin','-i',str(path),
                          '-map','0:a:0','-ac',str(channels),'-ar',str(RATE),'-f','s16le','-'],
                         stdout=spool)
    if result.returncode:
        raise ValueError('Audio decode failed: '+result.stderr[-600:].decode(errors='replace'))
    size=spool.tell()
    if not size or size%(channels*2):raise ValueError('Missing or incomplete audio samples')
    spool.seek(0)
    return spool,size//(channels*2)

def _read_pcm(spool, samples):
    raw=spool.read(samples*2)
    if len(raw)%2:raise ValueError('Incomplete PCM sample')
    data=array('h');data.frombytes(raw)
    if sys.byteorder!='little':data.byteswap()
    return data

def audio_qa(path, ffmpeg, seconds, reference=None, ducked=None):
    """Fully decode and measure audio in bounded 100 ms blocks, sequentially."""
    frame=RATE//10
    with ExitStack() as stack:
        stereo,frames=_pcm_spool(stack,path,ffmpeg,2)
        duration=frames/RATE
        peak=squares=clipped=flat_tops=0
        previous=[None,None];runs=[0,0];gap=longest=0
        while True:
            block=_read_pcm(stereo,frame*2)
            if not block:break
            block_squares=0
            for i,value in enumerate(block):
                magnitude=abs(value);peak=max(peak,magnitude)
                block_squares+=value*value
                clipped+=magnitude>=32767
                ch=i%2
                runs[ch]=runs[ch]+1 if value==previous[ch] and magnitude>=27853 else 0
                if runs[ch]==4:flat_tops+=1
                previous[ch]=value
            squares+=block_squares
            level=math.sqrt(block_squares/len(block))/32768
            gap=gap+.1 if level<10**(-55/20) else 0
            longest=max(longest,gap)
        rms=math.sqrt(squares/(frames*2))/32768
    if abs(duration-seconds)>.25 or peak/32768>=.99 or flat_tops or not .004<=rms<=.45 or longest>3:
        raise ValueError('Audio QA rejected duration, peak, loudness or silence')
    result={'full_decode':True,'duration_seconds':round(duration,3),
            'peak_dbfs':round(20*math.log10(max(peak/32768,1e-9)),2),
            'rms_dbfs':round(20*math.log10(max(rms,1e-9)),2),
            'longest_quiet_seconds':round(longest,2),'clipped_samples':clipped,
            'flat_top_runs':flat_tops,'accepted':True}
    if reference and ducked:
        with ExitStack() as stack:
            voice,nv=_pcm_spool(stack,reference,ffmpeg,1)
            bed,nb=_pcm_spool(stack,ducked,ffmpeg,1)
            if abs(nv/RATE-duration)>.25 or abs(nb/RATE-duration)>.25:
                raise ValueError('Narration or music synchronization failed')
            snrs=[];remaining=min(nv,nb)
            while remaining:
                n=min(frame,remaining);v=_read_pcm(voice,n);m=_read_pcm(bed,n)
                if len(v)!=n or len(m)!=n:raise ValueError('Incomplete PCM')
                ve=sum(x*x for x in v)/n;me=sum(x*x for x in m)/n
                if ve>(32768*10**(-35/20))**2 and me>0:snrs.append(10*math.log10(ve/me))
                remaining-=n
            if not snrs:raise ValueError('No measurable narration activity')
            snrs.sort();low=snrs[len(snrs)//10]
            if low<8:raise ValueError('Narration-to-music balance failed')
            result['speech_to_music_p10_db']=round(low,2)
            final,nf=_pcm_spool(stack,path,ffmpeg,1)
            bed.seek(0);remaining=min(nf,nb);dot=ef=eb=0
            while remaining:
                n=min(frame,remaining);f=_read_pcm(final,n);m=_read_pcm(bed,n)
                if len(f)!=n or len(m)!=n:raise ValueError('Incomplete PCM')
                dot+=sum(x*y for x,y in zip(f,m));ef+=sum(x*x for x in f);eb+=sum(x*x for x in m)
                remaining-=n
            energy=math.sqrt(ef)*math.sqrt(eb)
            correlation=dot/energy if energy else 0
            if correlation<.025:raise ValueError('Music is not detectable in the final audio')
            result['music_correlation']=round(correlation,4)
            result['synchronization_verified']=True
    return result


def mix(source, output, seconds, identity, topic, format_name, ffmpeg, heartbeat=None):
    """Mix once into a new output. Immutable sidecar is the recovery record."""
    source, output = Path(source), Path(output)
    sidecar = Path(str(output) + '.music.json')
    if output.exists() or sidecar.exists():
        raise ValueError('Refusing to mix an existing output')
    if Path(str(source) + '.music.json').exists():
        raise ValueError('Source already contains recorded music; refusing a second mix')
    track = output.with_suffix('.score.wav')
    stem = output.with_suffix('.ducked.wav')
    license_record = compose(track, seconds, identity, topic, format_name, heartbeat)
    filters = ('[0:a]aformat=sample_rates=24000:channel_layouts=stereo,asplit=2[voice][sc];'
               '[1:a]aformat=sample_rates=24000:channel_layouts=stereo[music];'
               '[music][sc]sidechaincompress=threshold=0.025:ratio=6:attack=15:release=350[duck];'
               '[duck]asplit=2[bed][stem];[voice][bed]amix=inputs=2:duration=first:normalize=0,'
               'alimiter=limit=0.92:level=0:latency=1[mixed]')
    command = [ffmpeg, '-hide_banner', '-v', 'error', '-nostdin', '-n', '-i', str(source),
          '-i', str(track), '-filter_complex', filters, '-map', '0:v:0', '-map', '[mixed]',
          '-map', '0:s?', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '128k', '-c:s', 'copy',
          '-movflags', '+faststart', '-t', str(seconds), str(output),
          '-map', '[stem]', '-c:a', 'pcm_s16le', str(stem)]
    if heartbeat:
        from integrations import youtube_local_render as media
        media.run(command, heartbeat=heartbeat)
    else:
        _run(command)
    qa = audio_qa(output, ffmpeg, seconds, source, stem)
    record = {'version': VERSION, 'track': track.name, 'license': license_record,
              'ducked_stem': stem.name, 'ducked_stem_sha256': sha256(stem),
              'output_sha256': sha256(output), 'audio_qa': qa, 'ducking': 'speech sidechain compression'}
    _write_json(sidecar, record)
    return record


def verified_record(video):
    """Validate an adjacent record and its asset hashes before reusing a mix."""
    video = Path(video)
    sidecar = Path(str(video) + '.music.json')
    record = json.loads(sidecar.read_text(encoding='utf-8'))
    if (record.get('version') != VERSION or record.get('output_sha256') != sha256(video)
            or record.get('audio_qa', {}).get('accepted') is not True
            or record.get('audio_qa', {}).get('full_decode') is not True
            or not record.get('license', {}).get('license')):
        raise ValueError('Invalid music provenance or audio QA')
    if record.get('mode') != 'inherited':
        for key, expected in (('track', record['license']['sha256']),
                              ('ducked_stem', record['ducked_stem_sha256'])):
            name = record.get(key, '')
            if not name or Path(name).name != name or sha256(video.parent/name) != expected:
                raise ValueError('Music asset integrity failure')
    return record


def inherit(source, output, seconds, ffmpeg, offset=0):
    """Record a cut of a verified mix without adding another music layer."""
    parent = verified_record(source)
    qa = audio_qa(output, ffmpeg, seconds)
    record = {'version': VERSION, 'mode': 'inherited', 'license': parent['license'],
              'parent_output_sha256': parent['output_sha256'], 'source_offset_seconds': offset,
              'output_sha256': sha256(output), 'audio_qa': qa,
              'ducking': 'inherited from verified source mix'}
    _write_json(Path(str(output) + '.music.json'), record)
    return record
