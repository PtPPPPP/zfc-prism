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
    assert ref_info["header"]["ref_captured"] == 15


def test_fit_liveview_lut_v2_cmat_and_chroma33(tmp_path):
    sys.path.insert(0, str(ROOT / "tools"))
    import fit_liveview_lut as fl
    from zfc_prism.presets import generate_preset_cube_array, write_cube

    # TRI-X BW (index 6): 3x3 CMAT + 1D curve eliminates the monochrome error (~0.247 -> <0.01)
    _, title_bw, arr_bw = generate_preset_cube_array(6, size=17)
    bw_cube = write_cube(tmp_path / "trix_bw.cube", title_bw, arr_bw)
    bw_blob, bw_m = fl.fit_cube_to_lvlut(bw_cube, version=2, cmat_flags=1)
    assert len(bw_blob) == LVLUT_BYTES
    assert struct.unpack_from("<4I", bw_blob, 0) == (fl.LVLUT2_MAGIC, 2, LVLUT_BYTES, 7 | 8)
    assert bw_m["approx_rgb_mae"] > 0.20
    assert bw_m["cmat_rgb_mae"] < 0.01
    assert bw_blob[4600 : 4600 + 36] == bytes(36)

    # VELVIA (index 5): boosts chroma33 above stock 128 in midtones
    _, title_v, arr_v = generate_preset_cube_array(5, size=17)
    v_cube = write_cube(tmp_path / "velvia.cube", title_v, arr_v)
    v_blob, v_m = fl.fit_cube_to_lvlut(v_cube, version=2, cmat_flags=0)
    assert struct.unpack_from("<4I", v_blob, 0) == (fl.LVLUT2_MAGIC, 2, LVLUT_BYTES, 7)
    assert v_m["chroma33_mean"] > float(sum(fl.STOCK_CHROMA33_REF[:33]) / 33.0)
    assert v_blob[4600 + 33 : 4600 + 36] == b"\x00\x00\x00"


def test_fit_liveview_lut_v2_cmat_direct_and_residual_chroma33(tmp_path):
    sys.path.insert(0, str(ROOT / "tools"))
    import fit_liveview_lut as fl
    from zfc_prism.presets import generate_preset_cube_array, write_cube

    def build(idx: int, cmat_flags: int):
        name, title, arr = generate_preset_cube_array(idx, size=17)
        cpath = write_cube(tmp_path / f"p{idx}_{cmat_flags}.cube", title, arr)
        return fl.fit_cube_to_lvlut(cpath, version=2, cmat_flags=cmat_flags)

    # 01 WARM33: direct 3x3 CMAT halves hardware LiveView MAE vs chroma33-only
    _, warm_c33 = build(0, 0)
    _, warm_m = build(0, 9)
    assert warm_m["cmat_mode"] == "direct"
    assert warm_m["hw_lv_rgb_mae"] < 0.015
    assert warm_m["hw_lv_rgb_mae"] < warm_c33["hw_lv_rgb_mae"] * 0.5
    assert sum(warm_m["cmat_q"][0]) > sum(warm_m["cmat_q"][2])

    # 06 VELVIA: residual chroma33 avoids double-saturation vs cmat_flags=0
    _, vel_c33 = build(5, 0)
    _, vel_m = build(5, 9)
    assert vel_c33["chroma33_mean"] > 120.0
    assert 85.0 <= vel_m["chroma33_mean"] <= 112.0
    assert vel_m["hw_lv_rgb_mae"] < 0.032

    # 08 MATTE FILM: direct CMAT + residual chroma33 preserves accurate matte contrast
    _, mat_m = build(7, 9)
    assert mat_m["hw_lv_rgb_mae"] < 0.025
    assert 80.0 <= mat_m["chroma33_mean"] <= 105.0

    # 07 TRI-X BW: zeroed chroma33 and equal luma rows in CMAT
    bw_blob, bw_m = build(6, 9)
    assert bw_blob[4600:4636] == bytes(36)
    r0, r1, r2 = bw_m["cmat_q"]
    assert max(r0) - min(r0) > 200
    for j in range(3):
        assert max(abs(r0[j] - r1[j]), abs(r0[j] - r2[j])) <= 2


