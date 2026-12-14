"""Cross-check Thumb results against component-by-component integer arithmetic."""
import json
from nv33_verify import compile_text, execute, OUT, OLD, MODES, TESTS, describe
from lut_v3_expected import source, convert
import numpy as np


def planar(pairs):
    return pairs[:,:2].tobytes()+pairs[:,2:].tobytes()


def run():
    evidence={}
    for mode in MODES:
        side=int(mode[:2])
        raw,entry,_=compile_text([f"nv{side}.c",f"nv{side}.S"],f"nv{side}_run")
        rows=evidence[mode]={}
        for kind in ("nonlinear","curve","identity"):
            lut=(OLD/f"{kind}.nv65" if side==65 else OUT/f"{kind}-{mode[3:]}.nv33").read_bytes()
            count=0
            for name in TESTS:
                pairs=np.fromfile(OUT/(name+".pairs"),"u1").reshape(-1,4)
                actual,_=execute((raw,entry[f"nv{side}_run"]),lut,pairs.tobytes(),True)
                result=np.frombuffer(actual,"u1").reshape(-1,4)
                assert convert(planar(pairs),lut,side)==planar(result),(mode,name)
                count+=len(actual)
                if name=="ramps":
                    ramps=result[:,:2].astype(int).reshape(4,256)
                    steps=np.diff(ramps,axis=1)
                    rows[kind]=dict(components=None,neutral_reversals=int((steps[0]<0).sum()),
                        neutral_max_step=int(steps[0].max()),max_step=int(abs(steps).max()))
            rows[kind]["components"]=count
    noise=np.frombuffer(source(3),"u1").reshape(2,-1,2)
    data=noise.transpose(1,0,2).reshape(-1,4)
    evidence["random"]=describe(data)
    (OUT/"crosscheck.json").write_text(json.dumps(evidence,indent=2)+"\n")
    print(json.dumps(evidence))


if __name__=="__main__":
    run()
