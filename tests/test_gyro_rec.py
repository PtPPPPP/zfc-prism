"""Layer 1 static + Layer 2 Unicorn + Gyroflow host pipeline tests for G1 recording gyro card."""
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_PROT_EXEC, UC_PROT_READ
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
from zfc_prism.loader.gyro_rec import (
    DEFAULT_I2C_BASE,
    RECORD_BYTES,
    SITES,
    install,
)
from zfc_prism.plan import Plan
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

ROOT = Path(__file__).resolve().parents[1]
OK = 0x04370080

SAMPLE_TRACE6 = [
    (0, 0, 8192, 0, 0, 0),
    (0, 0, 8192, 0, 0, 0),
    (0, 0, 8192, 0, 0, 0),
    (0, 0, 8192, 0, 0, 0),
    (-120, 2048, 8000, 1024, 0, 0),
    (2048, -150, 7950, 0, -2048, 0),
    (0, 0, 8192, 0, 0, 3072),
    (512, -512, 8100, -500, 750, -1000),
    (0, 0, 8192, 128, -256, 512),
    (0, 0, 8192, -128, 256, -512),
    (100, 200, 8180, 320, 640, 960),
    (0, 0, 8192, 0, 0, 0),
]


def words(*v: int) -> bytes:
    return struct.pack(f"<{len(v)}I", *v)


@pytest.fixture(scope="module")
def artifact(stock):
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(ROOT / "tools"))
        from build_gyro_rec import build

    blob, plan, feature, info = build()
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    return patch, feature, info, {
        k: (v + LOAD - LINK_BASE if isinstance(v, int) and v >= LINK_BASE else v)
        for k, v in plan.features["gyro_rec"].items()
    }


