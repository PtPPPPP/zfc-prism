"""Assisted QEMU cold boots. Inject MOVFS/frame events and FIFO timing, use guest FS_RAW."""
from hashlib import sha256
import json
import os
import struct
import tempfile
from unittest.mock import patch

from build_m13 import QEMU_TELEMETRY, RESIDENT_SHA
from build_m18 import OUT
from m18_sim import CLIP, HOLDER, REC, ROOT_IMU, START, movie, verify_movie
from verify_photo_table_qemu import (QEMU, Fat32Disk, INIT_SLEEP_PC, _create_mbr_fat32_image,
                                     display_session, wait_for_autonomous_load)
from zfc_prism.assembly import assemble, invoke
from zfc_prism.loader.card_loader import ZfcLoaderConfig
from zfc_prism.loader.gyro_rec import DEFAULT_I2C_BASE, compile_g1_kernel
from zfc_prism.loader.imu_embed import IMU_HOOK_SITE, FRAME_SITE, LIVE_FOCAL, FIRST_FRAME_COPY
from zfc_prism.loader.menu_layout import POOL_ALLOC
from zfc_prism.wlcp import LINK_BASE, relocate, unpack_wlcp

# Six-axis input actually read through the QEMU I2C device by the G1 sampler.
TRACE = [struct.pack(">6h", 0, 0, 16384, 131, -262, 655 + (524 if i >= 120 else 0))
         for i in range(200)]
FRAMES = 24


def write(remote, address, data):
    for i in range(0, len(data), 512):
        chunk = data[i:i+512]
        assert remote.command(f"M{address+i:x},{len(chunk):x}:" + chunk.hex()) == "OK"


def trace6(session, scratch):
    code, syms = compile_g1_kernel()
    cpu, box, ring = scratch, scratch+0x4000, scratch+0x5000
    assert len(code) < 0x3000
    driver = assemble(f"""
        push {{r4-r6,lr}}; mov r4,r0; mov r5,r1;
        {invoke(cpu + syms['gyro_rec_start'])}
        cmp r0,#1; bne done;
        sample: mov r0,r4; movs r1,#0; movs r2,#0; movs r3,#0;
        {invoke(cpu + syms['gyro_rec_sample'])}
        cmp r0,#1; bne done; subs r5,#1; bne sample;
        done: pop {{r4-r6,pc}};
    """, cpu+0x3000)
    write(session.remote, cpu, code)
    write(session.remote, cpu+0x3000, driver)
    write(session.remote, box, struct.pack("<III", DEFAULT_I2C_BASE, ring, len(TRACE)) + bytes(1524))
    rc = session.input(cpu+0x3000, [box, len(TRACE)])
    assert int(rc["registers"]["r0"], 16) == 1
    raw = session.remote.memory(ring, 20*len(TRACE))
    rows = [raw[i+8:i+20] for i in range(0, len(raw), 20)]
    assert rows == TRACE
    return rows


class Events:
    """Diagnostic RSP stops supply only missing device/task events. No guest ROM writes."""
    def __init__(self, session, scratch):
        self.s = session
        self.r = session.remote
        self.stack = scratch + 0x20000
        self.now, self.count = START, 0
        self.fifo = bytearray()
        self.sensor = {0x75: 0x42, 0x4C: 0x30, 0x4E: 2, 0x4F: 6, 0x16: 0, 0x5F: 0, 0x50: 0x6B}
        self.writes = {}

    def word(self, a, v):
        write(self.r, a, struct.pack("<I", v))

    def service(self, pc, args):
        a, b, c, d = args
        if pc == 0x1021911C:
            return 1
        if pc == 0x1046C9F4:
            self.word(REC, self.count)
        elif pc == 0x101D6708:
            write(self.r, a, struct.pack("<Q", self.now))
        elif pc == 0x101DCFAC:
            op, dev, tx, rx, nt, nr = struct.unpack("<BxHIIII", self.r.memory(b, 20))
            assert (op, dev) == (1, 0x68)
            buf = self.r.memory(tx, nt)
            reg = buf[0]
            if not nr:
                if reg == 0x4B:
                    self.fifo.clear()
                else:
                    self.sensor[reg] = buf[1]
            elif reg == 0x2E:
                write(self.r, rx, struct.pack(">H", len(self.fifo)))
            elif reg == 0x30:
                assert 0 < nr <= min(16, len(self.fifo))
                write(self.r, rx, self.fifo[:nr])
                del self.fifo[:nr]
            else:
                write(self.r, rx, bytes([self.sensor[reg]]))
        elif pc == 0x1011BD12:
            self.writes["latch"] = (a, b)
        elif pc == 0x1011D39C:
            self.writes["cmat"] = self.r.memory(b, 20)
        elif pc == 0x1011D63A:
            self.writes[b, c] = self.r.memory(d, 132)
        return 0

    def run(self, entry, end, services, args=(), r4=0):
        r = self.r
        saved = r.command("g")
        regs = list(struct.unpack("<17I", bytes.fromhex(saved)))
        regs[:len(args)] = args
        regs[4], regs[13], regs[14], regs[15] = r4, self.stack, end | 1, entry
        regs[16] |= 32
        points = (*services, end)
        for a in points:
            assert r.command(f"Z1,{a:x},2") == "OK"
        try:
            for _ in range(256):
                assert r.command("G"+struct.pack("<17I", *regs).hex()) == "OK"
                r.sock.settimeout(30)
                self.s.packet = r.command("c")
                thread = self.s.packet.split("thread:")[1].split(";")[0]
                assert r.command("Hg"+thread) == "OK"
                regs = list(struct.unpack("<17I", bytes.fromhex(r.command("g"))))
                pc = regs[15]
                assert pc in points and regs[13] % 8 == 0, (hex(pc), hex(regs[13]))
                if pc == end:
                    assert regs[13] == self.stack
                    assert r.command("G"+saved) == "OK"
                    return
                regs[0] = self.service(pc, regs[:4])
                regs[15] = regs[14] & ~1
            raise AssertionError("guest callback failed to return")
        finally:
            for a in points:
                r.command(f"z1,{a:x},2")

    def tick(self, imu):
        self.run(IMU_HOOK_SITE, 0x1021984C,
                 (0x1021911C, 0x101D6708, 0x101DCF30, 0x101DCF72, 0x101DCFAC),
                 [imu+32], ROOT_IMU)
        self.now += 10000


