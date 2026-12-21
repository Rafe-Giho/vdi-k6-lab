"""Windows Media Foundation H.264 sink. No desktop, microphone or other window capture."""
from contextlib import contextmanager, ExitStack
from uuid import UUID
import ctypes as c
from PIL import Image, ImageOps

P=c.c_void_p
U=c.c_uint32
I64=c.c_int64

def guid(value):
    return c.create_string_buffer(UUID(value).bytes_le)

def ok(hr):
    if hr<0:raise OSError('Media Foundation 0x%08x'%(hr&0xffffffff))

def method(obj,index,*args):
    # COM interface vtables (IMFAttributes, IMFSinkWriter, IMFSample, IMFMediaBuffer).
    addr=c.cast(obj,c.POINTER(c.POINTER(P)))[0][index]
    fn=c.WINFUNCTYPE(c.c_long,P,*(type(arg) for arg in args))(addr)
    hr=fn(obj,*args)
    if index!=2:ok(hr)

@contextmanager
def instance(factory,*args):
    obj=P()
    ok(factory(*args,c.byref(obj)))
    try:yield obj
    finally:method(obj,2)

def media_type(mt,w,h,compressed):
    def attr(i,key,value):method(mt,i,guid(key),value)
    base='-0000-0010-8000-00aa00389b71'
    attr(24,'48eba18e-f8c9-4687-bf11-0a74c9f96a8f',guid('73646976'+base))
    attr(24,'f7e34c9a-42e8-4714-b74b-cb29d72c35e5',guid(('34363248' if compressed else '00000016')+base))
    attr(21,'e2724bb8-e676-4806-b4b2-a8d6efb44ccd',U(2))
    attr(22,'1652c33d-d6b2-4012-b834-72030849a37d',I64((w<<32)+h))
    attr(22,'c459a2e8-3d2c-4e44-b132-fee5156c7bb0',I64((30<<32)+1))
    attr(22,'c6376a1e-8d0a-4027-be45-6d9a0ad39bb6',I64((1<<32)+1))
    if compressed:attr(21,'20332624-fb0d-4d9e-bd0d-cbf6786c102e',U(4_000_000))

def encode(path,frames,size):
    """frames yields (elapsed ms, duration ms, PIL image) in presentation order."""
    mf=c.WinDLL('mfplat.dll')
    sink=c.WinDLL('mfreadwrite.dll')
    ole=c.WinDLL('ole32.dll')
    w,h=size
    with ExitStack() as stack:
        ok(ole.CoInitializeEx(None,0))
        stack.callback(ole.CoUninitialize)
        ok(mf.MFStartup(0x20070,0))
        stack.callback(mf.MFShutdown)
        writer=stack.enter_context(instance(sink.MFCreateSinkWriterFromURL,str(path),None,None))
        idx=U()
        for compressed in (True,False):
            with instance(mf.MFCreateMediaType) as mt:
                media_type(mt,w,h,compressed)
                if compressed:method(writer,3,mt,c.pointer(idx))
                else:method(writer,4,idx,mt,P())
        method(writer,5)
        for start,ms,pic in frames:
            if pic.size!=size:pic=ImageOps.pad(pic,size,color='#14171b')
            data=pic.convert('RGB').tobytes('raw','BGRX',0,-1)
            with instance(mf.MFCreateMemoryBuffer,len(data)) as buf,instance(mf.MFCreateSample) as sample:
                memory=P()
                method(buf,3,c.pointer(memory),P(),P())
                try:c.memmove(memory,data,len(data))
                finally:method(buf,4)
                method(buf,6,U(len(data)))
                method(sample,42,buf)
                method(sample,36,I64(start*10000))
                method(sample,38,I64(ms*10000))
                method(writer,6,idx,sample)
        method(writer,11)
    with path.open('rb') as f:
        if f.read(8)[4:]!=b'ftyp' or path.stat().st_size<512:raise ValueError('MP4 verification failed')
