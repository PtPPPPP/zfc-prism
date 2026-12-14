"""Offline v3 load addresses. No cycle model or target instrumentation."""
from collections import OrderedDict
from hashlib import sha256
import json
import struct
from unicorn import UC_HOOK_MEM_READ
from lut_v3_expected import OUT as V3, source, N
from zfc_prism.verify.unicorn_emu import UnicornHarness

OUT=V3.parent/"dma640"
KERNEL=(V3/"lb3_main-10000.bin").read_bytes()


def replay(side,kind):
    offset,header,base,path={
        65:(0,512,0xC2D10E00,V3.parent/"lut-bench/nonlinear.nv65"),
        33:(524,4096,0xC2E1D340,V3/"nonlinear-hard.nv33")}[side]
    emu=UnicornHarness()
    code,src,dst,req=0x10000,0xC2BBFF80,0xC2BC9580,0x30000000
    data=source(kind)
    lut=path.read_bytes()
    emu.write(base,lut)
    emu.write(code,KERNEL)
    assert dst==src+2*N
    emu.write(src,data+bytes(2*N))
    refs=[]
    def observe(cpu,access,addr,size,value,user):
        assert addr%size==0 and addr//64==(addr+size-1)//64
        refs.append(addr)
    emu._uc.hook_add(UC_HOOK_MEM_READ,observe,begin=base,end=base+len(lut)-1)
    block=8*160
    for i in range(0,N,block):
        emu.write(req,struct.pack("<8I",src+i,src+N+i,dst+i,dst+N+i,block,block,block,0))
        assert emu.call_thumb(code+offset,(base,len(lut),req)).r0==1
    nodes=[a for a in refs if a>=base+header]
    assert len(nodes)==4*N and len(refs)==(7 if side==65 else 10)*N
    def distinct(unit,width):
        return round(sum(len({a//unit for a in nodes[i:i+width]})
                          for i in range(0,len(nodes),width))*width/len(nodes),4)
    def lru(lines):
        cache=OrderedDict()
        missed=0
        for a in refs:
            k=a//64
            if k in cache:
                cache.move_to_end(k)
            else:
                cache[k]=True
                missed+=1
                if len(cache)>lines:
                    cache.popitem(last=False)
        return round(missed/N,4)
    return dict(side=side,kind=["","smooth","photo","random"][kind],
                node_words_px=distinct(4,4),node_lines_px=distinct(64,4),
                node_lines_pair=distinct(64,8),node_4k_regions_px=distinct(4096,4),
                lut_reads_px=len(refs)//N,unique_node_lines=len({a//64 for a in nodes}),
                lru32_miss_px=lru(512),lru128_miss_px=lru(2048),
                source_sha256=sha256(data).hexdigest())


if __name__=="__main__":
    result=dict(scope="v3 emulated addresses, cold fully associative LUT-only LRU",
                kernel_sha256=sha256(KERNEL).hexdigest(),
                cases=[replay(s,k) for k in (1,2,3) for s in (65,33)])
    (OUT/"trace.json").write_text(json.dumps(result,indent=2)+"\n")
    for r in result["cases"]:
        print(*list(r.values())[:-1])
