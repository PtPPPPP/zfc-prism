"""Reconcile isolated evidence and create a deterministic review archive."""
import json
import re
import xml.etree.ElementTree as ET
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
from build_dma640 import OUT, ROOT, TARGET
from read_dma640 import parse
from zfc_prism.wlcp import unpack_wlcp


def digest(data):
    return sha256(data).hexdigest()


def baseline():
    suite=ET.parse(OUT/"previous.xml").find("testsuite")
    assert [int(suite.get(k)) for k in ("tests","errors","failures","skipped")]==[309,0,0,0]
    rows=[]
    for name,count in (("target",42),("extra",15),("preflight",7)):
        log=(OUT/f"{name}.log").read_text()
        assert re.search(rf"\b{count} passed\b",log) and "failed" not in log and "skipped" not in log
    stage=Path((OUT/"verify_photo_stage_qemu.log").read_text().splitlines()[0])
    for r in json.loads((stage/"menus.json").read_text())["menus"]:
        assert r["wl_log"]=="S=01\r\n" and r["cell"]==1 and r["copy_reject"]==r["unmodeled"]==0
        rows.append("stage/"+r["language"])
    for name,r in json.loads((stage/"summary.json").read_text())["cases"].items():
        assert r["wl_log"]=="S=01" and not any(r["alerts"].values()) and r["unchanged_source"]
        rows.append("stage/"+name)
    old={}
    for line in (OUT/"archive.sha256").read_text().splitlines():
        expected,path=line.split(maxsplit=1)
        path=Path(path)
        assert digest(path.read_bytes())==expected
        old[path.name]=expected
    for v in ("v2","v3"):
        rel=Path("outputs/phase3")/f"lut-bench-{v}"
        report=json.loads((OUT/"regression/zfc-prism-main"/rel/"qemu.json").read_text())
        assert report["wlcp_sha256"]==digest((ROOT/rel/f"CPU640-{v}.wlcp").read_bytes())
        for r in report["boots"]:
            assert r["cell"]==1 and r["copy_reject"]==r["unmodeled"]==0 and r["log"].startswith("S=01")
            rows.append(v+"/"+r["label"])
    assert len(set(rows))==16
    return dict(baseline_passed=309,skipped=0,baseline_boots=rows,unchanged_archives=old,
                new_tests_passed=36,related_rechecks=28)


def package():
    binary=TARGET.read_bytes()
    unpack_wlcp(binary)
    sha=digest(binary)
    assert sha=="faaafaf7ea64504518cf39ac9d54ae69603ddab95cf19f4dc8f4c9ce14e9d953"
    summary=baseline()
    docs=["PHASE3-DMA640-PLAN.md","DMA640-CHECKLIST.md"]
    items={name:(ROOT/"docs"/name).read_bytes() for name in docs}
    assert sha.encode() in items[docs[0]]
    items[TARGET.name]=binary
    items["read_dma640.py"]=(ROOT/"tools/read_dma640.py").read_bytes()
    for name in ("static","qemu","oom","trace","negative-control"):
        data=(OUT/f"{name}.json").read_bytes()
        report=json.loads(data)
        if name=="static":
            assert report["sha256"]==sha
        if name in ("qemu","oom"):
            assert report["wlcp_sha256"]==sha
        if name=="qemu":
            assert sorted(parse(bytes.fromhex(b["record"]))["status"] for b in report["boots"])==[1,2,3]
        items[f"evidence/{name}.json"]=data
    items["evidence/regression.json"]=(json.dumps(summary,indent=2)+"\n").encode()
    for name in ("target","extra","preflight"):
        items[f"evidence/{name}.log"]=(OUT/f"{name}.log").read_bytes()
    items["SHA256SUMS"]="".join(f"{digest(data)}  {name}\n" for name,data in sorted(items.items())).encode()
    archive=OUT/"DMA640-review.zip"
    with ZipFile(archive,"w") as z:
        for name,data in sorted(items.items()):
            entry=ZipInfo(name,date_time=(2026,12,12,0,0,0))
            entry.external_attr=0o100644<<16
            z.writestr(entry,data,compress_type=ZIP_DEFLATED,compresslevel=9)
    with ZipFile(archive) as z:
        assert not z.testzip() and all(z.read(k)==v for k,v in items.items())
        assert [n for n in z.namelist() if n.lower().endswith((".pat",".wlcp",".bin"))]==[TARGET.name]
    for p in (archive,TARGET):
        line=f"{digest(p.read_bytes())}  {p.name}\n"
        p.with_name(p.name+".sha256").write_text(line)
        print(line.strip(),p.stat().st_size)


if __name__=="__main__":
    package()
