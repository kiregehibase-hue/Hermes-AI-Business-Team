"""Read-only Windows memory diagnosis. Does not inspect process command lines."""
import ctypes, json, os, subprocess, sys
from ctypes import wintypes as w
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parent
def main():
    if os.name!='nt':raise RuntimeError('Windows required')
    class Status(ctypes.Structure):
        _fields_=[('length',w.DWORD),('load',w.DWORD)]+[(n,ctypes.c_ulonglong) for n in
            ('total_phys','avail_phys','total_page','avail_page','total_virtual','avail_virtual','extended')]
    class Performance(ctypes.Structure):
        _fields_=[('cb',w.DWORD)]+[(n,ctypes.c_size_t) for n in
            ('commit_total','commit_limit','commit_peak','physical_total','physical_available',
             'system_cache','kernel_total','kernel_paged','kernel_nonpaged','page_size')]+[
             (n,w.DWORD) for n in ('handles','processes','threads')]
    status=Status();status.length=ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):raise OSError('Memory status unavailable')
    if '--quick' in sys.argv:
        print(json.dumps({'physical_total_bytes':status.total_phys,'available_bytes':status.avail_phys,
                          'load_percent':status.load}))
        return
    p=Performance();p.cb=ctypes.sizeof(p)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(p),p.cb):raise OSError('Performance info unavailable')
    command=["powershell.exe","-NoProfile","-NonInteractive","-Command",
        "Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 15 "
        "ProcessName,Id,WorkingSet64,PrivateMemorySize64 | ConvertTo-Json -Compress"]
    r=subprocess.run(command,capture_output=True,text=True,timeout=30,check=True)
    data={'at':datetime.now(timezone.utc).isoformat(),'physical_total_bytes':status.total_phys,
          'physical_available_bytes':status.avail_phys,'memory_load_percent':status.load,
          'commit_total_bytes':p.commit_total*p.page_size,'commit_limit_bytes':p.commit_limit*p.page_size,
          'system_cache_bytes':p.system_cache*p.page_size,'kernel_nonpaged_bytes':p.kernel_nonpaged*p.page_size,
          'largest_working_sets':json.loads(r.stdout),
          'note':'Working sets can include shared pages and must not be summed as unique physical usage.'}
    dest=ROOT/'state/hermes-memory-diagnostics';dest.mkdir(parents=True,exist_ok=True)
    path=dest/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    with path.open('x',encoding='utf-8') as f:json.dump(data,f,indent=2)
    print(json.dumps({'evidence':str(path),'physical_total_bytes':status.total_phys,
                      'available_bytes':status.avail_phys,'load_percent':status.load,
                      'commit_bytes':data['commit_total_bytes'],'commit_limit_bytes':data['commit_limit_bytes']}))

if __name__=='__main__':main()
