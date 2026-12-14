"""Package the verified offline candidate only. Never create a card tree."""
from hashlib import sha256
import json
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from build_dma640_v3 import ROOT, OUT, TARGET
from read_dma640_v3 import read_records, diagnose
from zfc_prism.wlcp import unpack_wlcp


def digest(data):
    return sha256(data).hexdigest()


def package():
    blob=TARGET.read_bytes()
    h=digest(blob)
    assert len(blob)==1650296 and h=="f88a499bf19b23165fc4ad132b7c8d3847474c75476956db604a99302fb4d066"
    assert not unpack_wlcp(blob).init
    assert (OUT/"suite/zfc-prism-main/outputs/phase3/dma640-v3"/TARGET.name).read_bytes()==blob
    files={TARGET.name:blob}
    for name in ("DMA640-V3-CHECKLIST.md","PHASE3-DMA640-V3-PLAN.md"):
        files[name]=(ROOT/"docs"/name).read_bytes()
    assert h.encode() in files["PHASE3-DMA640-V3-PLAN.md"]
    for name in ("read_dma640_v3.py","dma640_stripes.py","dma640_jpeg.py"):
        files[name]=(ROOT/"tools"/name).read_bytes()
    for name in ("src/media/dma640_v3.c","src/media/dma640_v3.S","src/zfc_prism/loader/dma640_v3.py",
                 "src/zfc_prism/loader/dma640_v2.py","tools/build_dma640_v3.py",
                 "tools/dma640_v3_mmu.py","tests/test_dma640_v3.py","tests/test_dma640_v3_reader.py",
                 "tools/verify_dma640_v3_qemu.py","tools/verify_dma640_v3_mmu.py",
                 "tools/verify_dma640_v3_nomem.py","tools/replay_dma640_v3.py"):
        files["review/"+name]=(ROOT/name).read_bytes()
    suite=ET.parse(OUT/"suite.xml").getroot().find("testsuite")
    assert [int(suite.get(k)) for k in ("tests","failures","errors","skipped")]==[475,0,0,0]
    cases=[x.get("classname")+"."+x.get("name") for x in suite.findall("testcase")]
    assert len(cases)==475 and sum("test_dma640_v3" in c for c in cases)==65
    assert (OUT/"suite.log").read_text().count(" PASSED")==475
    status={}
    for group,count in (("old",8),("base",4)):
        jobs=dict(line.split() for line in (OUT/(group+".status")).read_text().splitlines())
        assert len(jobs)==count and set(jobs.values())=={"0"}
        status.update(jobs)
    checks=dict(tests=475,failed=0,skipped=0,errors=0,v3_tests=65,
                regression_exit_codes=status,wlcp_sha256=h,
                suite_xml_sha256=digest((OUT/"suite.xml").read_bytes()),
                suite_log_sha256=digest((OUT/"suite.log").read_bytes()),
                test_cases=cases)
    files["evidence/tests.json"]=(json.dumps(checks,indent=2)+"\n").encode()
    for line in (OUT.parent/"dma640-v2/baseline.sha256").read_text().splitlines():
        old,path=line.split()
        assert digest((ROOT/path).read_bytes())==old
    for name in ("DMA640-v2-review.zip","DMA640-v2.wlcp"):
        path=OUT.parent/"dma640-v2"/name
        assert digest(path.read_bytes())==path.with_suffix(path.suffix+".sha256").read_text().split()[0]
    reports={}
    for key in ("static","qemu","mmu","oom","rom","replay"):
        data=(OUT/(key+".json")).read_bytes()
        report=json.loads(data)
        if key!="rom":
            assert report["sha256" if key=="static" else "wlcp_sha256"]==h
        reports[key]=report
        files[f"evidence/{key}.json"]=data
    assert reports["mmu"]["aliases"]==reports["rom"]["aliases"]=={
        "0x34000000":"0xcea14426","0xcea00000":"0xcea14422"}
    assert reports["oom"]["cell"]==10 and reports["mmu"]["log"]=="S=01"
    assert reports["replay"]["verified_bytes"]==542720
    boots=reports["qemu"]["boots"]
    assert [b["status"] for b in boots]==[1,1,3]
    for b in boots+[reports["mmu"],reports["oom"]]:
        assert b["unmodeled"]==b["copy_reject"]==0
    for b,rows,mask in zip(boots,(424,424,40),(15,3,15),strict=True):
        r,w=read_records(bytes.fromhex(b["record"]),b["log"].encode())
        assert not w and r["rows"]==rows and r["completed"]==mask and r["status"]==b["status"]
        assert b["original_unchanged"] and b["retained"]
        assert bool(diagnose(r)["projected_L_total_seconds"])==(rows==424)
    files["SHA256SUMS"]="".join(f"{digest(files[k])}  {k}\n" for k in sorted(files)).encode()
    path=OUT/"DMA640-v3-review.zip"
    with ZipFile(path,"w") as z:
        for name in sorted(files):
            z.writestr(ZipInfo(name,(2026,12,12,0,0,0)),files[name],compress_type=ZIP_DEFLATED)
    with ZipFile(path) as z:
        assert not z.testzip() and all(z.read(k)==v for k,v in files.items())
        assert [n for n in z.namelist() if n.lower().endswith((".pat",".wlcp",".bin",".bi"))]==[TARGET.name]
    for item in (TARGET,path):
        line=f"{digest(item.read_bytes())}  {item.name}\n"
        item.with_suffix(item.suffix+".sha256").write_text(line)
        print(line.strip())


if __name__=="__main__":
    package()
