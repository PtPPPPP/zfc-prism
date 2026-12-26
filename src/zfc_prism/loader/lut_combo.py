"""Unified C 1.81 M9 + LV1 photo/liveview LUT card module with shared Version Page export."""
from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile

from ..assembly import constant, disassemble, invoke
from . import lv_lut, m9
from .card_loader import ZfcLoaderConfig
from .photo_observer import PAGE, _entry

SITES = [*m9.SITES[:-1], lv_lut.LV_SITE, PAGE]
M9_SOURCES = ("m9.c", "nv65.S", "nv65_v2.S", "m8_row.S", "dma640_clean.S")
LV1_SOURCES = ("lv_lut.c", "dma640_clean.S")


class MappedThumb(bytes):
    """ELF mapping symbols distinguish literal pools from Thumb instructions."""
    def __new__(cls, raw, elf, base):
        obj = super().__new__(cls, raw)
        symbols = subprocess.check_output(["arm-none-eabi-readelf", "-sW", elf], text=True)
        marks = sorted((int(r[1], 16)-base, r[7][1]) for r in map(str.split, symbols.splitlines())
                       if len(r)>=8 and r[6]=="1" and r[7].startswith(("$a", "$t", "$d")))
        assert marks[0] == (0, "t") and all(m in ("d", "t") for _, m in marks)
        marks.append((len(raw), "d"))
        obj.thumb_ranges = [(a, b) for (a, m), (b, _) in zip(marks, marks[1:]) if m=="t" and b>a]
        return obj


def compile_thumb_kernel(
    media_dir: Path,
    files: tuple[str, ...] | list[str],
    entry_symbol: str,
    keep_symbols: tuple[str, ...] | list[str],
    *, adaptive: bool = False, ml: bool = False, no_jump_tables: bool = False,
    defines: tuple[str, ...] = (),
) -> tuple[bytes, dict[str, int]]:
    """Compile freestanding Thumb-2 kernel at dual bases and verify zero VFP/div/__aeabi."""
    versions = []
    undef_flags = ",".join(f"-u,{sym}" for sym in keep_symbols)
    with tempfile.TemporaryDirectory(prefix=f"{entry_symbol}-") as td:
        out_dir = Path(td)
        for base in (0x10000, 0x20000):
            elf = out_dir / f"{entry_symbol}-{base:x}.elf"
            subprocess.run(
                [
                    "arm-none-eabi-gcc",
                    "-mcpu=cortex-a7" if "BATCH3" in defines else "-mcpu=cortex-a9",
                    "-mthumb",
                    *(["-DM9_ADAPTIVE"] if adaptive else []),
                    *(["-DM10", "-Wl,-u,ml_worker"] if ml else []),
                    *(f"-D{d}" for d in defines),
                    *(["-fno-jump-tables"] if no_jump_tables else []),
                    "-mfloat-abi=soft",
                    *(["-Os", "-fno-tree-switch-conversion"] if "BATCH3" in defines else ["-O2"]),
                    "-ffunction-sections",
                    "-ffreestanding",
                    "-fno-strict-aliasing",
                    "-nostdlib",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    f"-Wl,--gc-sections,{undef_flags},--build-id=none,-Ttext={base:#x},-e,{entry_symbol}",
                    *(media_dir / f for f in files),
                    *([media_dir / "nv65_adaptive.S"] if adaptive else []),
                    *([media_dir / "ml_row.S"] if ml else []),
                    "-o",
                    elf,
                ],
                check=True,
            )
            if "BATCH3" in defines:
                sections = subprocess.check_output(["arm-none-eabi-objdump", "-h", elf], text=True)
                for fields in map(str.split, sections.splitlines()):
                    if len(fields)>2 and fields[1].startswith((".rodata", ".data", ".bss", ".got")):
                        assert int(fields[2], 16) == 0, fields
            binfile = elf.with_suffix(".bin")
            subprocess.run(["arm-none-eabi-objcopy", "-j", ".text", "-O", "binary", elf, binfile], check=True)
            raw = binfile.read_bytes()
            sym_text = subprocess.check_output(["arm-none-eabi-nm", "-S", elf], text=True)
            assert "__aeabi" not in sym_text, f"Unexpected __aeabi helper in {entry_symbol}: {sym_text}"
            offsets = {s[-1]: int(s[0], 16) - base for s in map(str.split, sym_text.splitlines()) if s[-2] == "T"}
            if "BATCH3" in defines:
                from .imu_embed import audit
                raw = MappedThumb(raw, elf, base)
                for a, b in raw.thumb_ranges:
                    audit(disassemble(raw[a:b], base+a))
            else:
                assert not any(i.mnemonic.startswith(("v", "sdiv", "udiv")) for i in disassemble(raw, base))
            versions.append((raw, offsets))
    assert versions[0] == versions[1]
    return versions[0]


def install_combo(plan, m9_kernel, m9_symbols, lv_kernel, lv_symbols):
    """Install both M9 and LV1 hooks sharing one Firmware Version page export handler."""
    m9.install(plan, m9_kernel, m9_symbols, install_page=False)
    lv_lut.install(plan, lv_kernel, lv_symbols, install_page=False)
    m9_m = plan.features["m9"]
    lv_m = plan.features["lv_lut"]

    entry_addr = plan.address
    _entry(
        plan,
        PAGE,
        "push.w {r4-r11,lr}; sub sp,#0x54; mov.w r11,#0;",
        f"""
        push.w {{r0-r12,lr}};
        {constant('r0', m9_m['arena'])}
        {constant('r1', m9_m['m9_path'])}
        {constant('r2', m9_m['m9_log'])}
        {invoke(m9_m['m9_export'])}
        mov r4, r0;
        {constant('r0', lv_m['arena'])}
        {constant('r1', lv_m['ref_path'])}
        movs r2, #0;
        {invoke(lv_m['lv_export'])}
        mov r5, r0;
        movw r0, #0x0000;
        movt r0, #0x434c;
        and r1, r4, #0xf000;
        orr r0, r0, r1;
        ubfx r1, r5, #12, #4;
        orr r0, r0, r1, lsl #8;
        lsr r1, r4, #8;
        lsr r2, r5, #8;
        orr r1, r1, r2;
        and r1, r1, #0xf;
        orr r0, r0, r1, lsl #4;
        and r1, r4, #0xf;
        orr r0, r0, r1;
        {constant('r1', ZfcLoaderConfig().page0_record + 32)}
        str r0, [r1];
        pop.w {{r0-r12,lr}};
        """,
        "combo_page",
    )
    plan.features["lut_combo"] = dict(m9=m9_m, lv_lut=lv_m, page_entry=entry_addr)
