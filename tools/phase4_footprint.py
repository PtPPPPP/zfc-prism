"""Pure host LUT line traces, no camera I/O. Run with system Python, NumPy, FFmpeg and OpenCV."""
from collections import OrderedDict
from hashlib import sha256
from pathlib import Path
import subprocess
import json
import cv2
import numpy as np
from dma640_jpeg import extract

ROOT=Path(__file__).resolve().parents[1]
MEDIA=ROOT/'outputs/phase3'
OUT=ROOT/'outputs/phase4'


def frame(jpeg,w,h):
    data=subprocess.run(['ffmpeg','-v','error','-xerror','-threads','1','-f','mjpeg','-i','pipe:0',
                         '-frames:v','1','-pix_fmt','yuvj422p','-f','rawvideo','pipe:1'],
                        input=jpeg,stdout=subprocess.PIPE,check=True).stdout
    assert len(data)==2*w*h
    a=np.frombuffer(data,'u1')
    y=a[:w*h].reshape(h,w)
    u,v=a[w*h:].reshape(2,h,w//2)
    if w!=640:
        y=cv2.resize(y,(640,424),interpolation=cv2.INTER_AREA)
        u,v=[cv2.resize(c,(320,424),interpolation=cv2.INTER_AREA) for c in (u,v)]
    return y.tobytes()+np.stack([u,v],axis=2).tobytes()


def lru(stream,capacity,sets=1):
    slots=[OrderedDict() for _ in range(sets)]
    misses=0
    for line in stream:
        s=slots[line%sets]
        if line in s:
            s.move_to_end(line)
        else:
            misses+=1
            if len(s)==capacity//sets:
                s.popitem(last=False)
            s[line]=1
    return misses


def analyze(data,w,side):
    # Both kernels use one 8-byte header entry per pixel. Model 33
    # revisiting the same descriptor before each node load.
    a=np.frombuffer(data,'u1').reshape(2,-1).astype(np.int32)
    y=a[0]
    u,v=np.repeat(a[1,::2],2),np.repeat(a[1,1::2],2)
    n=len(y)
    step=256//(side-1)
    key=y%step+step*(u%step+step*(v%step))
    base=y//step+side*(u//step+side*(v//step))
    zero=np.zeros(n,dtype=np.int32)
    if side==65:
        header=(MEDIA/'lut-bench/nonlinear.nv65').read_bytes()[:512]
        offs=np.frombuffer(header,'<u2').reshape(64,4)[key,:3]
        offsets=np.column_stack((zero,offs))
        mask=np.ones((n,4),bool)
    else:
        header=(MEDIA/'lut-bench-v3/nonlinear-hard.nv33').read_bytes()[:4096]
        words=np.frombuffer(header,'<u2').reshape(512,4)[key,2:].astype(np.int32)
        weights=np.frombuffer(header,'u1').reshape(512,8)[key,:4]
        assert (weights.sum(axis=1)==8).all()
        mask=weights!=0
        offsets=np.column_stack((zero,words//4,zero+1123))
    nodes=base[:,None]+offsets
    assert nodes.min()>=0 and nodes.max()<side**3
    lines=nodes//16
    unique=len(np.unique(lines))
    total=(side**3+15)//16
    stripe=np.array([len(np.unique(group)) for group in lines.reshape(-1,w*4,4)])
    # Include the header plus theoretical streaming scratch and destination.
    combined=stripe+np.array([len(np.unique(group)) for group in key.reshape(-1,w*4)//8])
    combined+=w*4*4//64
    def simulate(keep):
        hdr=key//8
        node_lines=lines+len(header)//64
        if side==33:
            trace=np.empty((n,8),dtype=np.int32)
            trace[:,::2]=hdr[:,None]
            trace[:,1::2]=node_lines
            select=np.ones(trace.shape,dtype=bool)
            select[:,1::2]=keep
            stream=trace[select].tolist()
        else:
            stream=np.column_stack((hdr,node_lines)).ravel().tolist()
        misses=lru(stream,512)
        return dict(fa16_misses=lru(stream,256),fa32_misses=misses,
                    fa32_miss_per_px=round(misses/n,6),set4_32_misses=lru(stream,512,128))
    result=dict(pixels=n,unique_node_lines=unique,possible_lines=total,
                node_coverage_pct=round(unique/total*100,3),node_KiB=unique/16,
                node_lines_per_pixel=round(1+np.mean(np.count_nonzero(np.diff(lines),axis=1)),4),
                stripe_min_median_p95_max=[int(x) for x in np.percentile(stripe,[0,50,95,100],method='higher')],
                stripes_over_512_lines=int((stripe>512).sum()),stripes_with_io_over_512=int((combined>512).sum()),
                cold_header_nodes=simulate(np.ones_like(mask)))
    if side==33:
        result.update(zero_weight_reads=int((~mask).sum()),zero_weight_pct=round(100*(~mask).mean(),3),
                      pruned_node_lines=len(np.unique(lines[mask])),ideal_nonzero=simulate(mask))
    return result


def run():
    path=next((MEDIA/'camera-baseline').glob('dma640-v3-*/DSC_7912.JPG'))
    jpg=path.read_bytes()
    assert sha256(jpg).hexdigest()=='7b20e9ebd8bb73a5f52b7d5a4bb762cf44df6713f17678f280d644fdf6be2a21'
    _,preview=extract(jpg)
    assert sha256(preview).hexdigest()=='025ef71291e012fe9fb2fa6e66b23b5d630764856b128b8d97d13b1e88f110ea'
    old=(MEDIA/'lut-bench-v3/photo.nv16').read_bytes()
    # Cross-check the v2 slice and the actual 65 descriptor against both shipped modules.
    prefix=old[:10240]+old[19200:29440]
    assert prefix in (MEDIA/'dma640-v2/DMA640-v2.wlcp').read_bytes()
    assert (MEDIA/'lut-bench/nonlinear.nv65').read_bytes()[:512] in (MEDIA/'dma640-v3/DMA640-v3.wlcp').read_bytes()
    data={'graded_preview':(frame(preview,640,424),640),
          'main_proxy':(frame(jpg,5568,3712),640),
          'v2_slice':(prefix,640),
          'old_160x120':(old,160)}
    result={}
    for label,(raw,w) in data.items():
        result[label]={str(s):analyze(raw,w,s) for s in (65,33)}
        result[label]['sha256']=sha256(raw).hexdigest()
    assert [result['old_160x120'][s]['unique_node_lines'] for s in ('65','33')]==[462,103]
    OUT.mkdir(exist_ok=True,parents=True)
    (OUT/'footprint.json').write_text(json.dumps(result,indent=2)+'\n')
    print(result)

if __name__=='__main__':
    run()