def install_fs_and_clock(
    e: UnicornHarness,
    files: dict[str, bytes],
    *,
    timestamps: list[int] | None = None,
    open_fail: bool = False,
    write_fail: bool = False,
):
    handles: dict[int, tuple[str, int, int]] = {}
    fs_paths: dict[int, str] = {}
    fs_fd_map: dict[int, int] = {}
    writes_log: list[tuple[str, int]] = []
    next_fd = 10
    ts_iter = iter(timestamps) if timestamps is not None else None
    ts_counter = 1_000_000

    def read_cstr(addr: int) -> str:
        raw = bytearray()
        while len(raw) < 128:
            b = e.read(addr + len(raw), 1)
            if b == b"\x00":
                break
            raw.extend(b)
        return raw.decode("ascii")

    def hook_fn(cpu, pc, size, unused):
        nonlocal next_fd, ts_counter
        a, b, c, d = [cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        if pc == 0x101D6708:
            val = next(ts_iter) if ts_iter is not None else ts_counter
            if ts_iter is None:
                ts_counter += 5000
            e.write(a, struct.pack("<Q", val))
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
            return

        ret = 0
        if pc in (0x1002C20C, 0x1002C1E4):
            pass
        elif pc == 0x1019890C:
            e.write(a, bytes(b))
        elif pc == 0x103370AE:
            fs_paths[a] = read_cstr(b)
        elif pc == 0x103370B2:
            path = fs_paths.get(a, "")
            if open_fail or (b == 0 and path not in files):
                ret = 0x80000001
            else:
                if b & 0x200:
                    files[path] = b""
                fd = next_fd
                next_fd += 1
                e.write(a + 8, words(fd))
                handles[fd] = (path, b, 0)
                fs_fd_map[a] = fd
                ret = OK
        elif pc == 0x10337224:
            fd = fs_fd_map.get(a, 0)
            if fd not in handles:
                ret = 0x80000002
            else:
                path, mode, pos = handles[fd]
                data = files.get(path, b"")
                take = min(c, max(0, len(data) - pos))
                if take:
                    e.write(b, data[pos : pos + take])
                e.write(d, words(take))
                handles[fd] = (path, mode, pos + take)
                ret = OK
        elif pc == 0x102C647A:
            if a not in handles or write_fail:
                ret = 1
            else:
                path, mode, pos = handles[a]
                payload = e.read(b, c)
                cur = bytearray(files.get(path, b""))
                if pos > len(cur):
                    cur.extend(bytes(pos - len(cur)))
                cur[pos : pos + c] = payload
                files[path] = bytes(cur)
                writes_log.append((path, len(payload)))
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

    for pc in (
        0x101D6708,
        0x1002C20C,
        0x1002C1E4,
        0x1019890C,
        0x103370AE,
        0x103370B2,
        0x10337224,
        0x102C647A,
        0x102C63FE,
    ):
        e.map_region(pc, 4)
        e._uc.hook_add(UC_HOOK_CODE, hook_fn, begin=pc, end=pc)
    return writes_log


def install_i2c_icm42605(
    e: UnicornHarness,
    trace: list[tuple[int, int, int, int, int, int]],
    *,
    i2c_base: int = DEFAULT_I2C_BASE,
    nack_on_write: bool = False,
    nack_on_read: bool = False,
    short_rx_bytes: int | None = None,
):
    e.map_region(i2c_base, 0x1000)
    state = {
        "ctrl": 0,
        "xfer": 0,
        "isr": 0,
        "tx": [],
        "rx": [],
        "writes": {},
        "sample_idx": 0,
    }

    def sync_regs():
        status = 0x20 if state["rx"] else 0
        e.write(i2c_base + 0x04, words(status))
        e.write(i2c_base + 0x10, words(state["isr"]))

    def on_write(cpu, access, addr, size, value, user):
        off = addr - i2c_base
        if off == 0x00:
            state["ctrl"] = value
            if value & 0x40:
                state["tx"].clear()
        elif off == 0x0C:
            state["tx"].append(value & 0xFF)
        elif off == 0x14:
            state["xfer"] = value
        elif off == 0x10:
            state["isr"] &= ~value
        elif off == 0x08:
            assert (value & 0x7F) == 0x68
            if state["tx"] and len(state["tx"]) == 2:
                if nack_on_write:
                    state["isr"] = 0x04
                else:
                    state["writes"][state["tx"][0]] = state["tx"][1]
                    state["isr"] = 0x01
                state["tx"].clear()
            elif state["tx"] and len(state["tx"]) == 1:
                reg = state["tx"].pop(0)
                assert reg == 0x1F
                state["isr"] = 0x04 if nack_on_read else 0x01
            elif state["ctrl"] & 1:
                if nack_on_read:
                    state["isr"] = 0x04
                else:
                    row = trace[min(state["sample_idx"], len(trace) - 1)]
                    state["sample_idx"] += 1
                    raw = struct.pack(">6h", *row)
                    take = len(raw) if short_rx_bytes is None else min(len(raw), short_rx_bytes)
                    state["rx"] = list(raw[:take])
                    state["isr"] = 0x01
        sync_regs()

    def on_read(cpu, access, addr, size, value, user):
        off = addr - i2c_base
        if off == 0x0C:
            byte = state["rx"].pop(0) if state["rx"] else 0
            e.write(i2c_base + 0x0C, words(byte))
            e.write(i2c_base + 0x04, words(0x20 if state["rx"] else 0))
        elif off == 0x04:
            e.write(i2c_base + 0x04, words(0x20 if state["rx"] else 0))
        elif off == 0x10:
            e.write(i2c_base + 0x10, words(state["isr"]))

    e._uc.hook_add(UC_HOOK_MEM_WRITE, on_write, begin=i2c_base, end=i2c_base + 0x1F)
    e._uc.hook_add(UC_HOOK_MEM_READ, on_read, begin=i2c_base, end=i2c_base + 0x1F)
    sync_regs()
    return state


def prepare_harness(stock, patch, *, files=None, trace=SAMPLE_TRACE6, **kwargs):
    e = UnicornHarness()
    e.write(BASE, stock)
    e.write(LOAD, relocate(patch.tail, patch.relocs, LOAD - LINK_BASE))
    for edit in patch.edits:
        assert e.read(edit.address, len(edit.expected)) == edit.expected
        e.write(edit.address, relocate(edit.replacement, edit.relocs, LOAD - LINK_BASE))
    files = {"A:\\ZFC\\WL.LOG": b"S=01\r\n"} if files is None else files
    writes_log = install_fs_and_clock(e, files, **kwargs)
    i2c_state = install_i2c_icm42605(e, trace)
    e.write(0xC180FFE4, b"\x04")
    return e, files, writes_log, i2c_state


def test_build_and_relocations(stock, artifact):
    patch, feature, info, _ = artifact
    assert [e.address for e in patch.edits] == SITES
    assert len(patch.init) == 1
    assert info["max_samples"] == 4096
    assert info["kernel_bytes"] > 0
    assert len(patch.tail) <= 0x200000

    for base in (LINK_BASE, *CHECK_BASES, LOAD):
        plan = Plan(stock, tail_base=base, card=True)
        feature(plan)
        tail = relocate(patch.tail, patch.relocs, base - LINK_BASE)
        assert tail == bytes(plan.tail)
        for addr, n, thumb, _ in plan.code_spans:
            insns = disassemble(tail[addr - base : addr - base + n], addr, thumb=thumb)
            assert not any(i.mnemonic.startswith(("v", "sdiv", "udiv")) for i in insns)
        for edit, direct in zip(patch.edits, plan.edits, strict=True):
            assert relocate(edit.replacement, edit.relocs, base - LINK_BASE) == direct.replacement


def test_unicorn_recording_lifecycle_and_ts6_pipeline(stock, artifact, tmp_path):
    patch, _, _, m = artifact
    e, files, writes_log, i2c_state = prepare_harness(stock, patch)

    res_boot = e.call_thumb(m["gyro_boot"], ())
    assert res_boot.r0 == 0 and res_boot.sp_before == res_boot.sp_after and res_boot.callee_saved_ok

    res_start = e.call_thumb(m["gyro_rec_start"], (m["arena"],))
    assert res_start.r0 == 1 and res_start.sp_before == res_start.sp_after and res_start.callee_saved_ok
    assert i2c_state["writes"] == {0x4F: 0x27, 0x50: 0x47, 0x4E: 0x0F}

    for _ in SAMPLE_TRACE6:
        res_sample = e.call_thumb(m["gyro_rec_sample"], (m["arena"], 0, 1024, 1000))
        assert res_sample.r0 == 1 and res_sample.sp_before == res_sample.sp_after and res_sample.callee_saved_ok

    res_stop = e.call_thumb(m["gyro_rec_stop"], (m["arena"],))
    assert res_stop.r0 == len(SAMPLE_TRACE6) and res_stop.sp_before == res_stop.sp_after and res_stop.callee_saved_ok
    # Post-stop calls are cleanly ignored without touching ring or I2C.
    assert e.call_thumb(m["gyro_rec_sample"], (m["arena"], 0, 1024, 1000)).r0 == 0

    # Zero SD writes during active recording lifecycle.
    assert writes_log == []

    res_exp = e.call_thumb(m["gyro_rec_export"], (m["arena"], m["ts6_path"], m["inf_path"], m["log_path"]))
    assert res_exp.sp_before == res_exp.sp_after and res_exp.callee_saved_ok
    assert res_exp.r0 == 0x4731100C

    ts6_bytes = files["A:\\ZFC\\GYRO.TS6"]
    assert len(ts6_bytes) == len(SAMPLE_TRACE6) * RECORD_BYTES
    assert b"G1 V1 N=0000000C D=00000000 C=00000000 E=00000000\r\n" == files["A:\\ZFC\\GYRO.INF"]
    assert files["A:\\ZFC\\WL.LOG"] == b"S=01\r\nG1 N=0000000C D=00000000 C=00000000 E=00000000\r\n"

    stamps = [struct.unpack_from("<Q", ts6_bytes, i * RECORD_BYTES)[0] for i in range(len(SAMPLE_TRACE6))]
    assert all(a < b for a, b in zip(stamps, stamps[1:]))
    axes = [struct.unpack_from(">6h", ts6_bytes, i * RECORD_BYTES + 8) for i in range(len(SAMPLE_TRACE6))]
    assert axes == SAMPLE_TRACE6

    # Feed exported GYRO.TS6 directly into host tools/gyro_to_jsonl.py.
    ts6_file = tmp_path / "GYRO.TS6"
    ts6_file.write_bytes(ts6_bytes)
    jsonl_file = tmp_path / "capture.jsonl"
    subprocess.run(
        [sys.executable, str(ROOT / "tools/gyro_to_jsonl.py"), str(ts6_file), str(jsonl_file),
         "--frame-rate", "30", "--frames", "4"],
        check=True,
    )
    import json

    rows = [json.loads(line) for line in jsonl_file.read_text().splitlines()]
    assert len(rows) == 4
    imu_all = [s for row in rows for s in row["frame"]["imu"]]
    assert len(imu_all) == len(SAMPLE_TRACE6)
    assert imu_all[0]["accelerometerZ"] == pytest.approx(8192 * 4 * 9.80665 / 32768)
    assert imu_all[6]["gyroscopeZ"] == pytest.approx(3072 * 1000 / 32768)
    assert all(a["sampleTimestampUs"] < b["sampleTimestampUs"] for a, b in zip(imu_all, imu_all[1:]))

    if shutil.which("ffmpeg"):
        clip = tmp_path / "clip.mov"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x48:r=30:d=0.1334",
             "-frames:v", "4", "-c:v", "mpeg4", str(clip)],
            check=True,
        )
        assert clip.exists() and clip.stat().st_size > 0
        schema = Path(__import__("os").environ.get("GYROFLOW_PROTO", ""))
        if schema.is_file() and shutil.which("MP4Box") and shutil.which("protoc"):
            muxed = tmp_path / "clip_gyro.mov"
            subprocess.run(
                [sys.executable, str(ROOT / "tools/embed_gyro.py"), str(clip), str(jsonl_file), str(schema), str(muxed)],
                check=True,
            )
            assert muxed.exists() and muxed.stat().st_size > clip.stat().st_size


