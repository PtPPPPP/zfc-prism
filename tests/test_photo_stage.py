"""Run the exact offline module in the stock retry loop, with synthetic services."""
import hashlib
from pathlib import Path
import shutil
import struct

import pytest
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP

from test_photo_co_lifecycle import run_co
from test_photo_observer import stock
from zfc_prism.loader.card_loader import build_card_patch
from zfc_prism.loader.photo_lut import install_photo_worker, READY, OPEN_FAILED
from zfc_prism.plan import Plan
from zfc_prism.verify.unicorn_emu import UnicornHarness
from zfc_prism.wlcp import LINK_BASE, unpack_wlcp, relocate

ROOT = Path(__file__).resolve().parents[1]
LOAD = 0xC2BA0000
JOB, DST, PARAM = 0x33000000, 0x33001100, 0x33002000
AFTER_PREPARE = 0x1021625A
MODULE_SHA = "bec475357614906c496e92f8f4fd657b6961e88cb9516361bfd45773ed3c7687"
NONLINEAR = "3ae5312ad7e970767688ad8b583426bda232882ba545a27f297e2952fb2c53a6"


@pytest.fixture(scope="module")
def stage(stock, tmp_path_factory):
    if not shutil.which("arm-none-eabi-gcc"):
        pytest.skip("Requires ARM compiler")
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(ROOT/"tools"))
        from photo_kernel import build_kernel
        from verify_photo_stage_qemu import known_lut
    raw, offset = build_kernel(tmp_path_factory.mktemp("stage"), stage=True)

    def feature(plan):
        install_photo_worker(plan, raw, offset)

    blob, _ = build_card_patch(stock, features=[feature])
    assert hashlib.sha256(blob).hexdigest() == MODULE_SHA
    patch = unpack_wlcp(blob)
    assert not patch.edits
    plan = Plan(stock, tail_base=LOAD, card=True)
    feature(plan)
    assert bytes(plan.tail) == relocate(patch.tail, patch.relocs, LOAD-LINK_BASE)

    def load(emu, grade):
        fields = plan.features["photo_table"]
        emu.write(LOAD, bytes(plan.tail))
        if grade != "missing":
            emu.write(fields["table"], known_lut(grade))
        emu.write(fields["status"], struct.pack("<I", OPEN_FAILED if grade == "missing" else READY))
        return plan.features["photo_worker"]["entry"]

    return load


class Fixture:
    """Inject only through the emulator, with a private, one-owner job per request."""
    def __init__(self, loader, grade, source):
        self.loader, self.grade, self.source = loader, grade, source
        self.calls, self.outputs, self.writes = 0, [], []

    def attach(self, emu, planes):
        self.planes = planes
        entry = self.loader(emu, self.grade)
        for i, p in enumerate(planes):
            emu.write(p, self.source[192*i:192*(i+1)])
            emu._uc.hook_add(UC_HOOK_MEM_WRITE, self.watch, begin=p, end=p+191)
        emu.write(DST-64, b"!"*512)

        def inject(cpu, address, size, data):
            if self.calls:
                assert self.calls == 1 and cpu.reg_read(UC_ARM_REG_R0) == int(self.grade != "missing")
                self.calls += 1
                return
            self.calls = 1
            params = cpu.reg_read(UC_ARM_REG_SP)+0x40
            assert emu.read(params+0x70, 8) == struct.pack("<II", *planes)
            emu.write(JOB, struct.pack("<6I", params, DST, 384, 192, 192, 0))
            cpu.reg_write(UC_ARM_REG_R0, JOB)
            cpu.reg_write(UC_ARM_REG_LR, address | 1)
            cpu.reg_write(UC_ARM_REG_PC, entry | 1)

        emu._uc.hook_add(UC_HOOK_CODE, inject, begin=AFTER_PREPARE, end=AFTER_PREPARE)

    def watch(self, cpu, access, address, size, value, data):
        self.writes.append(address)

    def on_submit(self, emu, bound):
        assert self.calls == 2 and not self.writes
        active = self.grade != "missing"
        assert bound == ((DST, DST+192) if active else self.planes)
        assert emu.read(DST-64, 64) == emu.read(DST+384, 64) == b"!"*64
        output = b"".join(emu.read(p, 192) for p in bound)
        if self.grade == "nonlinear":
            assert hashlib.sha256(output).hexdigest() == NONLINEAR
        else:
            assert output == self.source
        self.outputs.append(output)


