"""Package an offline review archive from existing results without touching media."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

from read_lut_v2 import parse, log_line

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/"outputs/phase3/lut-bench-v2"
DIGEST = "0f408f30ab692381ef970ef6edb8d26068b9c73206e74f6bfb7ed2bbc86c4120"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def packed(value):
    return (json.dumps(value,ensure_ascii=False,indent=2)+"\n").encode()


def assemble():
    files = {p:(ROOT/p).read_bytes() for p in (
        "src/media/nv65_v2.c","src/media/nv65_v2.S","src/media/nv65.c","src/media/nv65.S",
        "src/media/nv65.h","src/zfc_prism/loader/lut_benchmark_v2.py","tests/test_nv65_v2.py",
        "tools/build_lut_v2.py","tools/read_lut_v2.py","tools/verify_lut_v2_qemu.py",
        "tools/package_lut_v2.py")}
    files["README.md"]=(ROOT/"docs/CPU640-V2-REVIEW.md").read_bytes()
    files["CPU640-v2.wlcp"]=(OUT/"CPU640-v2.wlcp").read_bytes()
    assert sha(files["CPU640-v2.wlcp"])==DIGEST and DIGEST.encode() in files["README.md"]
    files["evidence/static.json"]=(OUT/"static.json").read_bytes()
    assert json.loads(files["evidence/static.json"])["sha256"]==DIGEST
    tests={}
    for name,count in (("base71",71),("base23",23),("v2",24)):
        root=ET.parse(OUT/(name+".xml"))
        cases=root.findall(".//testcase")
        assert len(cases)==count and all(root.find(".//"+t) is None for t in ("error","failure","skipped"))
        tests[name]=[x.attrib["classname"]+"."+x.attrib["name"] for x in cases]
    files["evidence/passed.json"]=packed(tests)
    baseline=Path((OUT/"base-qemu.log").read_text().splitlines()[0])
    old=json.loads((baseline/"summary.json").read_text())
    menus=json.loads((baseline/"menus.json").read_text())
    assert old["sha256"]==menus["wlcp_sha256"] and len(menus["menus"])==3
    for name,n in (("identity",0),("nonlinear",347),("missing",0)):
        c=old["cases"][name]
        assert c["changed"]==n and c["unchanged_source"] and not any(c["alerts"].values())
        assert c["wl_log"]=="S=01"
    for m in menus["menus"]:
        assert m["wl_log"]=="S=01\r\n" and m["copy_reject"]==m["unmodeled"]==0
        m.pop("png")
    files["evidence/base.json"]=packed(dict(controls=old,menus=menus))
    qdir=Path((OUT/"qemu-path.txt").read_text().strip())
    files["evidence/qemu.json"]=(OUT/"qemu.json").read_bytes()
    q=json.loads(files["evidence/qemu.json"])
    assert q["wlcp_sha256"]==DIGEST and len(q["boots"])==5
    for case in q["boots"]:
        d=qdir/case["label"]
        assert sha((d/"v2.png").read_bytes())==case["menu_sha256"]!=case["exit_sha256"]
        assert sha((d/"leave.png").read_bytes())==case["exit_sha256"]
        assert case["unmodeled"]==case["copy_reject"]==0
        data=(d/"LBCPU.BIN").read_bytes()
        assert sha(data)==case["data_sha256"]
        assert parse(data)==case["result"]
        assert case["log"].encode()==(d/"WL.LOG").read_bytes()==b"S=01\r\n"+log_line(case["result"])
        files["evidence/"+case["label"]+".hex"]=(data.hex()+"\n").encode()
    files["SHA256SUMS"]="".join(f"{sha(v)}  {k}\n" for k,v in sorted(files.items())).encode()
    return files


def main():
    files=assemble()
    path=OUT/"CPU640-v2-review.zip"
    with zipfile.ZipFile(path,"w") as z:
        for k,v in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(k),v,compress_type=zipfile.ZIP_DEFLATED)
    with tempfile.TemporaryDirectory(dir=OUT) as work, zipfile.ZipFile(path) as z:
        assert z.testzip() is None and set(z.namelist())==set(files)
        assert all(z.read(k)==v for k,v in files.items())
        assert not any(k.lower().endswith((".bin",".pat",".bi")) for k in z.namelist())
        z.extractall(work)
        subprocess.run(["sha256sum","--quiet","-c","SHA256SUMS"],cwd=work,check=True)
        for b in json.loads(files["evidence/qemu.json"])["boots"]:
            d=Path(work)
            (d/"record").write_bytes(bytes.fromhex((d/"evidence"/(b["label"]+".hex")).read_text()))
            (d/"summary").write_bytes(b["log"].encode())
            for args in (["record","--log","summary"],["summary"]):
                result=json.loads(subprocess.check_output([sys.executable,"-I","tools/read_lut_v2.py",*args],cwd=d))
                assert result["er"]==b["result"]["er"]
    line=f"{sha(path.read_bytes())}  {path.name}\n"
    path.with_suffix(".zip.sha256").write_text(line)
    print(line,len(files),path.stat().st_size)


if __name__=="__main__":
    main()
