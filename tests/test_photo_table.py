"""Verify exact WLCP table-reader bytes and its non-publishing error paths."""
from pathlib import Path
import hashlib
import shutil
import struct

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
import pytest
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3

from zfc_prism.container import extract_eg_from_container
from zfc_prism.loader.card_loader import ZfcLoaderConfig, build_card_patch
from zfc_prism.loader.photo_lut import LUT_BYTES, LUT_PATH, READY, WRONG_LENGTH, OPEN_FAILED, IO_FAILED, install_photo_table, install_photo_worker
from zfc_prism.plan import Plan
from zfc_prism.platform.zfc_181 import CONTAINER_NAME
from zfc_prism.verify.unicorn_emu import UnicornHarness
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp


@pytest.fixture(scope="module", params=["reader", "worker", "stage"])
def reader(request, tmp_path_factory):
    path = Path(__file__).resolve().parents[1] / "inputs" / CONTAINER_NAME
    if not path.is_file():
        pytest.skip("Official C 1.81 container required")
    stock = extract_eg_from_container(path.read_bytes())
    feature = install_photo_table
    if request.param in ("worker", "stage"):
        if not shutil.which("arm-none-eabi-gcc"):
            pytest.skip("ARM compiler required for the combined photo module")
        with pytest.MonkeyPatch.context() as mp:
            mp.syspath_prepend(str(path.parents[1] / "tools"))
            from photo_kernel import build_kernel
        kernel, entry = build_kernel(tmp_path_factory.mktemp("photo-elf"), stage=request.param == "stage")
        def feature(plan):
            install_photo_worker(plan, kernel, entry)
            if request.param == "stage":
                plan.features["stage"] = dict(offline=True)
    blob, patch = build_card_patch(stock, features=[feature])
    return stock, unpack_wlcp(blob, expected_resident_id=patch.resident_id), feature, hashlib.sha256(blob).hexdigest()


def test_table_static(reader, record_property):
    stock, patch, feature, digest = reader
    record_property("wlcp_sha256", digest)
    for base in (*CHECK_BASES, LINK_BASE):
        plan = Plan(stock, tail_base=base, card=True)
        feature(plan)
        image = relocate(patch.tail, patch.relocs, base-LINK_BASE)
        assert bytes(plan.tail) == image and not patch.edits
        info = plan.features["photo_table"]
        offset = info["entry"] - base
        assert patch.init == [offset]
        for address, length, thumb, _ in plan.code_spans:
            assert thumb
            code = image[address-base:address-base+length]
            assert sum(i.size for i in Cs(CS_ARCH_ARM, CS_MODE_THUMB).disasm(code, address)) == length


@pytest.mark.parametrize("fault,size,expected", [
    ("", LUT_BYTES, READY), ("", LUT_BYTES-1, WRONG_LENGTH), ("", LUT_BYTES+1, WRONG_LENGTH),
    ("open", 0, OPEN_FAILED), ("read", LUT_BYTES, IO_FAILED),
    ("overcount", LUT_BYTES, IO_FAILED), ("close", LUT_BYTES, IO_FAILED),
])
def test_table_short_reads_and_faults(reader, fault, size, expected):
    stock, patch, feature, _ = reader
    base = CHECK_BASES[1]
    plan = Plan(stock, tail_base=base, card=True)
    feature(plan)
    fields = plan.features["photo_table"]
    emu = UnicornHarness()
    emu.write(base, relocate(patch.tail, patch.relocs, base-LINK_BASE))
    # Re-enter with a stale ready flag to ensure error exits invalidate the old table.
    emu.write(fields["status"], struct.pack("<I", READY))
    data = bytes((i ^ (i >> 8)) & 255 for i in range(size))
    position = 0
    closes = 0
    cfg = ZfcLoaderConfig()

    def service(cpu, address, count, user):
        nonlocal position, closes
        a, b, c, d = [cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        rc = cfg.fs_success
        if address == cfg.memset_zero:
            emu.write(a, bytes(b))
        elif address == cfg.fs_set_path:
            assert emu.read(b, len(LUT_PATH)) == LUT_PATH
        elif address == cfg.fs_open:
            assert b == c == 0
            rc = 0 if fault == "open" else rc
        elif address == cfg.fs_close:
            closes += 1
            rc = 0 if fault == "close" else rc
        elif address == cfg.fs_read:
            assert b == fields["table"] + position and c == LUT_BYTES+1-position
            part = data[position:position+min(c, 603)]
            if part:
                emu.write(b, part)
            position += len(part)
            emu.write(d, struct.pack("<I", c+1 if fault == "overcount" else len(part)))
            rc = 0 if fault == "read" and position >= 1206 else rc
        assert emu.read(fields["status"], 4) == bytes(4)
        cpu.reg_write(UC_ARM_REG_R0, rc)

    for f in (cfg.memset_zero, cfg.fs_set_path, cfg.fs_open, cfg.fs_read, cfg.fs_close):
        emu.write(f, b"\x70\x47")
        emu._uc.hook_add(UC_HOOK_CODE, service, begin=f, end=f)
    emu.call_thumb(base + patch.init[0])
    assert int.from_bytes(emu.read(fields["status"], 4), "little") == expected
    assert closes == int(fault != "open")
    if expected == READY:
        assert emu.read(fields["table"], LUT_BYTES) == data

    if "stage" in plan.features:
        job, params, src, dst = (0x41000000+i*4096 for i in range(4))
        emu.write(job, struct.pack("<6I", params, dst, 4, 2, 2, 0))
        emu.write(params, bytes(184))
        emu.write(params+0x18, struct.pack("<BxHH", 1, 2, 1))
        emu.write(params+0x70, struct.pack("<4I", src, src+2, 2, 2))
        emu.write(src, b"abcd")
        emu.write(dst, b"!!!!")
        rc = emu.call_thumb(plan.features["photo_worker"]["entry"], (job,)).r0
        assert rc == int(expected == READY) and emu.read(src, 4) == b"abcd"
        active = dst if rc else src
        assert emu.read(params+0x70, 8) == struct.pack("<II", active, active+2)
        if not rc:
            assert emu.read(dst, 4) == b"!!!!"
        return
    if "photo_worker" in plan.features:
        entry = plan.features["photo_worker"]["entry"]
        frame = 0x41000000
        yp, cp = frame+128, frame+256
        emu.write(frame, struct.pack("<8I", yp, cp, 2, 2, 2, 1, 2, 2))
        before = b"\x4b\x90\xa0\x50"
        emu.write(yp, before[:2])
        emu.write(cp, before[2:])
        rc = emu.call_thumb(entry, (frame,)).r0
        assert rc == int(expected == READY)
        assert (emu.read(yp,2) + emu.read(cp,2) != before) == bool(rc)
