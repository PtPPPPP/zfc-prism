"""Break down the frozen baseline by Thumb PC ranges, using the JP5 chart pairs."""
from collections import Counter
import hashlib
import json
import struct
from unicorn import UC_HOOK_CODE
from zfc_prism.verify.unicorn_emu import UnicornHarness
from zfc_prism.assembly import disassemble
from photo_kernel import ROOT, build_kernel
from verify_photo_stage_qemu import sample, known_lut

OUT = ROOT / "outputs/phase3/lut-bench"
CODE, TABLE, JOB, PARAMS, SRC, DST = 0x10000,0x20000,0x30000,0x31000,0x40000,0x50000


def category(pc):
    if pc < 0x10030 or 0x1015e <= pc < 0x10170:
        return 'lut_checks_and_abi'
    if pc < 0x10084:
        return 'axes'
    if pc < 0x100d8:
        return 'sort'
    if pc < 0x1012a:
        return 'vertices'
    if pc < 0x1015e:
        return 'weighted_rgb'
    if pc < 0x101ea or 0x1027a <= pc < 0x102d8:
        return 'to_rgb_and_call'
    if pc < 0x10202 or 0x10308 <= pc < 0x10330:
        return 'identity_check'
    if pc < 0x10330:
        return 'to_yuv_store'
    return 'pairs' if pc < 0x104ac else 'stage_copy'


def trace(raw, entry, times):
    emu = UnicornHarness()
    emu.write(CODE,raw)
    emu.write(TABLE,known_lut("nonlinear"))
    src = sample()
    n = 192*times
    emu.write(SRC,src[:192]*times+src[192:]*times)
    emu.write(DST,bytes(n*2))
    emu.write(JOB,struct.pack("<6I",PARAMS,DST,n*2,n,n,0))
    emu.write(PARAMS,bytes(184))
    emu.write(PARAMS+24,struct.pack("<BxHH",1,24*times,8))
    emu.write(PARAMS+112,struct.pack("<4I",SRC,SRC+n,24*times,24*times))
    counts=Counter()
    def hook(cpu, pc, size, data):
        counts[pc]+=1
    emu._uc.hook_add(UC_HOOK_CODE, hook, begin=CODE,end=CODE+len(raw)-1)
    assert emu.call_thumb(CODE+entry,(TABLE,14739,JOB),max_insns=500000).r0==1
    return counts


def main():
    OUT.mkdir(exist_ok=True,parents=True)
    raw,entry=build_kernel(OUT,stage=True)
    sha=hashlib.sha256(raw).hexdigest()
    assert sha=="e707f92ebd95f3616871ed4f2e10a944d73de84647c9cd36aa778b373fdc180d"
    delta=trace(raw,entry,4)-trace(raw,entry,2)
    groups, opcodes=Counter(),Counter()
    for ins in disassemble(raw,CODE):
        groups[category(ins.address)]+=delta[ins.address]
        opcodes[ins.mnemonic]+=delta[ins.address]
        assert not ins.mnemonic.startswith(("v","udiv","sdiv"))
    assert sum(groups.values())==sum(delta.values())==113822
    result=dict(sha256=sha,bytes=len(raw),pixels=384,counts=groups,opcodes=opcodes,
                per_pixel={k:v/384 for k,v in groups.items()})
    (OUT/"baseline.json").write_text(json.dumps(result,indent=2)+"\n")
    print(result['per_pixel'],opcodes['umull']/384)


if __name__ == "__main__":
    main()
