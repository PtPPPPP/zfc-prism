"""Use the actual Thumb kernels for errors, instruction counts and comparison strips."""
import json
import math
from pathlib import Path
import subprocess
import sys
sys.path.append("/usr/lib/python3/dist-packages")
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from nv33_table import OUT, OLD, ROOT
from nv65_verify import execute, stats, SHA
from zfc_prism.assembly import disassemble

MODES=("65","33-hard","33-soft")
TESTS=("7908","7909","valid","stress","ramps","photo")


def compile_text(files,symbol):
    versions=[]
    for base in (0x10000,0x20000):
        elf=OUT/f"{symbol}-{base:x}.elf"
        subprocess.run(["arm-none-eabi-gcc","-mcpu=cortex-a9","-mthumb","-mfloat-abi=soft",
            "-O2","-ffreestanding","-fno-strict-aliasing","-nostdlib","-Wall","-Wextra","-Werror",
            f"-Wl,--build-id=none,-Ttext={base:#x},-e,{symbol}",
            *(ROOT/"src/media"/f for f in files),"-o",elf],check=True)
        binfile=elf.with_suffix(".bin")
        subprocess.run(["arm-none-eabi-objcopy","-j",".text","-O","binary",elf,binfile],check=True)
        raw=binfile.read_bytes()
        symbols=subprocess.check_output(["arm-none-eabi-nm","-S",elf],text=True)
        assert "__aeabi" not in symbols
        offsets={s[-1]:int(s[0],16)-base for s in map(str.split,symbols.splitlines()) if s[-2]=="T"}
        lengths={s[-1]:int(s[1],16) for s in map(str.split,symbols.splitlines()) if len(s)==4 and s[2]=="T"}
        assert not any(i.mnemonic.startswith(("v","sdiv","udiv")) for i in disassemble(raw,base))
        versions.append((raw,offsets,lengths))
    assert versions[0]==versions[1]
    return versions[0]


