"""Linux recording and on-VM OCR. k6 capture timestamps stay in milliseconds."""
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
import os
import subprocess


def encode(dest, frames, size):
    import av
    tick=Fraction(1,1000)
    with av.open(str(dest),'w',format='mp4',options={'movflags':'+faststart'}) as out:
        stream=out.add_stream('libx264',rate=30)
        stream.width,stream.height=size
        stream.pix_fmt='yuv420p'
        stream.codec_context.time_base=stream.time_base=tick
        stream.options={'preset':'veryfast','crf':'20','bf':'0','threads':'4'}
        end=0
        for start,length,picture in frames:
            frame=av.VideoFrame.from_image(picture)
            frame.pts,frame.time_base=start,tick
            for packet in stream.encode(frame):
                out.mux(packet)
            end=start+length
        if not end:
            raise ValueError('녹화 프레임 없음')
        # Finish the last hold interval without duplicating every intermediate frame.
        final=av.VideoFrame.from_image(picture)
        final.pts,final.time_base=end,tick
        for packet in stream.encode(final):
            out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)


def read_stats(folder):
    def recognize(image):
        run=subprocess.run(['/usr/bin/tesseract',str(image),'stdout','-l','eng','--psm','6'],
                           env=dict(os.environ,OMP_THREAD_LIMIT='1'),capture_output=True,timeout=25,check=True)
        return image.name,' '.join(run.stdout.decode('utf8').split())
    with ThreadPoolExecutor(4) as workers:
        return dict(workers.map(recognize,sorted(folder.glob('*.png'))))