def test_unicorn_auto_arm_and_timestamp_clamp(stock, artifact):
    patch, _, _, m = artifact
    # Duplicate/regressing timestamps force monotonic clamp (+1 us); 5th clock read is stop.
    e, files, _, _ = prepare_harness(stock, patch, timestamps=[5_000_000, 5_000_100, 5_000_100, 5_000_050, 5_000_200])

    ctx = 0x31000000
    e.map_region(ctx, 0x1000)
    e.write(ctx + 0x464, words(0))

    assert e.call_thumb(m["gyro_rec_sample"], (m["arena"], ctx, 1024, 1000)).r0 == 1
    assert e.call_thumb(m["gyro_rec_sample"], (m["arena"], ctx, 1024, 1000)).r0 == 1
    assert e.call_thumb(m["gyro_rec_sample"], (m["arena"], ctx, 1024, 1000)).r0 == 1
    assert e.call_thumb(m["gyro_rec_stop"], (m["arena"],)).r0 == 3

    auto_arms, = words_unpack = struct.unpack("<I", e.read(m["arena"] + 44, 4))
    clamped, = struct.unpack("<I", e.read(m["arena"] + 32, 4))
    assert auto_arms == 1
    assert clamped == 2

    res_exp = e.call_thumb(m["gyro_rec_export"], (m["arena"], m["ts6_path"], 0, 0))
    assert res_exp.r0 == 0x47311003
    ts6 = files["A:\\ZFC\\GYRO.TS6"]
    stamps = [struct.unpack_from("<Q", ts6, i * RECORD_BYTES)[0] for i in range(3)]
    assert stamps == [5_000_100, 5_000_101, 5_000_102]


