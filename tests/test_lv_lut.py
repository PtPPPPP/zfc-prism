"""Static + Unicorn tests for LV1 (60fps Liveview LVIIP/LVMIPU LUT redirector & ref dumper)."""
from pathlib import Path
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

from test_photo_observer import BASE, LOAD, UnicornHarness, stock
from zfc_prism.assembly import disassemble
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID
from zfc_prism.loader.lv_lut import GAMMA_BYTES, HUE_BYTES, LUT_OFFSET, LVLUT_BYTES, LVREF_BYTES, SITES, TONE_BYTES
from zfc_prism.plan import Plan
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

ROOT = Path(__file__).resolve().parents[1]
OK = 0x04370080


def words(*v):
    return struct.pack(f"<{len(v)}I", *v)


def write_test_cubes(tmp_path: Path) -> tuple[Path, Path]:
    n17 = 17
    id_lines = ["TITLE \"Identity 17\"", f"LUT_3D_SIZE {n17}", ""]
    for b in range(n17):
        for g in range(n17):
            for r in range(n17):
                id_lines.append(f"{r / (n17 - 1):.6f} {g / (n17 - 1):.6f} {b / (n17 - 1):.6f}")
    id_path = tmp_path / "identity17.cube"
    id_path.write_text("\n".join(id_lines) + "\n")

    n33 = 33
    warm_lines = ["TITLE \"Warm Film 33\"", f"LUT_3D_SIZE {n33}", ""]
    for b in range(n33):
        bf = b / (n33 - 1)
        for g in range(n33):
            gf = g / (n33 - 1)
            for r in range(n33):
                rf = r / (n33 - 1)
                ro = min(1.0, max(0.0, 0.90 * rf + 0.08 * gf + 0.06))
                go = min(1.0, max(0.0, 0.95 * gf + 0.03 * (1.0 - bf)))
                bo = min(1.0, max(0.0, 0.84 * bf + 0.06 * gf))
                warm_lines.append(f"{ro:.6f} {go:.6f} {bo:.6f}")
    warm_path = tmp_path / "warm33.cube"
    warm_path.write_text("\n".join(warm_lines) + "\n")
    return id_path, warm_path


@pytest.fixture(scope="module")
def artifact(stock):
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(ROOT / "tools"))
        from build_lv_lut import build

    blob, plan, feature = build()
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    assert [e.address for e in patch.edits] == SITES
    assert len(patch.init) == 1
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
    return patch, {k: v + LOAD - LINK_BASE for k, v in plan.features["lv_lut"].items()}


def install_fs_hooks(e: UnicornHarness, files: dict[str, bytes], *, io_fail: bool = False):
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
            if fd not in handles or io_fail:
                ret = 0x80000002
            else:
                path, mode, pos = handles[fd]
                data = files.get(path, b"")
                cap = 1024 if path.endswith("LVLUT.BIN") else 65536
                take = min(c, max(0, len(data) - pos), cap)
                if take:
                    e.write(b, data[pos : pos + take])
                e.write(d, words(take))
                handles[fd] = (path, mode, pos + take)
                ret = OK
        elif pc == 0x102C647A:
            if a not in handles or io_fail:
                ret = 1
            else:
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
            if a in handles:
                del handles[a]
                ret = 0
            else:
                ret = 1
        cpu.reg_write(UC_ARM_REG_R0, ret)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    e._fs_paths = {}
    e._fs_fd_map = {}
    for pc in (0x1002C20C, 0x1002C1E4, 0x1019890C, 0x103370AE, 0x103370B2, 0x10337224, 0x102C647A, 0x102C63FE):
        e.map_region(pc, 4)
        e._uc.hook_add(UC_HOOK_CODE, fs_hook, begin=pc, end=pc)


def prepare_harness(stock, artifact, files: dict[str, bytes], *, io_fail: bool = False):
    patch, m = artifact
    e = UnicornHarness()
    e.write(BASE, stock)
    e.write(LOAD, relocate(patch.tail, patch.relocs, LOAD - LINK_BASE))
    for edit in patch.edits:
        e.write(edit.address, relocate(edit.replacement, edit.relocs, LOAD - LINK_BASE))
    install_fs_hooks(e, files, io_fail=io_fail)
    e.write(0xC180FFE4, b"\x04")
    e.call_thumb(m["lv_boot"], (LOAD,), max_insns=0)
    return e, m


