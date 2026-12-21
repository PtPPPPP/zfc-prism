"""Static + CLI + Unicorn verification for unified M9 + LV1 combo card module."""
import json
import os
from pathlib import Path
import random
import struct
import subprocess
import sys

import pytest
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
)

from test_photo_observer import BASE, CLOCK, DESC, LOAD, UnicornHarness, stock
from zfc_prism.assembly import assemble, constant, disassemble, invoke
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID, ZfcLoaderConfig
from zfc_prism.loader.lut_combo import SITES
from zfc_prism.loader.lv_lut import LVLUT_BYTES, LVREF_BYTES
from zfc_prism.loader.m9 import LUT65_BYTES, WIRE_SIZE
from zfc_prism.plan import Plan
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

ROOT = Path(__file__).resolve().parents[1]
A = 0xC1DA4960
MUTEX = 0xC1EB5600
META = 0xC2B6D470
SRC0, SRC1 = 0xF6BAE800, 0xF931A800
DST, DST1 = 0xEF56A800, 0xF1CD6800
GAP = 20668416
W, H, S = 4176, 2784, 4224
SPAN = GAP + S * H
OK = 0x04370080


def words(*v):
    return struct.pack(f"<{len(v)}I", *v)


def tight(plane):
    return b"".join(plane[i : i + W] for i in range(0, len(plane), S))


def make_warm_cube(path: Path) -> Path:
    n = 33
    lines = ['TITLE "Combo Warm 33"', f"LUT_3D_SIZE {n}", ""]
    for b in range(n):
        bf = b / (n - 1)
        for g in range(n):
            gf = g / (n - 1)
            for r in range(n):
                rf = r / (n - 1)
                ro = min(1.0, max(0.0, 0.90 * rf + 0.08 * gf + 0.06))
                go = min(1.0, max(0.0, 0.95 * gf + 0.03 * (1.0 - bf)))
                bo = min(1.0, max(0.0, 0.84 * bf + 0.06 * gf))
                lines.append(f"{ro:.6f} {go:.6f} {bo:.6f}")
    path.write_text("\n".join(lines) + "\n")
    return path


@pytest.fixture(scope="module")
def artifact(stock):
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(ROOT / "tools"))
        from build_lut_combo import build

    blob, plan, feature = build()
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    assert [e.address for e in patch.edits] == SITES
    assert len(patch.init) == 2
    assert len(blob) - 24 <= 0x200000
    for base in (LINK_BASE, *CHECK_BASES, LOAD):
        check_plan = Plan(stock, tail_base=base, card=True)
        feature(check_plan)
        tail = relocate(patch.tail, patch.relocs, base - LINK_BASE)
        assert bytes(check_plan.tail) == tail
        for addr, n, thumb, _ in check_plan.code_spans:
            disassemble(tail[addr - base : addr - base + n], addr, thumb=thumb)
        for edit, direct in zip(patch.edits, check_plan.edits, strict=True):
            assert relocate(edit.replacement, edit.relocs, base - LINK_BASE) == direct.replacement
    combo_m = plan.features["lut_combo"]
    reloc_m = {
        "m9": {k: v + LOAD - LINK_BASE for k, v in combo_m["m9"].items()},
        "lv_lut": {k: v + LOAD - LINK_BASE for k, v in combo_m["lv_lut"].items()},
        "page_entry": combo_m["page_entry"] + LOAD - LINK_BASE,
    }
    return patch, reloc_m, blob


def test_combo_static_and_cli(artifact, tmp_path):
    _, _, expected_blob = artifact
    cube = make_warm_cube(tmp_path / "warm33.cube")
    fw = ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi"
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{ROOT / 'src'}:{ROOT / 'tools'}:{ROOT / '.venv/lib/python3.12/site-packages'}"

    out_full = tmp_path / "card_full"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "zfc_prism",
            "build-lut-card",
            "--firmware",
            str(fw),
            "--mode",
            "combo",
            "--cube",
            str(cube),
            "--out-dir",
            str(out_full),
        ],
        check=True,
        env=env,
    )
    assert (out_full / "WL.PAT").read_bytes() == expected_blob
    assert (out_full / "LUT65.BIN").stat().st_size == LUT65_BYTES
    assert (out_full / "LVLUT.BIN").stat().st_size == LVLUT_BYTES
    manifest = json.loads((out_full / "manifest.json").read_text())
    assert manifest["mode"] == "combo" and manifest["init_count"] == 2 and manifest["edits_count"] == 6
    assert set(manifest["files"]) == {"WL.PAT", "LUT65.BIN", "LVLUT.BIN"}

    out_nolvlut = tmp_path / "card_no_lvlut"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "zfc_prism",
            "build-lut-card",
            "--firmware",
            str(fw),
            "--mode",
            "combo",
            "--cube",
            str(cube),
            "--no-lvlut",
            "--out-dir",
            str(out_nolvlut),
        ],
        check=True,
        env=env,
    )
    assert (out_nolvlut / "WL.PAT").read_bytes() == expected_blob
    assert (out_nolvlut / "LUT65.BIN").exists()
    assert not (out_nolvlut / "LVLUT.BIN").exists()


