"""Read-only offline replay of real sparse M8 pairs using the built M9 candidate.

Even image rows supply a synthetic survey, odd rows are held out for hit rate.
Counts are instructions, not cycles. A frame projection cannot measure DRAM,
task preemption, the full JPEG path or the actual scene distribution.
"""
from collections import Counter
from hashlib import sha256
import json
import struct
from unicorn import UC_HOOK_BLOCK

from bench_nv65_window import CAPTURES, OUT
from read_m8 import table_bytes
from zfc_prism.assembly import assemble, constant, disassemble, invoke
from zfc_prism.verify.unicorn_emu import UnicornHarness
from zfc_prism.wlcp import unpack_wlcp

BUILD = OUT / "m9-adaptive"
W, H, S = 4176, 2784, 4224
N = W*H//2
SURVEY = range(48, H, 96)
UV, SRC, DST, CALL = 0x50000000, 0x60000000, 0x61000000, 0x62000000
BASE = 0x20000000


def count_setup(em, fn, args):
    # Basic block sizes include both 16- and 32-bit Thumb instructions.
    blocks = Counter()
    def tick(cpu, addr, size, user):
        blocks[(addr, size)] += 1
    em._uc.ctl_flush_tb()
    hook = em._uc.hook_add(UC_HOOK_BLOCK, tick)
    try:
        used = em.call_thumb(fn, args, max_insns=0).r0
    finally:
        em._uc.hook_del(hook)
        em._uc.ctl_flush_tb()
    total = sum(n*len(disassemble(em.read(a, size), a)) for (a, size), n in blocks.items()
                if BASE <= a < BASE+0x200000)
    assert total > 0 and 0 < used <= 704
    return used, total


def run_pairs(em, entry, lut, raw, trace=False):
    length = len(raw)//2
    em.write(SRC, raw)
    em.map_region(DST, len(raw))
    # Never reuse translated blocks after changing code or trace hooks.
    em._uc.ctl_flush_tb()
    wrapper = CALL
    em.write(wrapper, assemble(f"""
        push {{r4,lr}}; sub sp,#8;
        {constant('r4', DST+length)} str r4,[sp];
        {constant('r4', length//2)} str r4,[sp,#4];
        {invoke(entry)}
        add sp,#8; pop {{r4,pc}};
    """, wrapper))
    regs = (lut, SRC, SRC+length, DST)
    if trace:
        return count_loop(em, wrapper, regs)
    em.call_thumb(wrapper, regs, max_insns=0)
    return em.read(DST, len(raw))


def count_loop(em, wrapper, args):
    from unicorn import UC_HOOK_CODE
    ticks = []
    def count(cpu, pc, sz, user):
        if BASE <= pc < BASE+0x200000:
            ticks.append(pc)
    hook = em._uc.hook_add(UC_HOOK_CODE, count)
    try:
        em.call_thumb(wrapper, args, max_insns=0)
    finally:
        em._uc.hook_del(hook)
        em._uc.ctl_flush_tb()
    return len(ticks)


def main():
    if not __debug__:
        raise RuntimeError("Use Python without -O")
    info = json.loads((BUILD/"static.json").read_text())
    blob = (BUILD/"M9.wlcp").read_bytes()
    assert sha256(blob).hexdigest() == info["sha256"]
    patch = unpack_wlcp(blob)
    m = {k: BASE+v for k, v in info["emulation_offsets"].items()}
    em = UnicornHarness()
    em.write(BASE, patch.tail)
    table = table_bytes(OUT/"m8-v2/M8-v2.wlcp")
    lut = m["lut"]
    em.write(lut, table)
    em.map_region(UV, S*H)
    stats = {}
    for name, digest in CAPTURES.items():
        raw = (OUT/"camera-baseline"/name/"M8.BIN").read_bytes()
        assert sha256(raw).hexdigest() == digest
        pairs = list(struct.iter_unpack("<HHHH", raw[2048:91136]))
        train = [u for i, (_, u, _, _) in enumerate(pairs) if i//4 % 2 == 0]
        test = [u for i, (_, u, _, _) in enumerate(pairs) if i//4 % 2 == 1]
        for j, y in enumerate(SURVEY):
            # Repeated samples keep the survey's true 29 x 2088 cost, not
            # the spatial structure of the unavailable original full planes.
            em.write(UV+y*S, struct.pack("<2088H", *(train[(j*2088+i)%len(train)] for i in range(2088))))
        used, cost = count_setup(em, m["m9_prepare_rows"], (m["arena"], UV, lut))
        index = struct.unpack("<65536H", em.read(lut+0x110000, 131072))
        assert sorted(x for x in index if x) == list(range(1216,1216+used))
        def buf(a, b):
            return b"".join(struct.pack("<H", row[col]) for col in [a,b] for row in pairs)
        source, expected = buf(0, 1), buf(2, 3)
        for key in ["nv65_pairs", "nv65_cached_pairs"]:
            assert run_pairs(em, m[key], lut, source) == expected
        def per_pair(fn, uv):
            def count(n):
                sample = b"\x55\xaa"*n + struct.pack("<H", uv)*n
                return run_pairs(em, m[fn], lut, sample, True)
            return count(2)-count(1)
        regular = per_pair("nv65_pairs", 0)
        hit = per_pair("nv65_cached_pairs", index.index(1216))
        miss = per_pair("nv65_cached_pairs", index.index(0))
        assert 0 < hit < regular < miss
        hits = sum(index[u]!=0 for u in test)
        proj = cost + N*(miss+(hit-miss)*hits/len(test))
        stats[name] = dict(rows=used, tested_pairs=len(pairs), errors=0, held_out=len(test),
                           hits=hits, hit_pct=round(100*hits/len(test), 2), setup_instructions=cost,
                           per_pair=[regular,hit,miss], projected_kernel_delta_pct=round(
                               100*(proj/(N*regular)-1), 2))
    print(json.dumps(dict(sha256=info["sha256"], results=stats), indent=2))


if __name__ == "__main__":
    main()
