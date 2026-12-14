"""Build the independent CPU review artifact and verify it only on virtual cards."""
import json
import tempfile
from pathlib import Path
from nv65_verify import build_fast, OUT, SHA, ROOT
from verify_photo_table_qemu import (RESIDENT,RESIDENT_SHA,QEMU,INIT_SLEEP_PC,Fat32Disk,
                                    _create_mbr_fat32_image,display_session,wait_for_autonomous_load)
from verify_photo_worker_qemu import verify_menus
from zfc_prism.loader.card_loader import ZfcLoaderConfig,build_card_patch,DEFAULT_RESIDENT_ID
from zfc_prism.loader.lut_benchmark import install_benchmark,decode,PAGE
from zfc_prism.assembly import disassemble
from zfc_prism.plan import Plan
from zfc_prism.wlcp import CHECK_BASES,LINK_BASE,relocate,unpack_wlcp
from zfc_prism.verify.static_gate import verify_build

REVIEW=OUT/"review-only"


def build():
    kernel,offset=build_fast(bench=True)
    assert kernel[:offset]==build_fast()[0]
    stock=(QEMU/".local/firmware/eg1985_018100.bi").read_bytes()
    table=(OUT/"nonlinear.nv65").read_bytes()
    def feature(plan):
        install_benchmark(plan,kernel,offset,table)
    blob,_=build_card_patch(stock,features=[feature])
    assert verify_build(RESIDENT.read_bytes(),dict(size=len(stock),sha256=RESIDENT_SHA)).passed
    patch=unpack_wlcp(blob,expected_resident_id=DEFAULT_RESIDENT_ID)
    assert not patch.init and [e.address for e in patch.edits]==[PAGE]
    for base in (*CHECK_BASES,LINK_BASE):
        plan=Plan(stock,tail_base=base,card=True)
        feature(plan)
        assert relocate(patch.tail,patch.relocs,base-LINK_BASE)==bytes(plan.tail)
        assert relocate(patch.edits[0].replacement,patch.edits[0].relocs,base-LINK_BASE)==plan.edits[0].replacement
        for addr,n,t,name in plan.code_spans:
            disassemble(bytes(plan.tail[addr-base:addr-base+n]),addr,thumb=t)
    return blob,plan


def main():
    blob,plan=build()
    REVIEW.mkdir(parents=True,exist_ok=True)
    (REVIEW/"CPU640.wlcp").write_bytes(blob)
    out=Path(tempfile.mkdtemp(prefix="lb640-",dir=QEMU/".local"))
    print(out,len(blob),SHA(blob),flush=True)
    path=verify_menus(out,blob)
    results=json.loads(path.read_text())
    for case in results["menus"]:
        lang=case["language"]
        fs=Fat32Disk(out/f"sdcard-{lang}.img")
        log=(out/lang/"devices.log").read_text(errors="replace")
        assert all(x not in log for x in ("Z30_LAB_UNMODELED","Z30_COPY_REJECT"))
        assert fs.read_file("ZFC","WL.LOG")==b"S=01\r\n"
        data=fs.read_file("ZFC","LBCPU.BIN")
        # The display fixture uses 64 ns/instruction. This is the deadline
        # control. The faster icount profile separately requires a full record.
        assert data is None
        case["record_present"]=False
        print(lang, "deadline control, no published record", flush=True)
    (out/"summary.json").write_text(json.dumps(results,indent=2)+"\n")


if __name__=="__main__":
    main()
