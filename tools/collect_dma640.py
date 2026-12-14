"""Read only one new frame and DM64 from the verified test volume, archive locally."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import subprocess

from read_dma640 import inspect, parse, N

ROOT=Path(__file__).resolve().parents[1]
HOME=ROOT/"outputs/phase3/camera-baseline"
DEPLOY=ROOT/"outputs/phase3/dma640/deployment-20261212-185703"
SHA="faaafaf7ea64504518cf39ac9d54ae69603ddab95cf19f4dc8f4c9ce14e9d953"


def compare(record):
    if record["status"]!=1:
        return {"comparison":"bypass, no complete frame timing"}
    base=json.loads((HOME/"cpu640-v3-three-runs.json").read_text())
    cases=[]
    for run in base["runs"]:
        r=json.loads((HOME/run["folder"]/"result.json").read_text())
        g=next(g for g in r["groups"] if g["name"]=="65_photo")
        if r["mask"] or g["rows_done"]!=120:
            raise ValueError("Incomplete baseline")
        cases.append(g)
    result={"scope":"160x120 menu photo scaled by pixels, no CPU frequency inference"}
    for key,field in (("lut_us","us"),("clean_us","clean_us")):
        times=[g[field]*N/19200 for g in cases]
        ref=median(times)
        result[key]=dict(menu_scaled_us=times,median_us=ref,actual_us=record[key],
                         delta_pct=100*(record[key]/ref-1))
    result["lut_L_seconds_linear"]=record["lut_us"]*5568*3712/N/1e6
    return result


def extract(jpg,out):
    # Parse SOF marker dimensions first. Only extract a unique full-size preview.
    result=inspect(jpg)
    matches=[s for s in result["streams"] if (s["width"],s["height"])==(640,424)]
    if len(matches)!=1:
        result["preview"]="absent or ambiguous"
        return result
    row=matches[0]
    start=row["offset"]
    # The standalone preview may itself have APP segments with nested thumbnails.
    # Walk segment lengths, then scan entropy data with FF00 escaping and RST markers.
    pos=start+2
    while pos<len(jpg):
        if jpg[pos]!=255:
            raise ValueError("JPEG marker expected")
        while pos<len(jpg) and jpg[pos]==255:
            pos+=1
        marker=jpg[pos]
        pos+=1
        if marker==217:
            break
        if marker in (0,216):
            raise ValueError("unexpected marker")
        size=int.from_bytes(jpg[pos:pos+2],"big")
        if size<2:
            raise ValueError("invalid JPEG segment")
        pos+=size
        if marker==218:
            while True:
                pos=jpg.find(b"\xff",pos)
                if pos<0 or pos+1>=len(jpg):
                    raise ValueError("truncated JPEG")
                if jpg[pos+1] not in (0,*range(208,216)):
                    break
                pos+=2
    else:
        raise ValueError("missing EOI")
    payload=jpg[start:pos]
    (out/"preview640.jpg").write_bytes(payload)
    result["preview_sha256"]=sha256(payload).hexdigest()
    result["preview"]="review stripes/colour" if row["suspect_lines"] else "no suspect lines"
    return result


def collect(card,display):
    device=Path("/dev/disk/by-uuid/5AD1-6B03")
    z=card/"ZFC"
    if not card.is_mount() or card.stat().st_dev!=device.stat().st_rdev or z.stat().st_dev!=card.stat().st_dev:
        raise ValueError("Wrong volume")
    if sha256((z/"WL.PAT").read_bytes()).hexdigest()!=SHA:
        raise ValueError("Wrong WLCP")
    before=json.loads((DEPLOY/"dcim-before.json").read_text())
    fresh=[]
    for p in (card/"DCIM").rglob("*"):
        if p.suffix.lower() not in (".jpg",".jpeg",".mpo") or not p.is_file():
            continue
        name=str(p.relative_to(card))
        if name not in before or p.stat().st_size!=before[name][0]:
            fresh.append(p)
    out=HOME/datetime.now().strftime("dma640-%Y%m%d-%H%M%S")
    out.mkdir()
    print(out,flush=True)
    def archive(path):
        dest=out/path.name
        with dest.open("xb") as f:
            f.write(path.read_bytes())
        if path.read_bytes()!=dest.read_bytes():
            raise IOError("copy verification failed")
        return dest
    (out/"display.txt").write_text(display+"\n")
    for n in ("WL.LOG","DMA640.BIN"):
        if (z/n).is_file():
            archive(z/n)
    result={"candidates":[str(p.relative_to(card)) for p in fresh],"module_sha256":SHA}
    if len(fresh)==1:
        photo=archive(fresh[0])
    log=out/"WL.LOG"
    result["loaded"]=log.is_file() and log.read_bytes()==b"S=01\r\n"
    if (out/"DMA640.BIN").is_file():
        record=parse((out/"DMA640.BIN").read_bytes())
        result["record"]=record
        result["er_matches"]=record["er"] in display.upper()
        result["timing"]=compare(record)
    if len(fresh)==1:
        result["image"]=extract(photo.read_bytes(),out)
        proc=subprocess.run(["ffmpeg","-v","error","-xerror","-i",str(photo),"-frames:v","1","-f","null","-"],
                            capture_output=True)
        result["main_decoded"]=proc.returncode==0
    result["needs_manual_review"]=True
    (out/"result.json").write_text(json.dumps(result,indent=2)+"\n")
    (out/"SHA256SUMS").write_text("".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                                         for p in sorted(out.iterdir()) if p.is_file()))
    print(json.dumps(result,indent=2))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("display")
    cli.add_argument("--card",type=Path,default=Path("/media/ptp/NIKON Z FC"))
    options=cli.parse_args()
    collect(options.card,options.display)