@pytest.mark.parametrize("bank", [0, 1])
def test_lv_v2_cmat_compose_and_tone17_isp_mmio(stock, artifact, tmp_path, bank):
    """Verify LVR2 capture, direct 3x3 CMAT + TONE17 redirect, and composed CMAT matrix multiply."""
    sys.path.insert(0, str(ROOT / "tools"))
    import fit_liveview_lut as fl

    def make_lvl2(cmat_flags: int, cmat_mats: list[list[int]], tone17_mask: int = 0) -> bytes:
        hdr_wo_hash = struct.pack(
            "<15I", fl.LVLUT2_MAGIC, 2, LVLUT_BYTES, 7 | (8 if (cmat_flags & 7) else 0) | (16 if tone17_mask else 0),
            0x3F, 0x0F, 0x01, 12, 0, 0, 0, 0, 0, 0, 0,
        )
        gamma = bytes((i * 3) & 0xFF for i in range(412)) * 6
        tone = bytes((i * 5) & 0xFF for i in range(516)) * 4
        chroma33 = bytes([128] * 9 + list(range(124, 28, -4)) + [0, 0, 0])
        t17_0 = struct.pack("<17I", *[0x100 + i for i in range(17)])
        t17_1 = struct.pack("<17I", *[0x200 + i for i in range(17)])
        ext = (
            struct.pack("<4I", cmat_flags, 10, tone17_mask, 0)
            + struct.pack("<9h", *cmat_mats[0])
            + struct.pack("<9h", *cmat_mats[1])
            + struct.pack("<9h", *cmat_mats[2])
            + b"\x00\x00"
            + t17_0 + t17_1 + bytes(276)
        )
        payload = gamma + tone + chroma33 + ext
        h = fl.checksum(struct.unpack("<15I", hdr_wo_hash)) ^ fl.checksum(struct.unpack(f"<{(LVLUT_BYTES - 64)//4}I", payload))
        return hdr_wo_hash + struct.pack("<I", h) + payload

    stock_m0 = [1024, 0, 0, 0, 1024, 0, 0, 0, 1024]
    stock_m1 = [512, 64, -64, 0, 512, 32, -32, 0, 512]
    stock_m2 = [900, 100, 24, 20, 950, 54, 10, 40, 974]
    stock_cmat = bytearray(176)
    struct.pack_into("<9h", stock_cmat, 0x00, *stock_m0)
    struct.pack_into("<9h", stock_cmat, 0x14, *stock_m1)
    struct.pack_into("<9h", stock_cmat, 0x88, *stock_m2)
    # Non-matrix sentinel bytes in desc+0x54 must stay intact during CMAT rewrite
    stock_cmat[0x12:0x14] = b"\x55\x02"
    stock_cmat[0x40:0x44] = b"\xde\xad\xbe\xef"
    stock_cmat_bytes = bytes(stock_cmat)

    def run_v2(lvl_blob: bytes):
        files = {"A:\\ZFC\\LVLUT.BIN": lvl_blob, "A:\\ZFC\\WL.LOG": b"S=01\r\n"}
        e, m = prepare_harness(stock, artifact, files)
        hl_params, lut_payload, aux_buf, cmat_obj, mipu_ctx = 0x30000000, 0x30010000, 0x30020000, 0x30028000, 0x30050000
        lv_struct = 0xC236C298
        for addr, sz in ((hl_params, 0x1000), (lut_payload, 0x8000), (aux_buf, 0x4000),
                         (cmat_obj, 0x1000), (mipu_ctx, 0x1000), (lv_struct, 0x1000), (0xC1809098, 0x100)):
            e.map_region(addr, sz)
        mmio_base = 0x20380000 + (bank << 18)
        e.map_region(mmio_base, 0x10000)

        e.write(cmat_obj + 0x2B8, stock_cmat_bytes)
        e.write(lut_payload + 0x0798, bytes(412))
        e.write(lut_payload + 0x195C, bytes(516))
        e.write(lut_payload + 0x2F70, fl.STOCK_CHROMA33_REF)
        e.write(lut_payload + 0x0670, bytes(68))
        e.write(lut_payload + 0x06B4, bytes(68))
        e.write(lut_payload + 0x39E9, b"\x01")
        e.write(lut_payload + 0x3A01, b"\x01")
        e.write(lut_payload + 0x39D9, b"\x01")
        e.write(lut_payload + 0x39DA, b"\x01")
        e.write(lut_payload + 0x39DB, b"\x01")
        e.write(hl_params + 0x35C, words(cmat_obj, lut_payload, aux_buf))
        e.write(lv_struct + 4, words(1))
        e.write(0xC1809098 + 4, words(mipu_ctx))
        e.write(mipu_ctx, bytes(4) + bytes([bank]))

        def no_mutate(uc, access, addr, size, value, user):
            # Stock 0x100A9580 updates its own header/mode bytes when [hl_params+0x35C] != 0;
            # lv_hook (inside LOAD) must NEVER mutate any stock buffer.
            pc = uc.reg_read(UC_ARM_REG_PC)
            if LOAD <= pc < LOAD + 0x100000:
                raise AssertionError(f"lv_hook mutated stock buffer at {addr:#x} (pc={pc:#x})!")

        e._uc.hook_add(UC_HOOK_MEM_WRITE, no_mutate, begin=hl_params, end=cmat_obj + 0xFFF)

        def stub_sync(cpu, pc, size, unused):
            cpu.reg_write(UC_ARM_REG_R0, 0)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        for pc in (0x1021A236, 0x1021A218, 0x1020449C):
            e._uc.hook_add(UC_HOOK_CODE, stub_sync, begin=pc, end=pc)

        assert e.call_thumb(0x100AA6E8, (0, hl_params), max_insns=0).r0 == 1
        er = e.call_thumb(m["lv_export"], (m["arena"], m["ref_path"], m["log_path"]), max_insns=0).r0
        assert er == 0x4C561001, f"{er:#x}"
        return e, mmio_base, files["A:\\ZFC\\LVREF.BIN"]

    # Case A: direct 3-slot CMAT + TONE17 redirect
    lut_m0 = [307, 602, 115, 307, 602, 115, 307, 602, 115]
    lut_m1 = [1000, 10, 14, 0, 1024, 0, -10, 20, 1014]
    lut_m2 = [800, 200, 24, 50, 900, 74, 0, 100, 924]
    e_a, mmio_a, ref_a = run_v2(make_lvl2(0x7, [lut_m0, lut_m1, lut_m2], tone17_mask=0x3))
    info_a = fl.inspect_ref(ref_a)
    assert info_a["header"]["magic"] == fl.LVREF2_MAGIC and info_a["header"]["version"] == 2
    assert info_a["cmat_seen"] == 1 and info_a["cmat_applied"] == 1
    assert "0x54" in info_a["desc_seen_offsets"]
    assert info_a["stock_cmat_matrices"]["slot0_0x00"]["matrix"][0] == [1024, 0, 0]
    assert info_a["stock_cmat_matrices"]["slot1_0x14"]["matrix"][0] == [512, 64, -64]
    # Check 0x1011D39C bit-packed write at 0x20380B00 (slot0 row0[0]=307, tail=0x0255)
    assert struct.unpack("<I", e_a.read(mmio_a + 0x0B00, 4))[0] == (307 | (0x0255 << 16))
    # Check 0x1011D6CE write at 0x20380B64 (slot1[0]=1000)
    assert struct.unpack("<i", e_a.read(mmio_a + 0x0B64, 4))[0] == 1000
    # Check 0x1011D850 write at 0x20380B94 (slot2[0]=800)
    assert struct.unpack("<i", e_a.read(mmio_a + 0x0B94, 4))[0] == 800

    # Case B: compose CMAT (slot0 * stock_m0 -> here non-identity stock_m0 = 2x identity => scaled?)
    id_m = [1024, 0, 0, 0, 1024, 0, 0, 0, 1024]
    # Use lut_m0 = monochrome luma on slot1 (composed with stock_m1)
    e_b, mmio_b, ref_b = run_v2(make_lvl2(0x2 | 0x8, [id_m, lut_m0, id_m]))
    assert fl.inspect_ref(ref_b)["cmat_applied"] == 1
    # Expected row0 col0 of (lut_m0 * stock_m1) >> 10:
    # (307*512 + 602*0 + 115*(-32) + 512) >> 10 = (157184 - 3680 + 512) >> 10 = 150
    expected_00 = (307 * 512 + 602 * 0 + 115 * (-32) + 512) >> 10
    assert struct.unpack("<i", e_b.read(mmio_b + 0x0B64, 4))[0] == expected_00
