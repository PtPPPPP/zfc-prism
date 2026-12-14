"""All 8,480 zero-line positions, batched with spatially separated 8x8 DCT blocks."""
from pathlib import Path
from hashlib import sha256
import json
import subprocess

from read_dma640_v2 import N,W,H,expected,scan,decode,analyse
OUT=Path(__file__).resolve().parents[1]/"outputs/phase3/dma640-v2"


def encode(frame):
    raw=frame[:N]+frame[N::2]+frame[N+1::2]
    return subprocess.run(["ffmpeg","-v","error","-f","rawvideo","-s","640x424",
        "-pix_fmt","yuvj422p","-i","pipe:0","-c:v","mjpeg","-q:v","5",
        "-threads","1","-f","mjpeg","pipe:1"],input=raw,stdout=subprocess.PIPE,check=True).stdout


def main():
    buf=expected()
    q=json.loads((OUT/"qemu.json").read_text())
    assert q["boots"][0]["view_sha256"]==sha256(buf).hexdigest()
    jpg=encode(buf)
    (OUT/"reference.jpg").write_bytes(jpg)
    for case in q["boots"]:
        r=analyse(bytes.fromhex(case["record"]),case["log"].encode(),jpg)
        if case["status"]==1:
            assert r["scan"]["matches"] and r["scan"]["chroma_order"]=="CbCr"
        else:
            assert "scan" not in r
        assert not r["warnings"] and not r["probes"]["probe_errors"]
    trials=[]
    covered=set()
    for p,plane in enumerate(("Y","UV")):
        for row in range(8):
            for col in (0,1):
                frame=bytearray(buf)
                group={(plane,y*10+x) for y in range(row,H,8) for x in range(col,10,2)}
                for _,idx in group:
                    a=N*p+idx*64
                    frame[a:a+64]=bytes(64)
                result=scan(decode(encode(frame)),detail_limit=8480)
                reported={(f["plane"],f["index"]) for f in result["first"]}
                trials.append(dict(plane=plane,phase=[row,col],injected=len(group),
                                   missed=len(group-reported),extra=len(reported-group)))
                covered.update(group&reported)
    stats=dict(scope="host MJPEG q5 4:2:2, 32 batches, separate DCT blocks",
               hit=len(covered),total=2*N//64,extra=sum(r["extra"] for r in trials),trials=trials,
               reference_sha256=sha256(jpg).hexdigest(),nv16_sha256=sha256(buf).hexdigest())
    (OUT/"lines.json").write_text(json.dumps(stats,indent=2)+"\n")
    print(len(covered),"of",2*N//64,"matched, extra",stats["extra"])
    assert len(covered)==2*N//64 and stats["extra"]==0


if __name__=="__main__":
    main()
