"""Bounded subprocess execution and Windows working-set measurements."""
import ctypes, json, os, subprocess, time
from contextlib import contextmanager
from pathlib import Path

def bounded_command(cmd):
    args=list(cmd)
    if args and Path(str(args[0])).stem.lower()=='ffmpeg':
        # Global filter pools and input decoding otherwise scale with CPU count.
        args[1:1]=['-filter_threads','1','-filter_complex_threads','1','-threads','2']
    return args

def memory(handle=None):
    if os.name!='nt':return {}
    try:
        from ctypes import wintypes as w
        class Counters(ctypes.Structure):
            _fields_=[('cb',w.DWORD),('faults',w.DWORD)]+[(n,ctypes.c_size_t) for n in
                ('peak_ws','ws','peak_paged','paged','peak_nonpaged','nonpaged',
                 'pagefile','peak_pagefile','private')]
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        psapi=ctypes.WinDLL('psapi',use_last_error=True)
        kernel.GetCurrentProcess.restype=w.HANDLE
        psapi.GetProcessMemoryInfo.argtypes=[w.HANDLE,ctypes.POINTER(Counters),w.DWORD]
        c=Counters();c.cb=ctypes.sizeof(c)
        if not psapi.GetProcessMemoryInfo(handle or kernel.GetCurrentProcess(),ctypes.byref(c),c.cb):return {}
        return {'working_set_bytes':c.ws,'peak_working_set_bytes':c.peak_ws,
                'private_bytes':c.private,'peak_commit_bytes':c.peak_pagefile}
    except (OSError,AttributeError,TypeError):return {}

def record(data,path=None):
    target=path or os.environ.get('HERMES_MEDIA_METRICS')
    if not target:return
    # The path is supplied by the coordinator for the current workflow only.
    try:
        with Path(target).open('a',encoding='utf-8') as f:
            f.write(json.dumps(data,allow_nan=False)+'\n')
    except OSError:pass  # Monitoring must never alter production or recovery.

@contextmanager
def metrics_scope(path):
    old=os.environ.get('HERMES_MEDIA_METRICS')
    os.environ['HERMES_MEDIA_METRICS']=str(path)
    try:yield
    finally:
        if old is None:os.environ.pop('HERMES_MEDIA_METRICS',None)
        else:os.environ['HERMES_MEDIA_METRICS']=old

def run(cmd,*,heartbeat=None,input=None,stdout=None,timeout=1800,metrics_path=None,**kw):
    """Run one child at a time, retaining peak counters without logging arguments."""
    start=time.monotonic();next_beat=start+30
    if heartbeat:heartbeat()
    cmd=bounded_command(cmd)
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE if input is not None else None,
                          stdout=stdout if stdout is not None else subprocess.PIPE,
                          stderr=subprocess.PIPE,**kw)
    out=err=None;peak={}
    try:
        first=True
        while True:
            try:
                out,err=proc.communicate(input=input if first else None,timeout=1)
                break
            except subprocess.TimeoutExpired:
                first=False
                sample=memory(int(proc._handle)) if os.name=='nt' else {}
                for k,v in sample.items():peak[k]=max(peak.get(k,0),v)
                now=time.monotonic()
                if now-start>=timeout:raise
                if heartbeat and now>=next_beat:
                    heartbeat();next_beat=now+30
        sample=memory(int(proc._handle)) if os.name=='nt' else {}
        for k,v in sample.items():peak[k]=max(peak.get(k,0),v)
    except BaseException:
        proc.kill();proc.communicate();raise
    finally:
        args=[str(x) for x in cmd]
        kind=('workflow_worker' if 'master' in args and 'resume' in args else
              'video_encode' if 'libx264' in args else
              'audio_mix' if any('sidechaincompress' in x for x in args) else
              'probe' if 'ffprobe' in Path(args[0]).stem.lower() else
              'audio_decode' if 's16le' in args else 'media_command')
        record({'at_unix':time.time(),'kind':kind,'pid':proc.pid,'exit_code':proc.returncode,
                'seconds':round(time.monotonic()-start,3),'memory':peak},metrics_path)
    if heartbeat:heartbeat()
    return subprocess.CompletedProcess(cmd,proc.returncode,out,err)