def record(session, scratch, rows):
    ev = Events(session, scratch)
    movfs, imu, cfg = scratch+0x8000, scratch+0x9000, scratch+0xa000
    meta, frame = scratch+0xb000, scratch+0xf000
    write(ev.r, movfs, bytes(0x8000))
    for a, v in [(HOLDER, movfs), (ROOT_IMU, 0), (ROOT_IMU+4, imu), (ROOT_IMU+44, 1),
                 (cfg+32, 50), (imu+0x1A8, cfg), (frame+0x144, meta), (meta, 1),
                 (LIVE_FOCAL, 160), (movfs, 1), (movfs+4, 1)]:
        ev.word(a, v)
    write(ev.r, movfs+0x4dc, (CLIP+".~OV\0").encode())
    session.run_to(0x100531bc)
    ev.tick(imu)
    ev.tick(imu)
    assert ev.sensor[0x4F] == 0x47 and ev.sensor[0x16] == 0x40
    start = ev.now
    for i in range(0, len(rows), 2):
        if ev.count < FRAMES and ev.now-start >= ev.count*1001000//30:
            stamp = struct.pack("<Q", start+ev.count*1001000//30)
            write(ev.r, meta+0x1758, stamp)
            if not ev.count:
                write(ev.r, FIRST_FRAME_COPY+0x1758, stamp)
            ev.count += 1
            ev.run(FRAME_SITE, 0x1015D426, (0x1046C9F4,), r4=frame)
        write(ev.r, imu+0x22, rows[i][:6])
        for row in rows[i:i+2]:
            ev.fifo.extend(b"\x20"+row[6:]+b"\0")
        ev.tick(imu)
        assert not ev.fifo
    assert ev.count == FRAMES
    # Emulate MOVFS close. Its stock rename uses the raw two-path service.
    ev.word(movfs, 0)
    write(ev.r, scratch, (CLIP+".~OV\0").encode())
    write(ev.r, scratch+64, (CLIP+".MOV\0").encode())
    result = session.input(0x102C6534, [scratch, scratch+64])
    assert int(result["registers"]["r0"], 16) == 0, result
    session.run_to(0x100531bc)
    ev.tick(imu)
    assert ev.sensor[0x4F] == 6 and ev.sensor[0x16] == 0
    assert ev.r.memory(cfg+32, 4) == struct.pack("<I", 50)


def video(session, scratch, base, info):
    ev = Events(session, scratch)
    box = base + info["fx"]["np3_box"]
    hook = base + info["fx"]["np3_mipu_hook"]
    desc, handle, matrix, table, curve = [scratch+i*512 for i in range(5)]
    write(ev.r, scratch, bytes(5*512))
    stock = struct.pack("<10h", 1024, 0, 0, 0, 1024, 0, 0, 0, 1024, 7)
    linear = struct.pack("<66H", *range(0, 4096, 64), 4095, 4095)
    write(ev.r, matrix, stock)
    write(ev.r, curve, linear)
    ev.word(desc+0x54, matrix)
    ev.word(desc+0x64, table)
    for i in range(6):
        ev.word(table+4*i, curve)
    yf = (OUT / "np3/V04.YF4").read_bytes()
    write(ev.r, box+40, yf[96:504]+yf[512:952])
    session.run_to(0x100531bc)
    for gen, active in enumerate((1, 0), 1):
        ev.word(box+8, active)
        ev.word(box+16, gen)
        ev.word(box+36, active)
        ev.writes.clear()
        ev.run(hook, 0x100200AC, (0x1011BD12, 0x1011D39C, 0x1011D63A), [box, handle, desc, 0x100C9C9F])
        assert ev.writes["latch"] == (handle, 0)
        assert ev.writes["cmat"] == (yf[104:122]+stock[18:] if active else stock)
        for i in range(6):
            assert ev.writes[i%2, i//2] == (yf[520:650]+linear[-2:] if active else linear)


def scenario(out, combo):
    info = json.loads((out / "static.json").read_text())
    blob = (out / "WL.PAT").read_bytes()
    assert sha256(blob).hexdigest() == info["sha256"]
    work = QEMU / ".local"
    with tempfile.TemporaryDirectory(prefix="m18-", dir=work) as tmp:
        from pathlib import Path
        directory = Path(tmp)
        disk = directory / "guest.img"
        _create_mbr_fat32_image(disk, "ZFC", "WL.PAT", blob)
        original = movie(FRAMES)
        Fat32Disk(disk).mkdir_and_write("DCIM", "DSC_0001.~OV", original)
        trace = directory / "trace.bin"
        trace.write_bytes(b"".join(TRACE))
        with patch.dict(os.environ, ZFC_ICM42605_TRACE6=str(trace), ZFC_ICM42605_BUS="1"):
            os.environ.pop("ZFC_ICM42605_TRACE", None)
            s = display_session.Session(directory.name+"/boot", firmware_image=QEMU_TELEMETRY,
                    sd_image=disk, sd_snapshot=False, fresh=True,
                    device_env={"Z30_PATCHED_EG_SHA256": RESIDENT_SHA,
                                "Z30_SD_CMD12_TRAN_STATE_RESPONSE": "1"})
        try:
            s.run_to(INIT_SLEEP_PC, seconds=90)
            _, base = wait_for_autonomous_load(s, ZfcLoaderConfig(), label="m18", max_polls=80)
            state = base+info["offsets"]["state"]
            assert s.remote.memory(state, 4) == b"\1\0\0\0"
            card = unpack_wlcp(blob)
            for e in card.edits:
                if e.address in (IMU_HOOK_SITE, FRAME_SITE):
                    assert s.remote.memory(e.address, 10) == relocate(e.replacement, e.relocs, base-LINK_BASE)
            alloc = s.input(POOL_ALLOC, [0x20100, 0])
            scratch = (int(alloc["registers"]["r0"], 16)+63) & ~63
            assert 0xc0000000 <= scratch < 0xe0000000
            rows = trace6(s, scratch)
            record(s, scratch, rows)
            if combo:
                video(s, scratch, base, info)
        finally:
            s.close()
            log = (s.out/"devices.log").read_text(errors="replace")
            (out/"devices.log").write_text(log)
        fs = Fat32Disk(disk)
        assert fs.read_file("ZFC", "WL.PAT") == blob
        assert fs.read_file("ZFC", "WL.LOG").startswith(b"S=01\r\n")
        tmp_data = fs.read_file("DCIM", "DSC_0001.~GY")
        result = fs.read_file("DCIM", "DSC_0001.MOV")
        assert result and tmp_data is None, (len(result or b""), len(tmp_data or b""))
        path = out/"qemu.MOV"
        path.write_bytes(result)
        _, frames, samples = verify_movie(path, original, FRAMES)
        assert samples[0].gyroscope_z == 0 and samples[-1].gyroscope_z == 8
        unmodeled, rejected = log.count("Z30_LAB_UNMODELED"), log.count("Z30_COPY_REJECT")
        assert unmodeled == rejected == 0, (unmodeled, rejected)
        return dict(sha256=info["sha256"], bytes=len(blob), wl_log="S=01", frames=len(frames),
                    imu_samples=len(samples), temp_deleted=True, mipu_inject_restore=combo,
                    unmodeled=unmodeled, copy_reject=rejected, camera_verified=False)


if __name__ == "__main__":
    assert sha256(QEMU_TELEMETRY.read_bytes()).hexdigest() == RESIDENT_SHA
    cases = [scenario(OUT, False), scenario(OUT/"with-fn-lut", True)]
    report = dict(**cases[0], passed=True, scenarios=cases, input="synthetic TRACE6, injected MOVFS, "
                  "clock, FIFO bridge, frame events and LV descriptors; guest FS_RAW")
    (OUT/"qemu.json").write_text(json.dumps(report, indent=2)+"\n")
    print(report)
