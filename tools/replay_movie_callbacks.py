"""Observe stock C 1.81 MP4 sample accounting in Unicorn, with isolated file I/O."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess

from unicorn import UC_HOOK_CODE, UC_PROT_EXEC, UC_PROT_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

from check_movie_trace import movie_reference
from zfc_prism.platform.zfc_181 import BASE, STOCK_EG_SHA256
from zfc_prism.verify.unicorn_emu import UnicornHarness

ROOT = Path(__file__).resolve().parents[1]
STOCK = ROOT.parent / "zfc-qemu/.local/firmware/eg1985_018100.bi"
SINGLE = 0x102DF20C
BATCH = 0x102FECA0
SAMPLE = 0x10449D06
HEADER = 0x102EC938
FILE_WRITE = 0x102E9140
# All muxer tables and the file-service handle are fixtures private to Unicorn.
CTX = 0x30000000
DESC = CTX + 0x1000
SIZES = DESC + 0x1000
FLAGS = SIZES + 0x1000
TABLES = FLAGS + 0x1000
PAYLOAD = 0x40000000


def load_packets(movie, reference):
    info = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-f", "mov",
        "-select_streams", "V:0", "-show_packets", "-show_entries",
        "packet=pts,dts,size,pos,duration,flags", "-of", "json", "-i", str(movie)]))
    packets = [{k: int(p[k]) for k in ("pts", "dts", "size", "pos", "duration")} |
               {"key": "K" in p["flags"]} for p in info["packets"]]
    if ([p["pts"] for p in packets] != reference["frame_pts"] or
            any(p["pts"] != p["dts"] for p in packets)):
        raise ValueError("This replay requires one decode-order packet per displayed frame, without reordering")
    if any(p["pos"] < 0 or p["size"] <= 0 or p["duration"] <= 0 for p in packets):
        raise ValueError("Missing packet extent or duration")
    return packets


def replay(rom, movie, packets, *, single=False, batch_limit=8, reject=False):
    """Run the outer submit routine. The observers below only read guest state."""
    emu = UnicornHarness()
    uc = emu._uc
    emu.write(BASE, rom)
    uc.mem_protect(BASE, (len(rom) + 4095) & ~4095, UC_PROT_EXEC | UC_PROT_READ)
    stride = (8 * len(packets) + 4095) & ~4095
    emu.map_region(CTX, TABLES - CTX + 4 * stride)
    batch_limit = 1 if single else batch_limit
    if not 1 <= batch_limit <= (FLAGS - SIZES) // 4:
        raise ValueError("Batch descriptors exceed the fixture size table")
    # Duration changes may split a batch at any packet.
    max_batch = batch_limit * max(p["size"] for p in packets)
    emu.map_region(PAYLOAD, max_batch)

    def word(offset, value):
        emu.write(CTX + offset, struct.pack("<I", value))

    for j, offset in enumerate((0x204, 0x230, 0x26c, 0x280)):
        word(offset, TABLES + j * stride)
    capacity = 0 if reject else sum(p["size"] + 64 for p in packets) + 65536
    emu.write(CTX + 0x418, struct.pack("<Q", capacity))
    emu.write(CTX + 0x4b8, struct.pack("<Q", capacity))
    word(0x444, len(packets) + 1)
    events = []
    header_hits = []
    sink = hashlib.sha256()
    expected_data = hashlib.sha256()
    writes = []
    batch_number = 0

    def on_sample(cpu, address, size, user):
        # The sample counter belongs to the muxer. It has not been incremented at entry.
        prior, = struct.unpack("<I", cpu.mem_read(CTX + 0x464, 4))
        events.append(dict(batch=batch_number, index=prior + 1, size=cpu.reg_read(UC_ARM_REG_R1),
                           duration=cpu.reg_read(UC_ARM_REG_R2), caller_return=hex(cpu.reg_read(UC_ARM_REG_LR) & ~1)))

    def file_backend(cpu, address, size, user):
        start, length = cpu.reg_read(UC_ARM_REG_R1), cpu.reg_read(UC_ARM_REG_R2)
        if start != PAYLOAD or not 0 < length <= max_batch:
            raise ValueError("Unexpected stock file-service request")
        sink.update(cpu.mem_read(start, length))
        writes.append(length)
        cpu.reg_write(UC_ARM_REG_R0, 1)  # Native file service success, confined to this fixture.
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, on_sample, begin=SAMPLE, end=SAMPLE)
    uc.hook_add(UC_HOOK_CODE, lambda *args: header_hits.append(batch_number), begin=HEADER, end=HEADER)
    uc.hook_add(UC_HOOK_CODE, file_backend, begin=FILE_WRITE, end=FILE_WRITE)
    groups = []
    with movie.open("rb") as src:
        i = 0
        while i < len(packets):
            group = []
            for p in packets[i:i + batch_limit]:
                if group and p["duration"] != group[0]["duration"]:
                    break
                group.append(p)
            data = bytearray()
            for p in group:
                src.seek(p["pos"])
                payload = src.read(p["size"])
                if len(payload) != p["size"]:
                    raise ValueError("Truncated video sample")
                data.extend(payload)
            emu.write(PAYLOAD, bytes(data))
            expected_data.update(data)
            word(0x448, group[0]["duration"])
            if single:
                p = group[0]
                emu.write(DESC, struct.pack("<6I", PAYLOAD, p["size"], 1, int(p["key"]), 0, 0))
            else:
                emu.write(SIZES, b"".join(struct.pack("<I", p["size"]) for p in group))
                emu.write(FLAGS, bytes(p["key"] for p in group))
                emu.write(DESC, struct.pack("<4I", PAYLOAD, SIZES, FLAGS, len(group)))
            batch_number += 1
            call = emu.call_thumb(SINGLE if single else BATCH, (CTX, DESC))
            groups.append(len(group))
            i += len(group)
            if reject:
                assert call.r0 == 1 and not events and not writes
                break
            assert call.r0 == 0 and writes[-1] == len(data)
    if not reject:
        assert len(events) == len(packets) and len(writes) == len(groups)
        assert sink.digest() == expected_data.digest()
        for index, (event, packet) in enumerate(zip(events, packets, strict=True), 1):
            assert (event["index"], event["size"], event["duration"]) == (index, packet["size"], packet["duration"])
            event["reference_pts"] = packet["pts"]
        # Independent output of the native bookkeeping code in MP4 big-endian format.
        count, = struct.unpack(">I", emu.read(CTX + 0x22c, 4))
        uniform, = struct.unpack(">I", emu.read(CTX + 0x228, 4))
        sizes = [uniform] * count if uniform else [v for v, in struct.iter_unpack(">I", emu.read(TABLES + stride, 4 * count))]
        assert sizes == [p["size"] for p in packets]
    assert not header_hits
    return dict(submission="single" if single else "batch", submitted_batch_sizes=groups,
                sample_hits=len(events), old_mux_entry_hits=len(header_hits), file_writes=len(writes),
                payload_sha256=sink.hexdigest(), events=events)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("movie", type=Path)
    args = parser.parse_args()
    reference = movie_reference(args.movie)
    packets = load_packets(args.movie, reference)
    rom = STOCK.read_bytes()
    assert hashlib.sha256(rom).hexdigest() == STOCK_EG_SHA256
    cases = {name: replay(rom, args.movie, packets, **options)
             for name, options in (("single", {"single": True}), ("batch", {}),
                                   ("capacity_rejection", {"reject": True}))}
    print(json.dumps(dict(source="Unicorn stock sample submission replay", stock_sha256=STOCK_EG_SHA256,
                          movie_sha256=reference["movie_sha256"], time_base=reference["time_base"],
                          frame_count=len(packets), native_record_session_observed=False,
                          sensor_or_callback_clock_observed=False, cases=cases), indent=2))


if __name__ == "__main__":
    main()
