"""Windows Credential Manager storage for optional, explicitly authorized adapters."""
import ctypes, getpass, os, re, sys
from ctypes import wintypes as w

def target(platform,account):
    if platform not in ('instagram','facebook','linkedin','tiktok') or not re.fullmatch(r'[A-Za-z0-9:_-]{1,150}',account):
        raise ValueError('Invalid platform or account')
    return 'HermesContent/'+platform+'/'+account

def api():
    if os.name!='nt':raise RuntimeError('Windows Credential Manager required')
    class CREDENTIAL(ctypes.Structure):
        _fields_=[('Flags',w.DWORD),('Type',w.DWORD),('TargetName',w.LPWSTR),
                  ('Comment',w.LPWSTR),('LastWritten',w.FILETIME),('CredentialBlobSize',w.DWORD),
                  ('CredentialBlob',ctypes.POINTER(ctypes.c_ubyte)),('Persist',w.DWORD),
                  ('AttributeCount',w.DWORD),('Attributes',ctypes.c_void_p),
                  ('TargetAlias',w.LPWSTR),('UserName',w.LPWSTR)]
    lib=ctypes.WinDLL('advapi32',use_last_error=True)
    lib.CredReadW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,ctypes.POINTER(ctypes.POINTER(CREDENTIAL))]
    lib.CredReadW.restype=w.BOOL
    lib.CredWriteW.argtypes=[ctypes.POINTER(CREDENTIAL),w.DWORD];lib.CredWriteW.restype=w.BOOL
    lib.CredFree.argtypes=[ctypes.c_void_p]
    return lib,CREDENTIAL

def read(platform,account):
    lib,C=api();ptr=ctypes.POINTER(C)()
    if not lib.CredReadW(target(platform,account),1,0,ctypes.byref(ptr)):
        raise RuntimeError('Authorized credential unavailable')
    try:return ctypes.string_at(ptr.contents.CredentialBlob,ptr.contents.CredentialBlobSize).decode('utf-8')
    finally:lib.CredFree(ptr)

def store(platform,account,token):
    lib,C=api();name=target(platform,account);raw=token.encode('utf-8')
    if not raw or len(raw)>2560:raise ValueError('Invalid credential length')
    buf=(ctypes.c_ubyte*len(raw)).from_buffer_copy(raw)
    cred=C();cred.Type=1;cred.TargetName=name;cred.CredentialBlobSize=len(raw)
    cred.CredentialBlob=buf;cred.Persist=2;cred.UserName=account
    if not lib.CredWriteW(ctypes.byref(cred),0):raise RuntimeError('Credential storage failed')

if __name__=='__main__':
    if len(sys.argv)!=4 or sys.argv[1]!='store':
        raise SystemExit('Usage: python hermes_credentials.py store PLATFORM ACCOUNT')
    target(sys.argv[2],sys.argv[3])
    token=getpass.getpass('Authorized access token (hidden): ')
    store(sys.argv[2],sys.argv[3],token)
    print('Stored in Windows Credential Manager.')
