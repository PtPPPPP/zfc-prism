"""Verify offline evidence, create a deterministic v3 review ZIP, test the extracted CLI."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from read_lut_v3 import parse,log_line

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"outputs/phase3/lut-bench-v3"
HASH="800f14173ecd4fead682fce6c9d9e522338f4a0973a7af408d4575956ddd043a"
V2="ffe2584d599435be68b63b4cf6b8a48056c7e5da2067b591b5335308c2fcaadb"


def digest(b):
    return sha256(b).hexdigest()


def dump(obj):
    return (json.dumps(obj,ensure_ascii=False,indent=2)+"\n").encode()


def collect():
    files={}
    doc="docs/PHASE3-LUT33-BENCHMARK.md"
    files[doc]=(ROOT/doc).read_bytes()
    files["README.md"]=("""# CPU640 v3 · 审核包

仅供审核。没有自动装卡脚本。唯一模块保留 .wlcp 后缀。
详见 [33³ / 65³ 报告](docs/PHASE3-LUT33-BENCHMARK.md)。
运行 `sha256sum -c SHA256SUMS` 可核对全部内容。
tools/read_lut_v3.py 只需 Python 3 标准库。其余源码用于在原项目内复核。
evidence 下的十六进制记录来自虚拟卡，不能用于实机规格决策。

内嵌切片及对照图源自 danielbuechele 的 [照片](https://www.flickr.com/photos/danielbuechele/6061409035/)。
[CC BY 2.0](https://creativecommons.org/licenses/by/2.0/)，经裁剪、NV16 转换和查表处理。
""").encode()
    for name in ("nv33.S","nv33.c","nv33_bench.c","nv33_copy.S","nv65.c","nv65.S","nv65.h","nv65_v2.S"):
        p="src/media/"+name
        files[p]=(ROOT/p).read_bytes()
    for name in ("nv33_table","nv33_verify","nv33_crosscheck","lut_v3_expected","build_lut_v3",
                 "verify_lut_v3_qemu","read_lut_v3","package_lut_v3"):
        p="tools/"+name+".py"
        files[p]=(ROOT/p).read_bytes()
    for p in ("src/zfc_prism/loader/lut_benchmark_v3.py","tests/test_nv33.py"):
        files[p]=(ROOT/p).read_bytes()
    for name in ("photo.png","ramps.png","accuracy.json","crosscheck.json","static.json","qemu.json"):
        files["outputs/phase3/lut-bench-v3/"+name]=(OUT/name).read_bytes()
    blob=(OUT/"CPU640-v3.wlcp").read_bytes()
    files["CPU640-v3.wlcp"]=blob
    assert digest(blob)==HASH==json.loads((OUT/"static.json").read_text())["sha256"]
    assert HASH.encode() in files[doc]
    assert digest((OUT.parent/"lut-bench-v2/CPU640-v2-review.zip").read_bytes())==V2
    full=ET.parse(OUT/"full.xml")
    cases=full.findall(".//testcase")
    assert len(cases)==309 and all(full.find(".//"+k) is None for k in ("skipped","failure","error"))
    files["evidence/passed.json"]=dump([c.attrib["classname"]+"."+c.attrib["name"] for c in cases])
    reg=OUT/"regression/zfc-prism-main"
    assert (reg/"outputs/phase3/lut-bench-v3/CPU640-v3.wlcp").read_bytes()==blob
    assert (reg/"outputs/phase3/lut-bench-v2/CPU640-v2.wlcp").read_bytes()==(OUT.parent/"lut-bench-v2/CPU640-v2.wlcp").read_bytes()
    baseline=Path((OUT/"base-qemu.log").read_text().splitlines()[0])
    base=json.loads((baseline/"summary.json").read_text())
    menus=json.loads((baseline/"menus.json").read_text())
    assert base["sha256"]==menus["wlcp_sha256"] and len(menus["menus"])==3
    for key,changed in (("identity",0),("nonlinear",347),("missing",0)):
        c=base["cases"][key]
        assert c["changed"]==changed and c["unchanged_source"] and c["wl_log"]=="S=01"
        assert not any(c["alerts"].values())
    for m in menus["menus"]:
        assert m["wl_log"]=="S=01\r\n" and m["unmodeled"]==m["copy_reject"]==0
        m.pop("png")
    files["evidence/previous-stage.json"]=dump(dict(base=base,menus=menus))
    for version,folder,draw in ((2,reg/"outputs/phase3/lut-bench-v2",False),(3,OUT,True)):
        evidence=json.loads((folder/"qemu.json").read_text())
        assert evidence["wlcp_sha256"]==digest((folder/f"CPU640-v{version}.wlcp").read_bytes())
        assert len(evidence["boots"])==5
        if not draw:
            files["evidence/v2-compat.json"]=dump(evidence)
        for b in evidence["boots"]:
            assert b["cell"]==1 and b["unmodeled"]==b["copy_reject"]==0
            assert b["exit_sha256"]!=b["menu_sha256"] and b["log"].startswith("S=01\r\n")
            if not draw:
                continue
            d=Path((folder/"qemu-path.txt").read_text().strip())/b["label"]
            assert digest((d/"v3.png").read_bytes())==b["menu_sha256"]
            assert digest((d/"leave.png").read_bytes())==b["exit_sha256"]
            data=(d/"LBCPU.BIN").read_bytes()
            assert parse(data)==b["result"] and digest(data)==b["data_sha256"]
            assert b["log"].encode()==(d/"WL.LOG").read_bytes()==b"S=01\r\n"+log_line(b["result"])
            files["evidence/"+b["label"]+".hex"]=(data.hex()+"\n").encode()
    files["SHA256SUMS"]="".join(f"{digest(v)}  {k}\n" for k,v in sorted(files.items())).encode()
    return files


def main():
    files=collect()
    path=OUT/"CPU640-v3-review.zip"
    with ZipFile(path,"w") as z:
        for k,v in sorted(files.items()):
            z.writestr(ZipInfo(k),v,compress_type=ZIP_DEFLATED)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp, ZipFile(path) as z:
        assert z.testzip() is None and all(z.read(k)==v for k,v in files.items())
        assert not any(k.lower().endswith((".bin",".pat",".bi")) for k in z.namelist())
        z.extractall(tmp)
        root=Path(tmp)
        subprocess.run(["sha256sum","--quiet","-c","SHA256SUMS"],cwd=root,check=True)
        for case in json.loads((OUT/"qemu.json").read_text())["boots"]:
            (root/"record").write_bytes(bytes.fromhex(files["evidence/"+case["label"]+".hex"].decode()))
            (root/"summary").write_bytes(case["log"].encode())
            for args in (["summary"],["record","--log","summary"]):
                result=json.loads(subprocess.check_output([sys.executable,"-I","tools/read_lut_v3.py",*args],cwd=root))
                assert result["er"]==case["result"]["er"] and "不锁定" in result["decision"]
    line=f"{digest(path.read_bytes())}  {path.name}\n"
    path.with_suffix(".zip.sha256").write_text(line)
    print(line,len(files),path.stat().st_size)


if __name__=="__main__":
    main()