def test_unicorn_i2c_nack_and_ring_full(stock):
    from zfc_prism.loader.gyro_rec import compile_g1_kernel
    from zfc_prism.loader.card_loader import build_card_patch

    kernel, syms = compile_g1_kernel()
    blob, _ = build_card_patch(stock, features=[lambda p: install(p, kernel, syms, max_samples=4)])
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    plan_for_map = Plan(stock, tail_base=LOAD, card=True)
    m = install(plan_for_map, kernel, syms, max_samples=4)

    # 1. Config NACK -> state=ERROR, err=1, ER=0x47313100.
    e1 = UnicornHarness()
    e1.write(BASE, stock)
    e1.write(LOAD, relocate(patch.tail, patch.relocs, LOAD - LINK_BASE))
    files1 = {"A:\\ZFC\\WL.LOG": b"S=01\r\n"}
    install_fs_and_clock(e1, files1)
    install_i2c_icm42605(e1, SAMPLE_TRACE6, nack_on_write=True)
    e1.write(0xC180FFE4, b"\x04")

    assert e1.call_thumb(m["gyro_rec_start"], (m["arena"],)).r0 == 0
    res_nack = e1.call_thumb(m["gyro_rec_export"], (m["arena"], m["ts6_path"], 0, 0))
    assert res_nack.r0 == 0x47313100
    assert "A:\\ZFC\\GYRO.TS6" not in files1

    # 2. Ring full with max_samples=4 and 6 samples -> 4 stored, 2 dropped, zero overwrite past ring.
    e2 = UnicornHarness()
    e2.write(BASE, stock)
    e2.write(LOAD, relocate(patch.tail, patch.relocs, LOAD - LINK_BASE))
    files2 = {"A:\\ZFC\\WL.LOG": b"S=01\r\n"}
    install_fs_and_clock(e2, files2)
    install_i2c_icm42605(e2, SAMPLE_TRACE6)
    e2.write(0xC180FFE4, b"\x04")
    sentinel = b"G1CANARY"
    e2.write(m["ring"] + 4 * RECORD_BYTES, sentinel)

    assert e2.call_thumb(m["gyro_rec_start"], (m["arena"],)).r0 == 1
    results = [e2.call_thumb(m["gyro_rec_sample"], (m["arena"], 0, 1024, 1000)).r0 for _ in range(6)]
    assert results == [1, 1, 1, 1, 0, 0]
    assert e2.read(m["ring"] + 4 * RECORD_BYTES, len(sentinel)) == sentinel
    dropped, = struct.unpack("<I", e2.read(m["arena"] + 28, 4))
    assert dropped == 2
    assert e2.call_thumb(m["gyro_rec_stop"], (m["arena"],)).r0 == 4
    assert e2.call_thumb(m["gyro_rec_export"], (m["arena"], m["ts6_path"], 0, 0)).r0 == 0x47311004