def test_fit_liveview_lut_identity_and_warm_cube(tmp_path):
    sys.path.insert(0, str(ROOT / "tools"))
    import fit_liveview_lut as fl

    id_cube, warm_cube = write_test_cubes(tmp_path)
    id_out = tmp_path / "ID_LV.BIN"
    warm_out = tmp_path / "WARM_LV.BIN"

    subprocess.run(
        [sys.executable, str(ROOT / "tools/fit_liveview_lut.py"), "--cube", str(warm_cube), "--output", str(warm_out)],
        check=True,
    )
    warm_bytes = warm_out.read_bytes()
    assert len(warm_bytes) == LVLUT_BYTES
    assert struct.unpack_from("<4I", warm_bytes, 0) == (fl.LVLUT_MAGIC, 1, LVLUT_BYTES, 7)

    id_bytes, id_metrics = fl.fit_cube_to_lvlut(id_cube)
    _, warm_metrics = fl.fit_cube_to_lvlut(warm_cube)
    assert len(id_bytes) == LVLUT_BYTES
    assert id_metrics["approx_rgb_mae"] < 0.002
    assert warm_metrics["approx_rgb_mae"] < warm_metrics["ungraded_rgb_mae"]

    g_r = struct.unpack_from("<206H", warm_bytes, 64)
    g_b = struct.unpack_from("<206H", warm_bytes, 64 + 4 * 412)
    assert all(a <= b for a, b in zip(g_r, g_r[1:]))
    assert g_r[0] > 0 and g_b[-1] < g_r[-1]

    with pytest.raises(ValueError):
        fl.inspect_ref(b"\x00" * 100)


def test_lv_lut_loader_statuses(stock, artifact, tmp_path):
    sys.path.insert(0, str(ROOT / "tools"))
    import fit_liveview_lut as fl

    _, warm_cube = write_test_cubes(tmp_path)
    lut_bytes, _ = fl.fit_cube_to_lvlut(warm_cube)

    e, m = prepare_harness(stock, artifact, {"A:\\ZFC\\WL.LOG": b"S=01\r\n"})
    assert e.call_thumb(m["lv_export"], (m["arena"], m["ref_path"], m["log_path"]), max_insns=0).r0 == 0x4C562000

    e_s, m = prepare_harness(stock, artifact, {"A:\\ZFC\\LVLUT.BIN": lut_bytes[:-1], "A:\\ZFC\\WL.LOG": b"S=01\r\n"})
    assert e_s.call_thumb(m["lv_export"], (m["arena"], m["ref_path"], m["log_path"]), max_insns=0).r0 == 0x4C563000

    e_l, m = prepare_harness(stock, artifact, {"A:\\ZFC\\LVLUT.BIN": lut_bytes + b"\x00", "A:\\ZFC\\WL.LOG": b"S=01\r\n"})
    assert e_l.call_thumb(m["lv_export"], (m["arena"], m["ref_path"], m["log_path"]), max_insns=0).r0 == 0x4C563000

    bad_crc = lut_bytes[:-4] + struct.pack("<I", struct.unpack_from("<I", lut_bytes, len(lut_bytes) - 4)[0] ^ 1)
    e_c, m = prepare_harness(stock, artifact, {"A:\\ZFC\\LVLUT.BIN": bad_crc, "A:\\ZFC\\WL.LOG": b"S=01\r\n"})
    assert e_c.call_thumb(m["lv_export"], (m["arena"], m["ref_path"], m["log_path"]), max_insns=0).r0 == 0x4C564000

    e_io, m = prepare_harness(stock, artifact, {"A:\\ZFC\\LVLUT.BIN": lut_bytes, "A:\\ZFC\\WL.LOG": b"S=01\r\n"}, io_fail=True)
    assert e_io.call_thumb(m["lv_export"], (m["arena"], m["ref_path"], m["log_path"]), max_insns=0).r0 in (0x4C565000, 0x4C565300)

    files = {"A:\\ZFC\\LVLUT.BIN": lut_bytes, "A:\\ZFC\\WL.LOG": b"S=01\r\n"}
    e_ok, m = prepare_harness(stock, artifact, files)
    assert e_ok.read(m["lut"], LVLUT_BYTES) == lut_bytes
    assert e_ok.call_thumb(m["lv_export"], (m["arena"], m["ref_path"], m["log_path"]), max_insns=0).r0 == 0x4C561000
    ref_info = fl.inspect_ref(files["A:\\ZFC\\LVREF.BIN"])
    assert ref_info["header"]["lut_status"] == 1
    assert files["A:\\ZFC\\WL.LOG"].startswith(b"S=01\r\nLV1 ")