def cache_lines(data,side):
    step=256//(side-1)
    pixels=data[:,[0,2,3,1,2,3]].reshape(-1,3).astype(int)
    coords,frac=divmod(pixels,step)
    strides=np.array([1,side,side*side])
    base=coords@strides
    touched=set(base//16)
    if side==33:
        # The four unconditional loads also fetch vertices with zero weight.
        order=np.argsort(-frac,axis=1,kind="stable")
        for col in np.cumsum(strides[order],axis=1).T:
            touched.update((base+col)//16)
    else:
        for k in range(1,step):
            touched.update((base+((frac>=k)@strides))//16)
    all_lines=math.ceil(side**3/16)
    return dict(unique=len(touched),total=all_lines,percent=100*len(touched)/all_lines)


def describe(data):
    result={}
    for k,frame in zip(("Y","Cb","Cr"),(data[:,:2].reshape(120,160),data[:,2].reshape(120,80),
                                         data[:,3].reshape(120,80))):
        p=np.bincount(frame.ravel())/frame.size
        p=p[p>0]
        corr=lambda x:np.corrcoef(x[:,:-1].ravel(),x[:,1:].ravel())[0,1]
        result[k]=dict(entropy=-sum(p*np.log2(p)),horizontal=corr(frame),vertical=corr(frame.T))
    return dict(channels=result,coverage={s:cache_lines(data,s) for s in (65,33)})


def rgb(data):
    y,u,v=data[:,[0,2,3,1,2,3]].reshape(-1,3).astype(float).T
    u-=128
    v-=128
    return np.rint(np.stack((y+1.402*v,y-.344136*u-.714136*v,y+1.772*u),1)).clip(0,255).astype('u1')


def compare(samples,ref):
    error=np.abs(samples.astype(float)-ref)
    def psnr(d):
        mse=(d*d).mean()
        return 10*math.log10(255**2/mse) if mse else None
    return dict(**stats(error.ravel().tolist()),psnr=psnr(error),
                rgb_psnr=psnr(rgb(samples).astype(float)-rgb(ref)))


def visuals(outputs):
    font=ImageFont.truetype("DejaVuSans.ttf",17)
    bg="#121b29"
    photo=Image.new("RGB",(1024,452),bg)
    draw=ImageDraw.Draw(photo)
    frames=["source","ref",*MODES]
    labels=["Input","RGB17 reference","65³","33³ hard","33³ soft"]
    for i,(key,name) in enumerate(zip(frames,labels)):
        x=12+i*202
        draw.text((x,14),name,fill="white",font=font)
        pixels=rgb(outputs["nonlinear","photo",key]).reshape(120,160,3)
        photo.paste(Image.fromarray(pixels).resize((192,144),Image.Resampling.NEAREST),(x,46))
        if i>=2:
            ref=rgb(outputs["nonlinear","photo","ref"]).reshape(120,160,3)
            err=np.clip(np.abs(pixels.astype(int)-ref)*32,0,255).astype("u1")
            photo.paste(Image.fromarray(err).resize((192,144),Image.Resampling.NEAREST),(x,244))
    draw.text((12,241),"RGB absolute error ×32",fill="white",font=font)
    draw.text((12,408),"160 × 120  /  NV16  /  photo by danielbuechele (CC BY 2.0)  /  cropped and graded",fill="#afc7da",font=font)
    photo.save(OUT/"photo.png")
    image=Image.new("RGB",(1192,624),bg)
    draw=ImageDraw.Draw(image)
    for j,kind in enumerate(("nonlinear","curve")):
        x=124+j*536
        draw.text((x,14),kind.title(),font=font,fill="white")
        for i,key in enumerate(frames[1:]):
            ramp=rgb(outputs[kind,"ramps",key]).reshape(4,256,3)
            for k in range(4):
                y=50+k*141+i*31
                if j==0:
                    draw.text((12,y+4),labels[i+1] if i else "Reference",font=font,fill="white")
                image.paste(Image.fromarray(ramp[k:k+1]).resize((512,31),Image.Resampling.NEAREST),(x,y))
    image.save(OUT/"ramps.png")


def run():
    results={}
    outputs={}
    load=lambda name:np.frombuffer((OUT/name).read_bytes(),"u1").reshape(-1,4)
    for mode in MODES:
        side=mode[:2]
        binary,off,lens=compile_text([f"nv{side}.c",f"nv{side}.S"],f"nv{side}_run")
        kernel=(binary,off[f"nv{side}_run"])
        res=results[mode]=dict(bytes=len(binary),assembly=lens[f"nv{side}_pairs"],sha256=SHA(binary))
        for kind in ("nonlinear","identity","curve"):
            path=OLD/f"{kind}.nv65" if side=="65" else OUT/f"{kind}-{mode[3:]}.nv33"
            table=path.read_bytes()
            if kind=="nonlinear":
                res["table_bytes"]=len(table)
                pair=(OUT/"7909.pairs").read_bytes()
                a,b=[execute(kernel,table,pair*n,True,profile=True)[1] for n in (2,4)]
                res["instructions_per_pixel"]=(b-a)/384
            metrics=res[kind]={}
            group=[]
            for test in TESTS:
                src=load(test+".pairs")
                ref=load(f"{kind}-{test}.ref")
                out,_=execute(kernel,table,src.tobytes(),True)
                actual=np.frombuffer(out,"u1").reshape(-1,4)
                if kind=="identity":
                    assert out==src.tobytes(),(mode,test)
                if test!="photo":
                    group.extend(np.abs(ref.astype(int)-actual).ravel().tolist())
                metrics[test]=compare(actual,ref)
                outputs[kind,test,"source"]=src
                outputs[kind,test,"ref"]=ref
                outputs[kind,test,mode]=actual
                if test=="photo" and kind=="nonlinear":
                    (OUT/f"photo-{mode}.nv16").write_bytes(actual[:,:2].tobytes()+actual[:,2:].tobytes())
            metrics["combined"]=stats(group)
            assert len(group)==68352
        print(mode,res["bytes"],res["assembly"],res["instructions_per_pixel"],res["nonlinear"]["combined"],flush=True)
    report=dict(kernels=results,photo=describe(load("photo.pairs")))
    (OUT/"accuracy.json").write_text(json.dumps(report,indent=2)+"\n")
    visuals(outputs)


if __name__=="__main__":
    run()