def install_fs_hooks(e: UnicornHarness, files: dict[str, bytes]):
    handles: dict[int, tuple[str, int, int]] = {}
    next_fd = 10

    def read_cstr(addr: int) -> str:
        raw = bytearray()
        while len(raw) < 128:
            b = e.read(addr + len(raw), 1)
            if b == b"\x00":
                break
            raw.extend(b)
        return raw.decode("ascii")

    def fs_hook(cpu, pc, size, unused):
        nonlocal next_fd
        a, b, c, d = [cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        ret = 0
        if pc in (0x1002C20C, 0x1002C1E4):
            pass
        elif pc == 0x1019890C:
            e.write(a, bytes(b))
        elif pc == 0x103370AE:
            e._fs_paths[a] = read_cstr(b)
        elif pc == 0x103370B2:
            path = e._fs_paths.get(a, "")
            if b == 0 and path not in files:
                ret = 0x80000001
            else:
                if b & 0x200:
                    files[path] = b""
                fd = next_fd
                next_fd += 1
                e.write(a + 8, words(fd))
                handles[fd] = (path, b, 0)
                e._fs_fd_map[a] = fd
                ret = OK
        elif pc == 0x10337224:
            fd = e._fs_fd_map.get(a, 0)
            if fd not in handles:
                ret = 0x80000002
            else:
                path, mode, pos = handles[fd]
                data = files.get(path, b"")
                cap = 65536 if path.endswith(("LVREF.BIN", "M9.BIN")) else 8192
                take = min(c, max(0, len(data) - pos), cap)
                if take:
                    e.write(b, data[pos : pos + take])
                e.write(d, words(take))
                handles[fd] = (path, mode, pos + take)
                ret = OK
        elif pc == 0x102C647A:
            path, mode, pos = handles[a]
            payload = e.read(b, c)
            cur = bytearray(files.get(path, b""))
            if pos > len(cur):
                cur.extend(bytes(pos - len(cur)))
            cur[pos : pos + c] = payload
            files[path] = bytes(cur)
            e.write(d, words(c))
            handles[a] = (path, mode, pos + c)
            ret = 0
        elif pc == 0x102C63FE:
            del handles[a]
            ret = 0
        cpu.reg_write(UC_ARM_REG_R0, ret)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    e._fs_paths = {}
    e._fs_fd_map = {}
    for pc in (0x1002C20C, 0x1002C1E4, 0x1019890C, 0x103370AE, 0x103370B2, 0x10337224, 0x102C647A, 0x102C63FE):
        e.map_region(pc, 4)
        e._uc.hook_add(UC_HOOK_CODE, fs_hook, begin=pc, end=pc)


def nv65_reference(e: UnicornHarness, m9_m: dict, raw: bytes) -> bytes:
    src, dst, wrapper = 0x40000000, 0x44000000, 0x38000000
    n = W * H
    e.write(src, raw)
    e.map_region(dst, 2 * n)
    e.write(
        wrapper,
        assemble(
            f"""
        push {{r4,lr}}; sub sp,#8;
        {constant('r4',dst+n)} str r4,[sp];
        {constant('r4',n//2)} str r4,[sp,#4];
        {invoke(m9_m['nv65_pairs'])}
        add sp,#8; pop {{r4,pc}};
    """,
            wrapper,
        ),
    )
    e.call_thumb(wrapper, (m9_m["lut"], src, src + n, dst), max_insns=0)
    return e.read(dst, 2 * n)


@pytest.mark.parametrize("include_lvlut", [False, True])
def test_combo_unicorn_end_to_end(stock, artifact, tmp_path, include_lvlut):
    sys.path.insert(0, str(ROOT / "tools"))
    import fit_liveview_lut as fl
    import nv65_table
    import read_m9

    patch, m, _ = artifact
    cube = make_warm_cube(tmp_path / "warm33.cube")
    lut65_bytes = nv65_table.pack_cube(cube)
    lvlut_bytes, _ = fl.fit_cube_to_lvlut(cube)

    files: dict[str, bytes] = {"A:\\ZFC\\LUT65.BIN": lut65_bytes, "A:\\ZFC\\WL.LOG": b"S=01\r\n"}
    if include_lvlut:
        files["A:\\ZFC\\LVLUT.BIN"] = lvlut_bytes

    e = UnicornHarness()
    e.write(BASE, stock)
    e.write(LOAD, relocate(patch.tail, patch.relocs, LOAD - LINK_BASE))
    for edit in patch.edits:
        e.write(edit.address, relocate(edit.replacement, edit.relocs, LOAD - LINK_BASE))
    install_fs_hooks(e, files)
    e.write(0xC180FFE4, b"\x04")
    e.map_region(ZfcLoaderConfig().page0_record, 0x100)

    e.call_thumb(m["m9"]["m9_boot"], (LOAD,), max_insns=0)
    e.call_thumb(m["lv_lut"]["lv_boot"], (LOAD,), max_insns=0)

    # 1) Liveview commit -> ISP MMIO (bank 0) with write-protected hl_params & lut_payload (separate from DESC=0x30000000)
    hl_params, lut_payload, aux_buf, mipu_ctx = 0x32000000, 0x32010000, 0x32020000, 0x32050000
    for addr, sz in ((hl_params, 0x1000), (lut_payload, 0x8000), (aux_buf, 0x4000), (mipu_ctx, 0x1000), (0xC236C298, 0x1000), (0xC1809098, 0x100)):
        e.map_region(addr, sz)
    mmio_base = 0x20380000
    e.map_region(mmio_base, 0x10000)

    stock_gamma = bytes((i * 19 + 5) & 0xFF for i in range(412))
    stock_tone = bytes((i * 41 + 17) & 0xFF for i in range(516))
    stock_hue = bytes((i * 73 + 29) & 0xFF for i in range(36))
    e.write(lut_payload + 0x0798, stock_gamma)
    e.write(lut_payload + 0x195C, stock_tone)
    e.write(lut_payload + 0x2F70, stock_hue)
    e.write(lut_payload + 0x39E9, b"\x01")
    e.write(lut_payload + 0x3A01, b"\x01")
    e.write(lut_payload + 0x39D9, b"\x01")
    e.write(hl_params + 0x360, struct.pack("<II", lut_payload, aux_buf))
    e.write(0xC236C298 + 4, words(1))
    e.write(0xC1809098 + 4, words(mipu_ctx))

    def no_mutate(*args):
        raise AssertionError("Stock hl_params/lut_payload mutated")

    e._uc.hook_add(UC_HOOK_MEM_WRITE, no_mutate, begin=hl_params, end=lut_payload + 0x7FFF)

    def stub_lv_sync(cpu, pc, size, unused):
        cpu.reg_write(UC_ARM_REG_R0, 0)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for pc in (0x1021A236, 0x1021A218, 0x1020449C):
        e._uc.hook_add(UC_HOOK_CODE, stub_lv_sync, begin=pc, end=pc)

    assert e.call_thumb(0x100AA6E8, (0, hl_params), max_insns=0).r0 == 1
    if include_lvlut:
        assert e.read(mmio_base + 0x3900, 412) == lvlut_bytes[64 : 64 + 412]
        assert e.read(mmio_base + 0x5134, 516) == lvlut_bytes[2536 : 2536 + 516]
        assert e.read(mmio_base + 0x1F90, 36) == lvlut_bytes[4600 : 4600 + 36]
    else:
        assert (
            e.read(mmio_base + 0x3900, 412),
            e.read(mmio_base + 0x5134, 516),
            e.read(mmio_base + 0x1F90, 36),
        ) == (stock_gamma, stock_tone, stock_hue)

    # 2) Two consecutive M still shots (event_bits=1 and event_bits=3)
    e.write(A, bytes(0x5EE0))
    e.write(0xC18102C8, words(0, 0))
    e.write(MUTEX, words(0x10000E4))
    e.write(0xC265D2E4, b"\x02")
    for i, base in enumerate((DST, SRC0)):
        p = A + i * 0x2F70
        e.write(p, words(base, 0x7644000, 0x276C000, 7, 104))
        e.write(p + 28, words(2))
        e.write(p + 44, words(3, META))
    for i in range(3):
        p = META + i * 28
        e.write(p, words(DST + i * 0x276C000, 0x276C000, META + 84 + 104 * i, 104, 0, 0, p))
    for root, indices in ((A + 20, [1, 0]), (A + 32, [2])):
        ring = [root] + [META + 28 * i + 16 for i in indices]
        for i, p in enumerate(ring):
            e.write(p, words(ring[(i + 1) % len(ring)], ring[i - 1]))
    ctx, table, quality, result = [0x31000000 + 4096 * i for i in range(4)]
    e.write(0xC1809064, words(0, ctx, table) + bytes(24))
    e.write(0xC1801CD4, bytes(4))
    e.write(ctx, words(0, result) + bytes(24))
    e.write(result, bytes(160))
    e.write(table, words(0, 0, quality | 1))
    e.write(quality, bytes(4))
    e.map_region(0x24072000, 4096)
    e.map_region(DST, SPAN)
    e.map_region(DST1, SPAN)
    e.map_region(SRC0, SPAN)
    e.map_region(SRC1, SPAN)

    rng = random.Random(777)
    y0, uv0 = rng.randbytes(S * H), rng.randbytes(S * H)
    y1, uv1 = rng.randbytes(S * H), rng.randbytes(S * H)
    e.write(SRC0, y0)
    e.write(SRC0 + GAP, uv0)
    e.write(SRC1, y1)
    e.write(SRC1 + GAP, uv1)
    expected0 = nv65_reference(e, m["m9"], tight(y0) + tight(uv0))
    expected1 = nv65_reference(e, m["m9"], tight(y1) + tight(uv1))

    t = 2**32 - 5000
    held = False
    frees = 0
    evt_bits = 1
    tasks = []

    def jpg_hook(cpu, pc, size, unused):
        nonlocal t, held, frees
        a, b, c, d = [cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        ret = 1
        if pc == CLOCK:
            tag = cpu.reg_read(4)
            t += {8: 100, 9: 500, 10: 3100, 11: 640, 12: 20}.get(tag, 4)
            e.write(a, struct.pack("<Q", t))
        elif pc == 0x101988FA and a == MUTEX:
            assert not held
            held = True
        elif pc == 0x101988DE and a == MUTEX:
            assert held
            held = False
            ret = 0
        elif pc in (0x101A2216, 0x101A2254):
            assert held and a == A
            if pc == 0x101A2254:
                frees += 1
            return
        elif pc == 0x1011AB22:
            cpu.reg_write(UC_ARM_REG_R0, b)
            cpu.reg_write(UC_ARM_REG_PC, 0x10216315)
            return
        elif pc == 0x1011AB98:
            if b == 5:
                e.write(c, words(evt_bits))
                e.write(result + 0x90, words(3_250_000))
                e.write(result + 0x98, words(0x60001))
                cpu.reg_write(UC_ARM_REG_R0, 0x41051401)
                cpu.reg_write(UC_ARM_REG_R1, result)
                cpu.reg_write(UC_ARM_REG_PC, 0x102161B3)
                return
        cpu.reg_write(UC_ARM_REG_R0, ret)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for pc in (
        CLOCK,
        0x101988FA,
        0x101988DE,
        0x101A2216,
        0x101A2254,
        0x1011AB22,
        quality,
        0x1011AB98,
        0x1011AB80,
        0x1011AB88,
        0x1019F13A,
        0x1019F238,
        0x1019F1AA,
    ):
        e._uc.hook_add(UC_HOOK_CODE, jpg_hook, begin=pc, end=pc)

    def mem_write(cpu, access, addr, size, val, user):
        if val & 1:
            tasks.append(struct.unpack("<II", e.read(0x24072430, 8)))

    e._uc.hook_add(UC_HOOK_MEM_WRITE, mem_write, begin=0x24072004, end=0x24072007)

    for src_y, dst_y, bits, exp in ((SRC0, DST, 1, expected0), (SRC1, DST1, 3, expected1)):
        evt_bits = bits
        e.write(DESC, struct.pack("<BxHH6x4I", 1, W, H, S, S, src_y, src_y + GAP) + bytes(196))
        e.call_thumb(0x10216430, (DESC, 0xFFFFFFFF), max_insns=0)
        assert tasks[-1] == (dst_y, dst_y + GAP)
        assert tight(e.read(dst_y, S * H)) + tight(e.read(dst_y + GAP, S * H)) == exp

    assert frees == 2 and e.read(A + 28, 4) == words(2)

    # 3) Shared Firmware Version page trampoline (0x104D030C -> combo_page -> 0x104D0316 exit)
    page_exit = 0x38001000
    e.write(page_exit, assemble("add sp, #0x54; pop.w {r4-r11, pc};", page_exit))

    def finish_page(cpu, pc, size, unused):
        cpu.reg_write(UC_ARM_REG_PC, page_exit | 1)

    e._uc.hook_add(UC_HOOK_CODE, finish_page, begin=0x104D0316, end=0x104D0316)
    e.call_thumb(0x104D030C, (), max_insns=0)
    er = int.from_bytes(e.read(ZfcLoaderConfig().page0_record + 32, 4), "little")
    assert er == (0x434C1102 if include_lvlut else 0x434C1202)

    parsed = read_m9.parse_bin(files["A:\\ZFC\\M9.BIN"], table=lut65_bytes)
    assert parsed["header"]["published_m"] == 2
    assert parsed["lut_check"]["sample_mismatches"] == 0
    read_m9.verify_log_line(files["A:\\ZFC\\WL.LOG"], parsed)
    ref_info = fl.inspect_ref(files["A:\\ZFC\\LVREF.BIN"])
    assert ref_info["header"]["ref_captured"] == 15
    assert files["A:\\ZFC\\LVREF.BIN"][64 : 64 + 412] == stock_gamma
