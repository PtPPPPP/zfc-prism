"""Reproducible review archive. Never open a physical SD or package stock data."""
from hashlib import sha256
from pathlib import Path
import json
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
from read_probe_ml import parse, decide

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"outputs/phase4/probe-ml"
ZIP=OUT/"PROBE-ML-review.zip"


def digest(b):
    return sha256(b).hexdigest()


def main():
    blob=(OUT/"PROBE-ML.wlcp").read_bytes()
    h=digest(blob)
    assert (OUT/"suite/zfc-prism-main/outputs/phase4/probe-ml/PROBE-ML.wlcp").read_bytes()==blob
    evidence={k:json.loads((OUT/f"{k}.json").read_text()) for k in ("qemu","mmu","oom","static")}
    for k in ("qemu","mmu","oom"):
        assert evidence[k]["wlcp_sha256"]==h
    assert evidence["static"]["sha256"]==h and evidence["static"]["bytes"]==len(blob)
    assert evidence["mmu"]["log"]=="S=01\r\n" and evidence["oom"]["log"]=="S=0A\r\n"
    boots=evidence["qemu"]["boots"]
    assert len(boots)==3 and len(set(b["menu_sha256"] for b in boots))==3
    for b,n,drop in zip(boots,[8,16,8],[0,2,0],strict=True):
        assert not b["copy_reject"] and not b["unmodeled"]
        d=parse(bytes.fromhex(b["record"]),b["log"].encode())
        assert (d["count"],d["dropped"])==(n,drop)
        assert ("暂不选池" in decide(d)["recommendation"])==(b!=boots[0])
    assert (OUT/"suite.status").read_text().strip()=="0"
    tree=ElementTree.parse(OUT/"suite.xml")
    cases=tree.findall(".//testcase")
    assert len(cases)==496 and not any(tree.findall(".//"+k) for k in ("failure","error","skipped"))
    focused=sum(c.get("classname","").endswith("test_probe_ml") for c in cases)
    assert focused==21
    checks={}
    for kind,num in (("old",11),("base",4)):
        items=dict(line.split() for line in (OUT/f"{kind}.status").read_text().splitlines())
        assert len(items)==num and set(items.values())=={"0"}
        checks.update(items)
    result=dict(wlcp_sha256=h,pytest_passed=len(cases),focused=focused,skipped=0,
                junit_sha256=digest((OUT/"suite.xml").read_bytes()),legacy_qemu_exit=checks)
    payload={"PROBE-ML.wlcp":blob,"evidence/tests.json":(json.dumps(result,indent=2)+"\n").encode()}
    for key in evidence:
        payload[f"evidence/{key}.json"]=(OUT/f"{key}.json").read_bytes()
    for name in ["docs/PHASE4-ML-PROBE-PLAN.md","docs/PROBE-ML-CHECKLIST.md",
                 "src/media/probe_ml.c","src/zfc_prism/loader/probe_ml.py","tests/test_probe_ml.py",
                 "tools/build_probe_ml.py","tools/read_probe_ml.py","tools/verify_probe_ml_qemu.py",
                 "tools/verify_probe_ml_mmu.py","tools/verify_probe_ml_nomem.py","tools/package_probe_ml.py"]:
        payload[name]=(ROOT/name).read_bytes()
    assert h.encode() in payload["docs/PHASE4-ML-PROBE-PLAN.md"]
    payload["SHA256SUMS"]="".join(f"{digest(data)}  {name}\n" for name,data in sorted(payload.items())).encode()
    with ZipFile(ZIP,"w") as f:
        for name,data in sorted(payload.items()):
            item=ZipInfo(name,(2026,12,12,0,0,0))
            item.external_attr=0o100644<<16
            f.writestr(item,data,compress_type=ZIP_DEFLATED)
    with ZipFile(ZIP) as f:
        assert f.testzip() is None and set(f.namelist())==set(payload)
        assert all(f.read(n)==v for n,v in payload.items())
    checksum=f"{digest(ZIP.read_bytes())}  {ZIP.name}\n"
    ZIP.with_suffix(".zip.sha256").write_text(checksum)
    print(checksum,end="")


if __name__=="__main__":
    main()
