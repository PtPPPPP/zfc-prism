"""Count executed Thumb instruction hooks on repeated JP5 samples, not CPU cycles."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
from unicorn import UC_HOOK_CODE

from verify_photo_stage_qemu import sample, known_lut
from zfc_prism.loader.photo_lut import install_photo_worker, READY
from zfc_prism.plan import Plan
from zfc_prism.verify.unicorn_emu import UnicornHarness
from zfc_prism.wlcp import LINK_BASE, relocate, unpack_wlcp
from photo_kernel import build_kernel, ROOT

LOAD = 0xc2ba0000
JOB, PARAMS, SRC, DST = 0x33000000, 0x33001000, 0x33010000, 0x33020000


def measure(plan, grade, repeat):
    emu = UnicornHarness()
    emu.write(LOAD, bytes(plan.tail))
    fields = plan.features["photo_table"]
    emu.write(fields["status"], struct.pack("<I", READY))
    emu.write(fields["table"], known_lut(grade))
    source = sample()
    n = 192 * repeat
    emu.write(SRC, source[:192]*repeat + source[192:]*repeat)
    emu.write(DST, bytes(n*2))
    emu.write(JOB, struct.pack("<6I", PARAMS, DST, n*2, n, n, 0))
    emu.write(PARAMS, bytes(184))
    emu.write(PARAMS+0x18, struct.pack("<BxHH", 1, 24*repeat, 8))
    emu.write(PARAMS+0x70, struct.pack("<4I", SRC, SRC+n, 24*repeat, 24*repeat))
    count = 0

    def hook(*args):
        nonlocal count
        count += 1

    emu._uc.hook_add(UC_HOOK_CODE, hook, begin=LOAD, end=LOAD+len(plan.tail)-1)
    assert emu.call_thumb(plan.features["photo_worker"]["entry"], (JOB,), max_insns=3_000_000).r0 == 1
    assert emu.read(PARAMS+0x70, 8) == struct.pack("<2I", DST, DST+n)
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module", type=Path)
    args = parser.parse_args()
    blob = args.module.read_bytes()
    patch = unpack_wlcp(blob)
    assert not patch.edits
    work = ROOT/"outputs/phase3/photo-stage"
    work.mkdir(exist_ok=True, parents=True)
    stock = (ROOT/"../zfc-qemu/.local/firmware/eg1985_018100.bi").read_bytes()
    plan = Plan(stock, tail_base=LOAD, card=True)
    install_photo_worker(plan, *build_kernel(work, stage=True))
    assert bytes(plan.tail) == relocate(patch.tail, patch.relocs, LOAD-LINK_BASE)
    result = dict(scope="Unicorn instruction hooks on repeated chart pairs. No cycle or time model.",
                  sha256=hashlib.sha256(blob).hexdigest(), cases={})
    for grade in ("identity","nonlinear"):
        counts = [measure(plan, grade, n) for n in (1,2,4)]
        per_pixel = (counts[2]-counts[1])/384
        result["cases"][grade] = dict(counts_192_384_768=counts, per_pixel=per_pixel,
            extrapolation={f"{w}x{h}": round(w*h*per_pixel)
                           for w,h in [(5568,3712),(4176,2784),(640,424),(160,120)]})
    text = json.dumps(result,indent=2)
    (work/"profile.json").write_text(text+"\n")
    print(text)


if __name__ == "__main__":
    main()
