"""Bake red-fastest RGB17 to NV33. Host-only floating point, no changes to NV65."""
import argparse
from hashlib import sha256
from pathlib import Path
import struct
import tempfile
import numpy as np
from nv65_table import cube17, transform, inputs, reference, ROOT
from preview_lut import pack_lut17

OUT=ROOT/"outputs/phase3/lut-bench-v3"
OLD=ROOT/"outputs/phase3/lut-bench"
SCENE="8378025ad2519d649d02e32bd98990db4ab572357d9f09841c2fbfbb4fefad29"


def descriptor():
    result=bytearray()
    for i in range(512):
        fractions=[(i>>(3*j))&7 for j in range(3)]
        a,b,c=sorted(range(3),key=fractions.__getitem__,reverse=True)
        x,y,z=[fractions[k] for k in (a,b,c)]
        result+=struct.pack("<4B2H",8-x,x-y,y-z,z,4*33**a,4*(33**a+33**b))
    return bytes(result)


def bake(table,soft=False):
    v,u,y=np.indices((33,33,33))
    samples=np.stack([y.ravel(),u.ravel(),v.ravel()],axis=1)*8
    values=transform(samples,table)
    if soft and table!=cube17("identity"):
        # Mark the one-node Chebyshev shell around the in-gamut RGB nodes.
        yy,cb,cr=samples.astype(float).T
        cb-=128
        cr-=128
        rgb=np.stack([yy+1.402*cr,yy-.344136*cb-.714136*cr,yy+1.772*cb],axis=1)
        inside=((rgb>=0)&(rgb<=255)).all(axis=1)
        pad=np.pad(inside.reshape(33,33,33),1)
        neighbor=np.zeros((33,33,33),dtype=bool)
        for i,j,k in np.ndindex(3,3,3):
            neighbor |= pad[i:i+33,j:j+33,k:k+33]
        shell=neighbor.ravel() & ~inside
        # Reflect along the outward RGB normal at the closest box point.
        # Sample the interior using the same tetrahedral RGB transform.
        edge=rgb[shell].clip(0,255)
        mirror=2*edge-rgb[shell]
        r,g,b=mirror.T
        l=.299*r+.587*g+.114*b
        inward=np.stack([l,128+(b-l)/1.772,128+(r-l)/1.402],axis=1)
        values[shell]=np.clip(2*values[shell]-transform(inward,table),0,255)
    y,u,v=np.floor(values+.5).astype("<u4").T
    assert max(y.max(),u.max(),v.max())<=256
    return descriptor()+((y<<23)|(v<<12)|u).astype("<u4").tobytes()


def photo():
    from PIL import Image
    src=OUT/"china.jpg"
    if sha256(src.read_bytes()).hexdigest()!=SCENE:
        raise ValueError("Expected scikit-learn china.jpg by danielbuechele")
    with Image.open(src) as im:
        rgb=np.asarray(im.crop((0,122,160,242))).astype(float).reshape(-1,2,3)
    r,g,b=rgb.transpose(2,0,1)
    y=.299*r+.587*g+.114*b
    u=128+((b-y)/1.772).mean(axis=1)
    v=128+((r-y)/1.402).mean(axis=1)
    return np.floor(np.column_stack([y,u,v])+.5).clip(0,255).astype('u1')


def fixtures():
    OUT.mkdir(parents=True,exist_ok=True)
    tests=inputs()
    assert set(tests)=={"7908","7909","ramps","valid","stress"}
    tests["photo"]=photo()
    for label,data in tests.items():
        (OUT/(label+".pairs")).write_bytes(data.tobytes())
    frame=tests["photo"]
    (OUT/"photo.nv16").write_bytes(frame[:,:2].tobytes()+frame[:,2:].tobytes())
    for kind in ("nonlinear","identity","curve"):
        table=cube17(kind)
        for mode in ("hard","soft"):
            (OUT/f"{kind}-{mode}.nv33").write_bytes(bake(table,mode=="soft"))
        for name,data in tests.items():
            (OUT/f"{kind}-{name}.ref").write_bytes(reference(data,table).tobytes())


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fixtures",action="store_true")
    ap.add_argument("--cube",type=Path)
    ap.add_argument("--output",type=Path)
    ap.add_argument("--mode",choices=("hard","soft"),default="hard")
    args=ap.parse_args()
    if args.fixtures:
        fixtures()
    elif args.cube and args.output:
        with tempfile.TemporaryDirectory() as tmp:
            rgb=Path(tmp)/"lut.rgb"
            pack_lut17(args.cube,rgb)
            with args.output.open("xb") as f:
                f.write(bake(rgb.read_bytes(),args.mode=="soft"))
    else:
        ap.error("use --fixtures or --cube FILE --output FILE")
