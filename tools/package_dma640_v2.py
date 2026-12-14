"""Pack verified, frozen DMA640-v2 bytes and checks into a review-only ZIP."""
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZipFile,ZipInfo,ZIP_DEFLATED
import xml.etree.ElementTree as ET
from build_dma640_v2 import OUT,ROOT,TARGET
from read_dma640_v2 import analyse
from zfc_prism.wlcp import unpack_wlcp


def digest(data):
    return sha256(data).hexdigest()


def load(path):
    return json.loads(path.read_text())


def baseline():
    for line in (OUT/"baseline.sha256").read_text().splitlines():
        h,path=line.split(maxsplit=1)
        assert digest((ROOT/path).read_bytes())==h
    suite=ET.parse(OUT/"previous.xml").find("testsuite")
    assert [int(suite.get(k)) for k in ("tests","errors","failures","skipped")]==[345,0,0,0]
    for name,count in (("task",40),("reader",25)):
        log=(OUT/f"{name}.log").read_text()
        assert re.search(rf"\b{count} passed\b",log) and "failed" not in log and "skipped" not in log
    stage=Path((OUT/"verify_photo_stage_qemu.log").read_text().splitlines()[0])
    rows=[]
    for r in load(stage/"menus.json")["menus"]:
        assert r["wl_log"]=="S=01\r\n" and r["cell"]==1 and r["copy_reject"]==r["unmodeled"]==0
        rows.append("stage/"+r["language"])
    for name,r in load(stage/"summary.json")["cases"].items():
        assert r["wl_log"]=="S=01" and not any(r["alerts"].values()) and r["unchanged_source"]
        rows.append("stage/"+name)
    lab=OUT/"regression/zfc-prism-main"
    for folder,module,job in (("lut-bench-v2","CPU640-v2","verify_lut_v2_qemu"),
                              ("lut-bench-v3","CPU640-v3","verify_lut_v3_qemu"),
                              ("dma640","DMA640","verify_dma640_qemu")):
        rel=Path("outputs/phase3")/folder
        q=load(lab/rel/"qemu.json")
        assert q["wlcp_sha256"]==digest((ROOT/rel/(module+".wlcp")).read_bytes())
        for r in q["boots"]:
            assert r["copy_reject"]==r["unmodeled"]==0 and r["log"].startswith("S=01")
            assert r["label"] in (OUT/(job+".log")).read_text()
            rows.append(module+"/"+r["label"])
    oom=load(lab/"outputs/phase3/dma640/oom.json")
    assert oom["cell"]==10 and oom["wlcp_sha256"]==q["wlcp_sha256"]
    rows.append("DMA640/oom")
    assert len(set(rows))==20
    return dict(baseline_passed=345,skipped=0,baseline_boots=rows,new_tests_passed=65)


def package():
    binary=TARGET.read_bytes()
    unpack_wlcp(binary)
    sha=digest(binary)
    assert sha=="7f0df64be747cb37aa09285ffeaaeb8ed16db1de47252c23925ddf6a3d89bb6e"
    evidence=baseline()
    docs=["PHASE3-DMA640-V2-PLAN.md","DMA640-V2-CHECKLIST.md"]
    items={name:(ROOT/"docs"/name).read_bytes() for name in docs}
    assert sha.encode() in items[docs[0]]
    items[TARGET.name]=binary
    for tool in ("read_dma640_v2.py","dma640_bars.py","dma640_jpeg.py"):
        items[tool]=(ROOT/"tools"/tool).read_bytes()
    items["reference.jpg"]=(OUT/"reference.jpg").read_bytes()
    for name in ("static","qemu","oom","mmu","lines"):
        data=(OUT/f"{name}.json").read_bytes()
        report=json.loads(data)
        if name=="static":
            assert report["sha256"]==sha and report["bytes"]==len(binary)
        if name in ("qemu","oom","mmu"):
            assert report["wlcp_sha256"]==sha
        if name=="qemu":
            assert [r["status"] for r in report["boots"]]==[1,1,3]
            for b in report["boots"]:
                r=analyse(bytes.fromhex(b["record"]),b["log"].encode())
                assert not r["warnings"] and not r["probes"]["probe_errors"]
                assert b["copy_reject"]==b["unmodeled"]==0
                assert r["record"]["flags"]==int(b["label"].endswith("probe"))
        if name=="lines":
            assert report["hit"]==8480 and report["extra"]==0
            assert report["reference_sha256"]==digest(items["reference.jpg"])
        if name=="oom":
            assert report["cell"]==10
        items[f"evidence/{name}.json"]=data
    items["evidence/regression.json"]=(json.dumps(evidence,indent=2)+"\n").encode()
    for name in ("task.log","reader.log","baseline.sha256"):
        items[f"evidence/{name}"]=(OUT/name).read_bytes()
    items["SHA256SUMS"]="".join(f"{digest(data)}  {name}\n" for name,data in sorted(items.items())).encode()
    archive=OUT/"DMA640-v2-review.zip"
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