def test_unicorn_stock_mp4_sample_hook_transparency(stock, artifact):
    patch, _, _, m = artifact
    e, files, writes_log, _ = prepare_harness(stock, patch)
    e._uc.mem_protect(BASE, (len(stock) + 4095) & ~4095, UC_PROT_EXEC | UC_PROT_READ)

    # Stock MP4 muxer fixture matching tools/replay_movie_callbacks.py
    CTX = 0x30000000
    DESC = CTX + 0x1000
    TABLES = CTX + 0x2000
    PAYLOAD = 0x40000000
    FILE_WRITE = 0x102E9140
    SINGLE = 0x102DF20C
    stride = 0x1000

    e.map_region(CTX, TABLES - CTX + 4 * stride)
    e.map_region(PAYLOAD, 0x2000)
    for j, offset in enumerate((0x204, 0x230, 0x26C, 0x280)):
        e.write(CTX + offset, words(TABLES + j * stride))
    e.write(CTX + 0x418, struct.pack("<Q", 0x100000))
    e.write(CTX + 0x4B8, struct.pack("<Q", 0x100000))
    e.write(CTX + 0x444, words(16))
    e.write(CTX + 0x448, words(1000))

    stock_writes = []

    def stock_file_write(cpu, addr, size, user):
        stock_writes.append(cpu.reg_read(UC_ARM_REG_R2))
        cpu.reg_write(UC_ARM_REG_R0, 1)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    e._uc.hook_add(UC_HOOK_CODE, stock_file_write, begin=FILE_WRITE, end=FILE_WRITE)

    # Submit 3 stock video packets through unmodified 0x102DF20C -> patched 0x10449D06!
    sizes = (512, 768, 640)
    for idx, sz in enumerate(sizes):
        e.write(PAYLOAD, bytes([(idx + 1) & 0xFF]) * sz)
        e.write(DESC, words(PAYLOAD, sz, 1, 1 if idx == 0 else 0, 0, 0))
        res = e.call_thumb(SINGLE, (CTX, DESC))
        assert res.r0 == 0 and res.sp_before == res.sp_after and res.callee_saved_ok

    assert stock_writes == list(sizes)
    assert writes_log == []
    mux_count, = struct.unpack("<I", e.read(CTX + 0x464, 4))
    assert mux_count == 3
    recorded, = struct.unpack("<I", e.read(m["arena"] + 20, 4))
    auto_arms, = struct.unpack("<I", e.read(m["arena"] + 44, 4))
    assert recorded == 3 and auto_arms == 1

    assert e.call_thumb(m["gyro_rec_stop"], (m["arena"],)).r0 == 3
    assert e.call_thumb(m["gyro_rec_export"], (m["arena"], m["ts6_path"], m["inf_path"], m["log_path"])).r0 == 0x47311003
    assert len(files["A:\\ZFC\\GYRO.TS6"]) == 3 * RECORD_BYTES
    axes = [struct.unpack_from(">6h", files["A:\\ZFC\\GYRO.TS6"], i * RECORD_BYTES + 8) for i in range(3)]
    assert axes == SAMPLE_TRACE6[:3]
