"""Independent integer oracle for the seven 160x120 jobs, including zero weights."""
from pathlib import Path
import struct
from functools import lru_cache

OUT=Path(__file__).resolve().parents[1]/"outputs/phase3/lut-bench-v3"
N=160*120


@lru_cache
def source(index):
    if index in (0,2,5):
        return (OUT/"photo.nv16").read_bytes()
    if index in (1,4):
        return bytes(range(48,208))*120+bytes([128])*N
    seed=181
    result=bytearray()
    for _ in range(2*N):
        seed=(1664525*seed+1013904223)&0xffffffff
        result.append(seed>>24)
    return bytes(result)


def convert(data,table,side):
    step=256//(side-1)
    n=len(data)//2
    shift=22 if side==65 else 23
    nodes=memoryview(table)[512 if side==65 else 4096:].cast("I")
    def pixel(y,u,v):
        rem=(y%step,u%step,v%step)
        base=y//step+side*(u//step+side*(v//step))
        order=sorted(range(3),key=rem.__getitem__,reverse=True)
        a,b,c=[rem[k] for k in order]
        points=[nodes[base]]
        for axis in order:
            base+=side**axis
            points.append(nodes[base])
        weights=(step-a,a-b,b-c,c)
        return [sum(((p>>s)&511)*w for p,w in zip(points,weights))
                for s in (shift,0,shift-11)]
    result=bytearray(2*n)
    for j in range(0,n,2):
        a,b=[pixel(data[k],data[n+j],data[n+j+1]) for k in (j,j+1)]
        result[j]=(a[0]+step//2)//step
        result[j+1]=(b[0]+step//2)//step
        for c in (1,2):
            result[n+j+c-1]=(a[c]+b[c]+step)//(2*step)
    return bytes(result)


@lru_cache
def expected(index):
    data=source(index)
    if index==0:
        return data
    if index<4:
        return convert(data,(OUT.parent/"lut-bench/nonlinear.nv65").read_bytes(),65)
    return convert(data,(OUT/"nonlinear-hard.nv33").read_bytes(),33)


def signature(data):
    v=0
    for x in data[::64]:
        v=(v*33+x)&0xffffffff
    return v


if __name__=="__main__":
    print([signature(expected(i)) for i in range(7)])
