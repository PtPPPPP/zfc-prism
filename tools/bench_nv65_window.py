"""Offline NV65 fast-path study. No firmware execution, card builder or deployment.

Uses a private Unicorn address space. Only the Thumb loop operates on image data.
The 2 MiB offset between tables is an emulator fixture, not a camera allocation.
Requires arm-none-eabi-as/objcopy, numpy, unicorn and local M8 captures.
"""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile

import numpy as np
import unicorn as uc
from unicorn import arm_const as arm

from lut_v3_expected import convert
from read_m8 import table_bytes

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/phase4"
CAPTURES = {
    "m8-v1-r1-20261212-214156-dCpIbLwo": "f556f8009551937973a74fd031105bd6a71652a85cc4a4bac48061ec8585becd",
    "m8-v1-r2-20261212-215527-qJRYCCfd": "3681b125aeaca0d962e9852e438ba29b837f3566ab0f20cd25f15f58f3484d13",
    "m8-v2-r1-20261214": "7012bbf4dbf9ec086c01145f9536028f6fa3a54ccacd31cd0aede48a06800d8b",
}
# Both chroma bytes are in [96,159] iff (uv - 0x6060) has neither
# byte's top two bits set. Underflow in low byte always rejects.
FAST = """
    ldrh r7,[r2]
    movw r8,#0x6060
    sub r7,r7,r8
    tst.w r7,#0xc0c0c0c0
    bne .Lnormal
    add r2,#2
    uxtb r9,r7
    lsr r7,r7,#8
    add r7,r9,r7,lsl #6
    add.w r8,r0,#0x200000
    add r8,r8,r7,lsl #10
    ldrb r7,[r1],#1
    ldrb r9,[r1],#1
    ldr r6,[r8,r7,lsl #2]
    ldr r10,[r8,r9,lsl #2]
    b .Lmix
.Lnormal:
"""


def sha(data):
    return hashlib.sha256(data).hexdigest()


def expand(table):
    """Cache sums, not rounded pixels. Preserve the shared 4:2:2 chroma rounding."""
    nodes = np.frombuffer(table, dtype="<u4", offset=512)
    delta = np.frombuffer(table, dtype="<u2", count=256).reshape(64, 4)
    y = np.arange(256, dtype=np.int32)
    u = np.arange(96, 160, dtype=np.int32)[:, None]
    out = np.empty((64, 64, 256), dtype="<u4")
    for i, v in enumerate(range(96, 160)):
        base = y // 4 + 65 * (u // 4 + 65 * (v // 4))
        frac = y % 4 + 4 * (u % 4 + 4 * (v % 4))
        out[i] = nodes[base[..., None] + delta[frac]].sum(axis=2, dtype=np.uint32)
    return out.tobytes()


def assemble(source, scratch):
    obj, binary = scratch / "cpu.o", scratch / "loop.bin"
    subprocess.run(["arm-none-eabi-as", "-march=armv7-a", "-o", obj, "-"],
                   input=source.encode(), check=True)
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", "-j", ".text", obj, binary],
                   check=True)
    return binary.read_bytes()


