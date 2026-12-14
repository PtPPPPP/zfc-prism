"""Synthetic single-line faults across a host JPEG round trip. No device I/O."""
import json
from pathlib import Path
import subprocess
import numpy as np
from nv65_table import OUT


def roundtrip(data,w,h):
    ff=["ffmpeg","-v","error","-threads","1"]
    enc=ff+["-f","rawvideo","-s",f"{w}x{h}","-pix_fmt","yuvj422p","-i","pipe:0",
            "-c:v","mjpeg","-q:v","2","-threads","1","-f","mjpeg","pipe:1"]
    dec=ff+["-f","mjpeg","-i","pipe:0","-pix_fmt","yuvj422p","-f","rawvideo","pipe:1"]
    jpg=subprocess.run(enc,input=data,stdout=subprocess.PIPE,check=True).stdout
    return subprocess.run(dec,input=jpg,stdout=subprocess.PIPE,check=True).stdout


def test(w,h):
    n=w*h
    ref=np.zeros(2*n,dtype='u1')
    ref[:n]=197
    ref[n::2]=40
    ref[n+1::2]=64
    old=255-ref
    trials=[("none",None)]
    for plane,start in (("y",0),("uv",n)):
        for relative in (0,n//2//64*64,n-64, (w//64)*64 if w%64 else 5*w+64):
            trials.append((plane,start+relative))
    batch=[]
    for name,off in trials:
        src=ref.copy()
        if off is not None:
            src[off:off+64]=old[off:off+64]
        batch.append(src[:n].tobytes()+src[n::2].tobytes()+src[n+1::2].tobytes())
    decoded=np.frombuffer(roundtrip(b"".join(batch),w,h),'u1').reshape(len(trials),2*n)
    results=[]
    for (name,off),data in zip(trials,decoded,strict=True):
        got=data.copy()
        got[n::2]=data[n:n+n//2]
        got[n+1::2]=data[n+n//2:]
        errors=np.abs(got.astype(int)-ref)
        flagged=np.flatnonzero((errors.reshape(-1,64)>48).sum(axis=1)>=32)
        assert flagged.tolist()==([] if off is None else [off//64])
        results.append(dict(plane=name,offset=off,flagged=flagged.tolist(),
                          min_abs_delta=int(errors[off:off+64].min()) if off is not None else 0))
    return results


if __name__=="__main__":
    result={f"{w}x{h}":test(w,h) for w,h in ((640,424),(160,120))}
    (OUT/"synthetic-stale.json").write_text(json.dumps(result,indent=2)+"\n")
    for label,items in result.items():
        print(label, len(items)-1, min(x['min_abs_delta'] for x in items if x["plane"]!="none"))