@pytest.mark.parametrize("bank", [0, 1])
def test_lv_commit_end_to_end_isp_mmio(stock, artifact, tmp_path, bank):
    """Run real 0x100AA6E8 -> 0x100AADD6 -> lv_hook -> 0x100C9C8E -> 0x100C9092 -> ISP MMIO."""
    sys.path.insert(0, str(ROOT / "tools"))
    import fit_liveview_lut as fl

    _, warm_cube = write_test_cubes(tmp_path)
    lut_bytes, _ = fl.fit_cube_to_lvlut(warm_cube)

    stock_gamma = bytes((i * 19 + 5) & 0xFF for i in range(412))
    stock_tone = bytes((i * 41 + 17) & 0xFF for i in range(516))
    stock_hue = bytes((i * 73 + 29) & 0xFF for i in range(36))

    def run_commit(files: dict[str, bytes]):
        e, m = prepare_harness(stock, artifact, files)
        hl_params = 0x30000000
        lut_payload = 0x30010000
        aux_buf = 0x30020000
        mipu_ctx = 0x30050000
        lv_struct = 0xC236C298

        e.map_region(hl_params, 0x1000)
        e.map_region(lut_payload, 0x8000)
        e.map_region(aux_buf, 0x4000)
        e.map_region(mipu_ctx, 0x1000)
        e.map_region(lv_struct, 0x1000)
        e.map_region(0xC1809098, 0x100)
        mmio_base = 0x20380000 + (bank << 18)
        e.map_region(mmio_base, 0x10000)

        e.write(lut_payload + 0x0798, stock_gamma)
        e.write(lut_payload + 0x195C, stock_tone)
        e.write(lut_payload + 0x2F70, stock_hue)
        e.write(lut_payload + 0x39E9, b"\x01")
        e.write(lut_payload + 0x3A01, b"\x01")
        e.write(lut_payload + 0x39D9, b"\x01")
        e.write(hl_params + 0x360, struct.pack("<II", lut_payload, aux_buf))
        e.write(lv_struct + 4, words(1))
        e.write(0xC1809098 + 4, words(mipu_ctx))
        e.write(mipu_ctx, bytes(4) + bytes([bank]))

        def no_mutate(*args):
            raise AssertionError("Stock hl_params or lut_payload mutated")

        e._uc.hook_add(UC_HOOK_MEM_WRITE, no_mutate, begin=hl_params, end=lut_payload + 0x7FFF)

        def stub_sync(cpu, pc, size, unused):
            cpu.reg_write(UC_ARM_REG_R0, 0)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        for pc in (0x1021A236, 0x1021A218, 0x1020449C):
            e._uc.hook_add(UC_HOOK_CODE, stub_sync, begin=pc, end=pc)

        rc = e.call_thumb(0x100AA6E8, (0, hl_params), max_insns=0).r0
        assert rc == 1
        er = e.call_thumb(m["lv_export"], (m["arena"], m["ref_path"], m["log_path"]), max_insns=0).r0
        return (
            e.read(mmio_base + 0x3900, 412),
            e.read(mmio_base + 0x5134, 516),
            e.read(mmio_base + 0x1F90, 36),
            er,
            files["A:\\ZFC\\LVREF.BIN"],
        )

    # Case 1: missing LVLUT.BIN -> stock tables land in ISP MMIO and LVREF captures stock exactly
    g0, t0, h0, er0, ref0 = run_commit({"A:\\ZFC\\WL.LOG": b"S=01\r\n"})
    assert (g0, t0, h0) == (stock_gamma, stock_tone, stock_hue)
    assert er0 == 0x4C562000
    assert ref0[64 : 64 + 412] == stock_gamma
    assert ref0[476 : 476 + 516] == stock_tone
    assert ref0[992 : 992 + 36] == stock_hue

    # Case 2: LVLUT.BIN present -> custom curves land in ISP MMIO while LVREF preserves stock ref!
    g1, t1, h1, er1, ref1 = run_commit({"A:\\ZFC\\LVLUT.BIN": lut_bytes, "A:\\ZFC\\WL.LOG": b"S=01\r\n"})
    assert er1 == 0x4C561001
    assert g1 == lut_bytes[64 : 64 + 412]
    assert t1 == lut_bytes[2536 : 2536 + 516]
    assert h1 == lut_bytes[4600 : 4600 + 36]
    assert ref1[64 : 64 + 412] == stock_gamma
    assert ref1[476 : 476 + 516] == stock_tone
    assert ref1[992 : 992 + 36] == stock_hue
    ref_info = fl.inspect_ref(ref1)
    assert ref_info["header"]["applied_frames"] == 1
    assert ref_info["header"]["ref_captured"] == 7