class Loop:
    def __init__(self, code, table, cache):
        self.cpu = em = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB)
        em.mem_map(0x10000, 0x20000)
        em.mem_write(0x10000, code)
        em.mem_map(0x100000, 0x600000)
        em.mem_write(0x100000, table)
        em.mem_write(0x300000, cache)
        em.mem_protect(0x100000, 0x600000, uc.UC_PROT_READ)
        for i in range(4):
            em.mem_map(0x800000 + i * 0x40000, 0x21000)

    def run(self, data, trace=False):
        em = self.cpu
        n = len(data) // 2
        assert 0 < n <= 131072 and len(data) % 4 == 0
        p = [0x800000 + i * 0x40000 for i in range(4)]
        saved = [getattr(arm, 'UC_ARM_REG_R%d' % k) for k in range(4, 12)]
        seed = [0x13570000 + k for k in range(8)]
        for reg, val in zip(saved, seed):
            em.reg_write(reg, val)
        for reg, val in zip([arm.UC_ARM_REG_R0, arm.UC_ARM_REG_R1,
                             arm.UC_ARM_REG_R2, arm.UC_ARM_REG_R3], [0x100000, *p[:3]]):
            em.reg_write(reg, val)
        em.reg_write(arm.UC_ARM_REG_SP, 0x28000)
        em.reg_write(arm.UC_ARM_REG_LR, 0x20001)
        em.mem_write(0x28000, struct.pack("<II", p[3], n // 2))
        em.mem_write(p[0], data[:n])
        em.mem_write(p[1], data[n:])
        for addr in p[2:]:
            em.mem_write(addr, bytes([0xA5]) * (n + 16))
        counts = []
        if trace:
            hook = em.hook_add(uc.UC_HOOK_CODE, lambda *args: counts.append(1))
        em.emu_start(0x10001, 0x20000, count=100 * (n // 2) + 32)
        if trace:
            em.hook_del(hook)
        assert em.reg_read(arm.UC_ARM_REG_PC) == 0x20000
        assert em.reg_read(arm.UC_ARM_REG_SP) == 0x28000
        assert [em.reg_read(k) for k in saved] == seed
        assert all(em.mem_read(a + n, 16) == bytes([0xA5]) * 16 for a in p[2:])
        return bytes(em.mem_read(p[2], n) + em.mem_read(p[3], n)), len(counts)

    def cost(self, uv):
        def counted(n):
            return self.run(b'\x01\xfa' * n + uv * n, trace=True)[1]
        return counted(2) - counted(1)


def main():
    if not __debug__:
        raise RuntimeError("Run without -O to keep verification enabled")
    src = (ROOT / "src/media/nv65.S").read_text()
    for marker in [".Lpair:", "    add r7,r6,r10"]:
        assert src.count(marker) == 1
    alt = src.replace(".Lpair:", ".Lpair:" + FAST).replace(
        "    add r7,r6,r10", ".Lmix:\n    add r7,r6,r10")
    table = table_bytes(OUT / "m8-v2/M8-v2.wlcp")
    cache = expand(table)
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        a, b = (assemble(s, Path(tmp)) for s in (src, alt))
    base, fast = Loop(a, table, b""), Loop(b, table, cache)
    regular, hit, miss = base.cost(b'\x80\x80'), fast.cost(b'\x80\x80'), fast.cost(b'\x00\xff')
    assert regular == base.cost(b'\x00\xff') and hit < regular < miss
    results = {}
    def check(name, pairs, actual=None):
        data = pairs[:, :2].tobytes() + pairs[:, 2:].tobytes()
        ref = convert(data, table, 65)
        assert base.run(data)[0] == fast.run(data)[0] == ref
        if actual is not None:
            assert actual[:, :2].tobytes() + actual[:, 2:].tobytes() == ref
        count = len(pairs)
        hits = int(((pairs[:, 2:] >= 96) & (pairs[:, 2:] < 160)).all(axis=1).sum())
        results[name] = dict(pairs=count, hits=hits, hit_pct=round(hits * 100 / count, 3),
                             delta_instruction_pct=round(100 * ((hits * hit + (count-hits) * miss)
                                                                 / (regular * count) - 1), 3),
                             mismatches=0)
    for name, digest in CAPTURES.items():
        raw = (OUT / "camera-baseline" / name / "M8.BIN").read_bytes()
        assert sha(raw) == digest
        pairs = np.frombuffer(raw, dtype=np.uint8, offset=2048, count=2784*32).reshape(-1, 2, 4)
        check(name, pairs[:, 0], pairs[:, 1])
    all_uv = np.arange(65536, dtype=np.uint32)
    check("synthetic_all_uv", np.column_stack((all_uv*37, all_uv//257, all_uv, all_uv>>8)).astype("u1"))
    slow = np.zeros((256, 4), dtype="u1")
    slow[:, 0] = np.arange(256)
    slow[:, 1] = 255 - slow[:, 0]
    slow[:, 2:] = [160, 95]
    check("synthetic_no_hit", slow)
    print(json.dumps(dict(table_sha256=sha(table), cache_bytes=len(cache), cache_sha256=sha(cache),
                          code_bytes=[len(a), len(b)], instructions_per_pair=dict(
                              baseline=regular, hit=hit, miss=miss),
                          break_even_hit_pct=round(100*(miss-regular)/(miss-hit), 3),
                          results=results), indent=2))


if __name__ == "__main__":
    main()