@pytest.mark.parametrize("grade", ["identity", "nonlinear", "missing"])
@pytest.mark.parametrize("message,attempts", [(0x42181801,3), (0x42181803,1)])
def test_private_retry(stock, stage, grade, message, attempts):
    if not (ROOT/"outputs/phase3/camera-baseline/observer-v5-7909/JP5_01.BIN").exists():
        pytest.skip("Requires local JP5 color chart")
    from verify_photo_stage_qemu import sample
    fixture = Fixture(stage, grade, sample())
    run_co(stock, message, attempts, fixture)
    assert len(fixture.outputs) == attempts and len(set(fixture.outputs)) == 1
    assert not fixture.writes


@pytest.mark.parametrize("case", ["short", "wrap", "unaligned", "aliased", "planes", "empty",
                                   "odd", "mode", "stride", "src_short", "published", "ok"])
def test_stage_guards(stage, case):
    emu = UnicornHarness()
    entry = stage(emu, "identity")
    src = 0x34000000
    dst = {"unaligned": DST+2, "aliased":src, "wrap":0xffffffc0}.get(case, DST)
    emu.write(JOB, struct.pack("<6I", PARAM, dst, 384-(case=="short"),
                               192-(case=="src_short"), 192, int(case=="published")))
    emu.write(PARAM, bytes(184))
    emu.write(PARAM+0x18, struct.pack("<BxHH", 1+(case=="mode"), 24-(case=="odd"),
                                    0 if case=="empty" else 8))
    emu.write(PARAM+0x70, struct.pack("<4I", src, src+(128 if case=="planes" else 192),
                                     24, 24+(case=="stride")))
    emu.write(src, bytes(range(192))*2)
    emu.write(DST-64, b"!"*512)

    def snapshot():
        return emu.read(JOB,24), emu.read(PARAM,184), emu.read(src,384), emu.read(DST-64,512)

    initial = snapshot()
    assert emu.call_thumb(entry, (JOB,), max_insns=1_000_000).r0 == int(case=="ok")
    saved = snapshot()
    if case == "ok":
        assert saved[2] == initial[2] and saved[3] == b"!"*64+initial[2]+b"!"*64
        assert saved[1][0x70:0x78] == struct.pack("<II", DST, DST+192)
        assert emu.call_thumb(entry, (JOB,)).r0 == 0 and snapshot() == saved
    else:
        assert saved == initial


@pytest.mark.parametrize("width,height", [(160,120), (640,424)])
@pytest.mark.parametrize("grade", ["identity", "nonlinear", "missing"])
def test_preview_size(stage, grade, width, height, record_property):
    """Tile the measured JP5 pairs into synthetic planes. No thumbnail pixel claim."""
    if not (ROOT/"outputs/phase3/camera-baseline/observer-v5-7909/JP5_01.BIN").exists():
        pytest.skip("Requires local JP5 color chart")
    from verify_photo_stage_qemu import sample

    def tile(data, n):
        return b"".join((data[i:i+192]*((n+191)//192))[:n] for i in (0,192))

    def process(w, h):
        emu = UnicornHarness()
        entry = stage(emu, grade)
        src, dst = 0x34000800, 0x36000800
        n = w*h
        original = tile(sample(), n)
        pad = b"!"*64
        emu.write(src-64, pad+original+pad)
        emu.write(dst-64, pad+bytes(n*2)+pad)
        emu.write(JOB, struct.pack("<6I", PARAM, dst, n*2, n, n, 0))
        emu.write(PARAM, bytes(184))
        emu.write(PARAM+0x18, struct.pack("<BxHH", 1, w, h))
        emu.write(PARAM+0x70, struct.pack("<4I", src, src+n, w, w))
        active = grade != "missing"
        assert emu.call_thumb(entry, (JOB,), max_insns=512*n+10000).r0 == int(active)
        assert emu.read(src-64, 2*n+128) == pad+original+pad
        assert emu.read(dst-64, 64) == emu.read(dst+2*n, 64) == pad
        bound = dst if active else src
        assert emu.read(PARAM+0x70, 16) == struct.pack("<4I", bound, bound+n, w, w)
        if not active:
            assert emu.read(dst, n*2) == bytes(n*2)
        return emu.read(bound, n*2)

    reference = process(24,8)
    if grade == "nonlinear":
        assert hashlib.sha256(reference).hexdigest() == NONLINEAR
    else:
        assert reference == sample()
    result = process(width, height)
    assert result == tile(reference, width*height)
    original = tile(sample(), width*height)
    record_property("changed_bytes", sum(a != b for a,b in zip(result, original, strict=True)))
