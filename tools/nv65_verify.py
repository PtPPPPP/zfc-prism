"""Compare two fully assembled Thumb paths with the same floating references."""
from pathlib import Path
import hashlib
import json
import math
import struct
import subprocess
from unicorn import UC_HOOK_CODE
from zfc_prism.verify.unicorn_emu import UnicornHarness
from zfc_prism.assembly import disassemble
from photo_kernel import ROOT,build_kernel

OUT=ROOT/"outputs/phase3/lut-bench"
CODE,TABLE,JOB,PARAMS,SRC,DST=0x10000,0x200000,0x40000,0x41000,0x500000,0x700000
SHA=lambda b:hashlib.sha256(b).hexdigest()


def build_fast(*, bench=False):
    OUT.mkdir(parents=True,exist_ok=True)
    symbol="cpu_bench" if bench else "nv65_run"
    extra=[ROOT/"src/media/nv65_bench.c"] if bench else []
    images=[]
    for base in (CODE,CODE*2):
        elf=OUT/f"{symbol}-{base:x}.elf"
        binary=elf.with_suffix(".bin")
        subprocess.run(["arm-none-eabi-gcc","-mcpu=cortex-a9","-mthumb","-mfloat-abi=soft",
                        "-O2","-ffreestanding","-nostdlib","-Wall","-Wextra","-Werror",
                        f"-Wl,--build-id=none,-Ttext={base:#x},-e,{symbol}",
                        ROOT/"src/media/nv65.c",ROOT/"src/media/nv65.S",*extra,"-o",elf],check=True)
        subprocess.run(["arm-none-eabi-objcopy","-j",".text","-O","binary",elf,binary],check=True)
        raw=binary.read_bytes()
        symbols=subprocess.check_output(["arm-none-eabi-nm",elf],text=True)
        entry=next(int(s.split()[0],16) for s in symbols.splitlines() if s.endswith(" T "+symbol))
        assert "__aeabi" not in symbols
        assert not any(i.mnemonic.startswith(("v","sdiv","udiv")) for i in disassemble(raw,base))
        images.append((raw,entry-base))
    assert images[0]==images[1]
    return images[0]


def execute(kernel,table,pairs,fast,profile=False):
    raw,entry=kernel
    n=len(pairs)//2
    assert n%2==0 and n%64==0
    y=bytearray(n)
    uv=bytearray(n)
    y[::2],y[1::2],uv[::2],uv[1::2]=[pairs[i::4] for i in range(4)]
    emu=UnicornHarness()
    emu.write(CODE,raw)
    emu.write(TABLE,table)
    emu.write(SRC,bytes(y+uv))
    emu.write(DST-64,b"!"*(2*n+128))
    if fast:
        job=struct.pack("<8I",SRC,SRC+n,DST,DST+n,n,n,n,0)
    else:
        # Preserve the original 8 rows for slope comparisons.
        w,h=n//8,8
        job=struct.pack("<6I",PARAMS,DST,n*2,n,n,0)
        emu.write(PARAMS,bytes(184))
        emu.write(PARAMS+24,struct.pack("<BxHH",1,w,h))
        emu.write(PARAMS+112,struct.pack("<4I",SRC,SRC+n,w,w))
    emu.write(JOB,job)
    count=0
    def hook(*args):
        nonlocal count
        count+=1
    if profile:
        emu._uc.hook_add(UC_HOOK_CODE,hook,begin=CODE,end=CODE+len(raw)-1)
    def run():
        return emu.call_thumb(CODE+entry,(TABLE,len(table),JOB),max_insns=n*450+5000).r0
    assert run()==1
    first=count
    result=emu.read(DST,n*2)
    assert run()==0 and result==emu.read(DST,n*2)
    assert emu.read(SRC,n*2)==bytes(y+uv)
    assert emu.read(DST-64,64)==emu.read(DST+2*n,64)==b"!"*64
    out=bytearray(n*2)
    out[0::4],out[1::4]=result[:n:2],result[1:n:2]
    out[2::4],out[3::4]=result[n::2],result[n+1::2]
    return bytes(out),first


def stats(errors):
    values=sorted(errors)
    return dict(max=values[-1],mean=sum(values)/len(values),p99=values[math.ceil(len(values)*.99)-1],
                components=len(values))


def main():
    report={}
    for fast in (False,True):
        kernel=build_fast() if fast else build_kernel(OUT,stage=True)
        case=dict(bytes=len(kernel[0]),sha256=SHA(kernel[0]),tests={})
        report["nv65" if fast else "baseline"]=case
        for kind in ("identity","nonlinear","curve"):
            table=(OUT/(kind+(".nv65" if fast else ".rgb"))).read_bytes()
            result={}
            case["tests"][kind]=result
            errors=[]
            for label in ("7908","7909","valid","stress","ramps"):
                pairs=(OUT/f"{label}.pairs").read_bytes()
                ref=(OUT/f"{kind}-{label}.ref").read_bytes()
                observed,_=execute(kernel,table,pairs,fast)
                if kind=="identity":
                    assert observed==pairs
                e=[abs(a-b) for a,b in zip(ref,observed,strict=True)]
                result[label]=stats(e)
                errors.extend(e)
                if fast:
                    assert max(e) <= 3 and result[label]["p99"] <= 2
                if label=="ramps":
                    (OUT/f"{kind}-{'nv65' if fast else 'baseline'}.ramps").write_bytes(observed)
                    ys=bytes(v for i,v in enumerate(observed) if i%4<2)
                    yr=bytes(v for i,v in enumerate(ref) if i%4<2)
                    steps=[i for i in range(1,len(ys)) if i%256]
                    result["ramp_steps"]=dict(peak=max(abs(ys[i]-ys[i-1]) for i in steps),
                        max_step_error=max(abs(ys[i]-ys[i-1]-yr[i]+yr[i-1]) for i in steps),
                        neutral_reversals=sum(ys[i]<ys[i-1] for i in range(1,256)))
            result["all"]=stats(errors)
            print(fast,kind,result["all"],result["ramp_steps"],flush=True)
            if kind=="nonlinear":
                chart=(OUT/"7909.pairs").read_bytes()
                counts=[execute(kernel,table,chart*k,fast,True)[1] for k in (1,2,4)]
                ipp=(counts[2]-counts[1])/384
                case.update(counts=counts,ipp=ipp,estimate=round(ipp*5568*3712))
                print(counts,ipp,case["bytes"],case["sha256"],flush=True)
    assert report["baseline"]["ipp"] >= report["nv65"]["ipp"]*10
    assert report["nv65"]["tests"]["nonlinear"]["all"]["p99"] <= 1
    (OUT/"compare.json").write_text(json.dumps(report,indent=2)+"\n")


if __name__=="__main__":
    main()
