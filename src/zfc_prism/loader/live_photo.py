# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""Nikon Z fc C 1.81 Live Photo loader, compiler, and WLCP v2 hooks.

Relocated from wonder-lantern-z30 src/z30_extensions/features/research/live_photo.py
(MIT). Every hook executes stock C 1.81 instructions unless armed by an active session.
Profile 3's ID34 (36 MiB) is NOT in static table 0x116872B4; it is dynamically carved
from Pool 16 (0xD4E00000..0xE55E8000) by 0x1013F740 on P3 entry (total 0x7C00000 B:
ID34 36 MiB + ID30 88 MiB, lease handle at 0xC18C7FD0).
"""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

from ..assembly import assemble, constant, disassemble, invoke, jump
from ..platform.fonts import hans_codepoints, missing_hans_glyphs
from . import imu_embed as imu

LABELS = (
    ("Live Photo", "实况照片"),
    ("Off", "关闭"),
    ("Probe", "仅测试"),
    ("On", "开启"),
    ("Restart", "重启相机"),
)

# Pairs 319..325, then 327..343 for lp_status() 6..14 (LP_R_NO_FRAMES
# through LP_R_WRITE). Success leaves the live mode visible for the next shot.
STATUS_LABELS = (
    ("Pre-release on", "预拍已开启"),
    ("Live Photo on", "实况已开启"),
    ("Busy", "处理中"),
    ("Probe OK", "测试完成"),
    ("No frames", "取景失败"),
    ("Not ready", "相机未就绪"),
    ("No memory", "内存不足"),
    ("Mode error", "切换失败"),
    ("Encoder error", "编码失败"),
    ("Hold longer", "半按时间过短"),
    ("No JPEG", "没有照片"),
    ("Clip error", "合成失败"),
    ("Write error", "写入失败"),
)

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "src/media/live_photo.c"
HEADER = ROOT / "src/media/live_photo.h"
TOOLCHAIN_DIR = ROOT.parent / "zfc-qemu/.local/photo-toolchain/usr/bin"

STATE_SIZE = 24576
CODE_LIMIT = 16384
WIDTH, HEIGHT, STOP_MS = 1632, 1088, 500
PROBE_PATH = b"A:\\WL_LIVE.YUV\0"
CFG_PATH = b"A:\\ZFC\\LPV.BIN\0"
LOG_PATH = b"A:\\ZFC\\LPLOG.BIN\0"
CFG_MAGIC = 0x3150564C  # "LVP1"

# Verified C 1.81 hook addresses.
GATE = 0x100994CC
COL1 = 0x1009AE44
COL2 = 0x1009AFAA
COL3 = 0x1009EBC0
FRAME = 0x10144D0C
ENCODER = 0x102C759E
TIMER = 0x102C77C8
QUEUE = 0x100EDC2C
LEAVE = 0x100A6F10

SITES = {
    GATE: "d5f84401ac30fff7f5fe",
    COL1: "90f8d4104846fff719fe",
    COL2: "90f8d4104846fff766fd",
    COL3: "90f8d420d4f8480147f05afd",
    FRAME: "adf8108040f23840adf81200",
    ENCODER: "40f2807e40f2384303e0",
    TIMER: "404840f6b83146f71bf9",
    QUEUE: "70b5002914d000240be0",
    LEAVE: "e74821466a69401c9047",
}

WINDOWS = {
    0x100994CC: (0x18, "d16e46996e3b564192c7da72555b0e153cc5b4f5900d6765e8d156cd21f90c35"),  # GATE
    0x100992C0: (0x0E, "5aac947e6037fc6a1e12b6ba90360b075f2a7d86f233c1e80d1d4f4e388361de"),  # GATE_FN
    0x1009AE44: (0x10, "f12638172a5f8e851332edac8f1aaa1ac57598f7712240fa15f5bbe51117a72d"),  # COL1
    0x1009AFAA: (0x10, "5f1f39d47e0854d14d99d4ed39fb9387b72e0b24112611912c37b03b2631808a"),  # COL2
    0x1009EBC0: (0x10, "c4c0c6cd3d6d7137348983fb1671792cf0d88846998b785443f10ee6e00d33ed"),  # COL3
    0x100EDC2C: (0x32, "54398ab7e6179cff14bebc5e30266900d6e0745bb3cd063237b0d590511d0db6"),  # QUEUE
    0x100A6F10: (0x18, "4817683e214c9719a4fc70afe8ed9197bd879107f966c0eea11d0416a03a33c7"),  # LEAVE
    0x10144CAC: (0x74, "b87ae255c401a38a6e28554f4fcfaf4cb6c5b801810beae6954633ecc1d1f694"),  # FRAME_FN
    0x1013FC92: (0xA6, "873c7c1a54c23bb81c76031f6907b97343558d9e108f4fe15588fdedc116e3da"),  # POOL_SWITCH
    0x1013F740: (0xD0, "3991a84968c0a95c1359edff2cd322cde153b89afd643a19947005047a02f8c2"),  # P3_DYN_ALLOC
    0x10140190: (0x52, "0fa1ae899be18e5028c089ffced5bf7d364509efb0c4161b70f850aa211eddd8"),  # P3_DYN_FREE
    0x10140356: (0x6C, "403bd45b8d734cee93e90613e0d1dee60a28c0176b861cae948335bf8a31a60e"),  # P3_CHECK
    0x101403C2: (0x20, "c4677ce4f134d783b91c6dda3596e663524a110135b13f5cb9581ea99b686be7"),  # P3_COMMIT
    0x10150EDA: (0x42, "50ab5158b5c560d800a34afc78f752ace67371a95955cf724cb1e287ea4e0b4d"),  # P3_INIT_REQ
    0x101519D6: (0x40, "6847be7ebf49e578548fc65e576f6c3c2ceb6297ee1c872bd28e8b1d6a6a1c19"),  # CAPSVC_PUSH
    0x10162FC8: (0x6E, "e68282cfec316fa1d1f46f9d2d771b3b92cf9ae921a5f27bdd39cd71c764ce32"),  # P3_LEAVE
    0x101E072E: (0x50, "9294824707fa47956e6c74c8495718c5a7433be0ed10c22f465da173cc6f08be"),  # DMA_COPY
    0x101F2CEC: (0x06, "2485981d440eb4d8e275c5efb6dba40ac6ce33da8b7e8d4ce9606e2c5c3d0338"),  # KEYS_PTR
    0x102C756E: (0x42, "93dd6105727e5cb2c4248f78748d03cced8d7d44be0ea34443dcd05e40522864"),  # ENCODER_CTOR
    0x102C77C2: (0x16, "50465fe026c2b9c12a7aaaa846dd3f21463b2aedee7d4de1485c1d80d34f4de7"),  # TIMER_HOOK
    0x102BA478: (0x20, "b41b7c70518a9f3b62e440254e85bda55dca1453a4ea73452254c73d7cf23707"),  # ENC_WRAPPERS
    0x102C6CAA: (0x120, "c73c97361c5c3ef96cd53858fc05f38eebc77f1146d8455b5a26e66453685f18"), # ENC_CORE
    0x10514E58: (0x86, "79369cd8e681e4c7e41b7378d61ed1e6500639ddbd9321ccec219697b925ae1c"),  # CODEC_CLK
    0x102C63D4: (0xEE, "1ca25d5fc17edd94a99dd8c6f44d3817379aaec18bfe9625cf9f7bbc49ac2d73"),  # FILE_IO
    0x10337270: (0x28, "f265322c615c8fc7a0ab8d8205328d421813a4c224573a08987c424b63fbcf0f"),  # FILE_DELETE
    0x1045A182: (0x26, "aa26ba2f9c123bcba161e9f503a60c10e28bfd71d39f90ebae872e124b7dc9cf"),  # DCF_PATH
    0x102EF9BE: (0x06, "a19073e382c69c83cb0e7fd0877d7918643532e903f912c1bfc54427ee9bf457"),  # UI_PHASE
    0x1030E21C: (0x0A, "97afef5d570fda8d3a9b71624cc35883f28836942879e4373271a43a535668cb"),  # VIEW_KIND
    0x1004BA14: (0x14, "514935ec86706f8fef60898139bdc718dbfc793386439b463ad41ee8d19f4e59"),  # TK_GET_OTM
    0x116872B4: (0x140, "4b42d915114537ef06916b0d303eeaab349dbe848e38b6bbd1809b992187032b"), # P3_TABLE
}

EXPORTS = (
    "lp_init", "lp_frames", "lp_photo", "lp_encoder", "lp_closure",
    "lp_merge", "lp_tick", "lp_select", "lp_status", "lp_busy", "lp_icon", "lp_osd", "lp_export",
)
FIELDS = (
    "callback", "probe_path", "cfg_path", "pre_mode_ptr", "log_path", "cfg",
    "magic", "mode", "installed", "step", "result", "hold", "owned", "sessions", "saved", "fps10",
    "gen", "p3_done", "p3_running", "p3_rc",
    "armed", "watch", "photo_id", "other_id", "square", "stopping",
    "wr", "ring", "pub", "id1d", "id2e", "id34", "rd", "first",
    "returned", "stopped", "error", "batches", "au_count", "au", "src",
    "fed", "real", "stage", "last", "copy_errors", "rate",
    "clip_raw", "clip", "clip_lo", "clip_first", "clip_count", "clip_head",
    "trace_head", "trace", "view_ptr", "view_export_fn",
)
FLAGS = [
    "-mcpu=cortex-a7", "-mthumb", "-mfloat-abi=soft", "-Os",
    "-ffreestanding", "-fno-strict-aliasing", "-fno-jump-tables",
    "-fno-tree-switch-conversion", "-ffunction-sections", "-fno-builtin",
    "-fpie", "-fvisibility=hidden", "-nostdlib", "-Wall", "-Wextra", "-Werror",
]
# Google Motion Photo + OPPO OLivePhoto XMP template (same as wonder-lantern-z30, MIT).
XMP = (
    "http://ns.adobe.com/xap/1.0/\0<x:xmpmeta xmlns:x='adobe:ns:meta/'>"
    "<rdf:RDF xmlns:rdf='http://www.w3.org/1999/02/22-rdf-syntax-ns#'><rdf:Description rdf:about=''"
    " xmlns:GCamera='http://ns.google.com/photos/1.0/camera/'"
    " xmlns:OpCamera='http://ns.oplus.com/photos/1.0/camera/'"
    " xmlns:Container='http://ns.google.com/photos/1.0/container/'"
    " xmlns:Item='http://ns.google.com/photos/1.0/container/item/'"
    " GCamera:MotionPhoto='1' GCamera:MotionPhotoVersion='1' GCamera:MotionPhotoPresentationTimestampUs='",
    "' OpCamera:MotionPhotoPrimaryPresentationTimestampUs='",
    "' OpCamera:MotionPhotoOwner='oplus' OpCamera:OLivePhotoVersion='2' OpCamera:VideoLength='",
    "'><Container:Directory><rdf:Seq><rdf:li rdf:parseType='Resource'><Container:Item Item:Semantic='Primary'"
    " Item:Mime='image/jpeg' Item:Padding='24'/></rdf:li><rdf:li rdf:parseType='Resource'><Container:Item"
    " Item:Semantic='MotionPhoto' Item:Mime='video/mp4' Item:Length='",
    "' Item:Padding='0'/></rdf:li></rdf:Seq></Container:Directory></rdf:Description></rdf:RDF></x:xmpmeta>",
)


def _find_tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    local = TOOLCHAIN_DIR / name
    if local.exists():
        return str(local)
    raise FileNotFoundError(f"Missing required ARM toolchain binary: {name}")


def revision() -> str:
    data = (
        SOURCE.read_bytes().replace(b"\r\n", b"\n")
        + HEADER.read_bytes().replace(b"\r\n", b"\n")
        + repr(FLAGS).encode()
    )
    return sha256(data).hexdigest()


def check(stock: bytes) -> None:
    base = 0x10020000
    for start, (length, digest) in WINDOWS.items():
        off = start - base
        if sha256(stock[off:off + length]).hexdigest() != digest:
            raise ValueError(f"C 1.81 window changed at {start:#x}")
    for site, expected_hex in SITES.items():
        raw = bytes.fromhex(expected_hex)
        off = site - base
        if stock[off:off + len(raw)] != raw:
            raise ValueError(f"C 1.81 hook site mismatch at {site:#x}")
    miss = missing_hans_glyphs("".join(zh for _, zh in LABELS), hans_codepoints(stock))
    if miss:
        raise ValueError(f"Missing HANS_FONT=2 glyphs in Live Photo labels: {miss}")


def compile_kernel(out: Path | None = None) -> dict:
    gcc = _find_tool("arm-none-eabi-gcc")
    objcopy = _find_tool("arm-none-eabi-objcopy")
    objdump = _find_tool("arm-none-eabi-objdump")
    nm = _find_tool("arm-none-eabi-nm")
    readelf = _find_tool("arm-none-eabi-readelf")

    def run_text(cmd):
        return subprocess.check_output(cmd, text=True)

    versions = []
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        for base in (0x10000, 0x31234000):
            elf = work / "lp.elf"
            raw = work / "lp.text"
            subprocess.run([
                gcc, *FLAGS,
                "-Wl,--gc-sections,--build-id=none",
                f"-Wl,-Ttext={base:#x},-e," + ",-u,".join(EXPORTS),
                str(SOURCE), "-lgcc", "-o", str(elf),
            ], check=True)
            for line in run_text([objdump, "-h", str(elf)]).splitlines():
                parts = line.split()
                if len(parts) > 2 and parts[1].startswith((".rodata", ".data", ".bss", ".got")):
                    if int(parts[2], 16) != 0:
                        raise ValueError(f"Forbidden section {parts[1]} size {parts[2]}")
            listing = run_text([objdump, "-d", str(elf)])
            bad = re.search(r"\t(v\w+|bic\S*\s+sp,|\w+\s+p1[01],)", listing)
            if bad:
                raise ValueError(f"Forbidden instruction in objdump: {bad.group(0)}")
            subprocess.run([objcopy, "-j", ".text", "-O", "binary", str(elf), str(raw)], check=True)
            code = raw.read_bytes()
            symbols = {
                name: int(addr, 16) - base
                for addr, name in re.findall(r"^([0-9a-f]+) T (lp_\w+)$", run_text([nm, str(elf)]), re.M)
            }
            marks = sorted(
                (int(row[1], 16) - base, row[7][1])
                for row in map(str.split, run_text([readelf, "-sW", str(elf)]).splitlines())
                if len(row) >= 8 and row[6] == "1" and row[7].startswith(("$a", "$t", "$d"))
            )
            if not marks or marks[0] != (0, "t"):
                raise ValueError(f"Unexpected ELF mapping symbols: {marks[:4]}")
            marks.append((len(code), "d"))
            count = sum(
                imu.audit(disassemble(code[a:b], base + a, thumb=(mode == "t")))
                for (a, mode), (b, _) in zip(marks, marks[1:])
                if mode != "d"
            )
            versions.append((code, symbols, count))

        if versions[0][0] != versions[1][0]:
            raise ValueError("Live Photo kernel .text is not position independent")
        code, symbols, count = versions[0]
        if set(EXPORTS) - set(symbols) or len(code) > CODE_LIMIT:
            raise ValueError(f"Unexpected Live Photo build: {len(code)} B, {sorted(symbols)}")

        probe = work / "offsets.c"
        probe.write_text(
            f'#include "{HEADER.as_posix()}"\n'
            + "".join(f"char field_{name}[offsetof(struct live,{name})+1];\n" for name in FIELDS),
            encoding="utf-8",
        )
        obj = work / "offsets.o"
        subprocess.run([gcc, *FLAGS, "-c", str(probe), "-o", str(obj)], check=True)
        fields = {}
        for line in run_text([nm, "-S", str(obj)]).splitlines():
            part = line.split()
            if len(part) == 4 and part[3].startswith("field_"):
                fields[part[3][6:]] = int(part[1], 16) - 1
        if set(fields) != set(FIELDS):
            raise ValueError(f"Missing struct live fields: {set(FIELDS) - set(fields)}")
        if fields["cfg"] != 64:
            raise ValueError(f"DMA cfg offset mismatch: {fields['cfg']} != 64")

    return dict(
        code=code,
        functions={k: symbols[k] for k in EXPORTS},
        fields=fields,
        instructions=count,
        revision=revision(),
    )


def install(plan, compiled: dict, *, alone: bool = True, pre_mode_ptr: int = 0, defer_boot: bool = False):
    """Install Live Photo code, 64B-aligned state, boot hook, and C 1.81 hooks."""
    text = compiled["code"]
    code = plan.alloc(bytes.fromhex(text) if isinstance(text, str) else text, name="lp_kernel")
    f = {name: code + offset for name, offset in compiled["functions"].items()}
    plan.alloc(bytes(-plan.address % 64))
    state = plan.alloc(bytes(STATE_SIZE), name="lp_state")
    fields = compiled["fields"]

    def stub(name: str, asm: str) -> int:
        raw = assemble(asm, plan.address)
        imu.audit(disassemble(raw, plan.address))
        return plan.alloc(raw, is_code=True, name="lp_" + name)

    state_in = constant("r0", state)
    probe_path = plan.alloc(PROBE_PATH, name="lp_probe_path")
    cfg_path = plan.alloc(CFG_PATH, name="lp_cfg_path")
    log_path = plan.alloc(LOG_PATH, name="lp_log_path")
    callback = stub("callback", f"""
        mov r2,r1; mov r1,r0; {state_in}
        {constant('r12', f['lp_encoder'] | 1)} bx r12;
    """)
    parts = []
    for chunk in XMP:
        raw = chunk.encode("ascii")
        parts += [plan.alloc(raw), len(raw)]
    # 64-byte header at offset 0: 16 words total.
    plan.put(
        state,
        struct.pack("<16I", callback | 1, probe_path, cfg_path, pre_mode_ptr, *parts, 0, log_path),
    )

    boot = stub("boot", f"""
        push {{r4,lr}}; {state_in} {constant('r1', cfg_path)}
        {constant('r2', pre_mode_ptr)} {invoke(f['lp_init'])}
        pop {{r4,pc}};
    """)
    if not defer_boot:
        plan.on_load(boot)

    armed = f"{constant('r12', state + fields['armed'])} ldr.w r12,[r12]; cmp.w r12,#0;"

    def hook(site: int, name: str, asm: str) -> None:
        raw = bytes.fromhex(SITES[site])
        dest = stub(name, asm)
        patch = jump(site, dest, len(raw))
        imu.audit(disassemble(patch[:-4], site))
        plan.edit(site, patch, "lp_" + name, expected=raw, is_code=True)

    # 1. GATE (0x100994CC, 10 B): force 1080p source enable while armed.
    hook(GATE, "gate", f"""
        {armed} beq stock;
        movs r0,#1; b done;
    stock:
        ldr.w r0,[r5,#0x144]; adds r0,#0xac; {invoke(0x100992C0)}
    done:
        {constant('r12', (GATE + 10) | 1)} bx r12;
    """)

    # 2-4. COLUMNS (NOTE: C 1.81 COL1/COL2 use r9 (sb), NOT Z30's r10!).
    for site, name, load, reg, rest, call in (
        (COL1, "col1", "ldrb.w r1,[r0,#0xd4]", "r1", "mov r0,r9", 0x1009AA80),
        (COL2, "col2", "ldrb.w r1,[r0,#0xd4]", "r1", "mov r0,r9", 0x1009AA80),
        (COL3, "col3", "ldrb.w r2,[r0,#0xd4]", "r2", "ldr.w r0,[r4,#0x148]", 0x100E6680),
    ):
        size = len(bytes.fromhex(SITES[site]))
        hook(site, name, f"""
            {load}; {armed} it ne; movne {reg},#4; {rest};
            {constant('lr', (site + size) | 1)} {constant('r12', call | 1)} bx r12;
        """)

    # 5. FRAME (0x10144D0C, 12 B): switch 1920x1080 descriptor to 1632x1088 when armed.
    hook(FRAME, "frame", f"""
        strh.w r8,[sp,#0x10]; movw r0,#1080; {armed} beq done;
        movw r0,#{WIDTH}; strh.w r0,[sp,#0x10]; movw r0,#{HEIGHT};
    done:
        strh.w r0,[sp,#0x12]; {constant('r12', (FRAME + 12) | 1)} bx r12;
    """)

    # 6. ENCODER (0x102C759E, 10 B): switch 1080p H.264 ctor dims to 1632x1088 when square.
    hook(ENCODER, "encoder", f"""
        movw lr,#1920; movw r3,#1080;
        {constant('r6', state + fields['square'])} ldr r6,[r6];
        cbz r6,done; movw lr,#{WIDTH}; movw r3,#{HEIGHT};
    done:
        {constant('r12', 0x102C75B0 | 1)} bx r12;
    """)

    # 7. TIMER (0x102C77C8, 10 B): shorten stop timer 3000 -> 500 ms when stopping.
    hook(TIMER, "timer", f"""
        {constant('r0', state + fields['stopping'])} ldr r0,[r0];
        movw r1,#3000; cbz r0,start; movw r1,#{STOP_MS};
    start:
        {constant('r0', 0xC1D6F704)} {constant('lr', (TIMER + 10) | 1)}
        {constant('r12', 0x1020DA08 | 1)} bx r12;
    """)

    # 8. QUEUE (0x100EDC2C, 10 B): observe completed 1080p slots.
    hook(QUEUE, "queue", f"""
        push {{r0-r6,lr}}; mov r3,r2; mov r2,r1; mov r1,r0; {state_in}
        {invoke(f['lp_frames'])}
        pop {{r0-r3}}; cmp r1,#0; beq none;
        movs r4,#0; {constant('r12', 0x100EDC4E | 1)} bx r12;
    none:
        pop {{r4-r6,pc}};
    """)

    # 9. LEAVE (0x100A6F10, 10 B): standalone only; Phase 2 chains through precapture.py.
    if alone:
        hook(LEAVE, "leave", f"""
            {state_in} mov r1,r4; {invoke(f['lp_photo'])}
            mov r1,r4; {constant('r0', 0x041A0031)} ldr r2,[r5,#0x14];
            {constant('lr', (LEAVE + 10) | 1)} bx r2;
        """)

    plan.features["live_photo"] = dict(
        state=state,
        functions=f,
        fields=fields,
        callback=callback,
        cfg_path=cfg_path,
        probe_path=probe_path,
        log_path=log_path,
        boot=boot,
        revision=compiled["revision"],
    )


if __name__ == "__main__":
    built = compile_kernel()
    print(json.dumps({k: v for k, v in built.items() if k != "code"} | dict(bytes=len(built["code"])), indent=2))
