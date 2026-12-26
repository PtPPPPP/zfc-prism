"""Build standalone M18 or compose it with Fn without touching the Fn output."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile

from build_m13 import ROOT, FIRMWARE, build as menu
from zfc_prism.host.video_curves import generate
from zfc_prism.assembly import disassemble
from zfc_prism.loader import imu_embed as imu
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID, build_card_patch
from zfc_prism.plan import Plan
from zfc_prism.wlcp import CardEdit, CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

OUT = ROOT / "outputs/phase4/m18"


def compile_kernel(source="imu_embed", entries=("imu_init", "imu_frame_hook", "imu_tick"), out=OUT):
    prefix = entries[0].split("_")[0]
    versions = []
    with tempfile.TemporaryDirectory(dir=out) as work:
        elf = Path(work) / "imu.elf"
        raw = elf.with_suffix(".text")

        def read(tool, *args):
            return subprocess.check_output(["arm-none-eabi-" + tool, *args, elf], text=True)

        for base in (0x10000, 0x31234000):
            subprocess.run([
                "arm-none-eabi-gcc", "-mcpu=cortex-a7", "-mthumb", "-mfloat-abi=soft",
                "-Os", "-ffreestanding", "-fno-strict-aliasing", "-fno-jump-tables",
                "-fno-tree-switch-conversion", "-ffunction-sections", "-nostdlib",
                "-Wall", "-Wextra", "-Werror", "-Wl,--gc-sections,--build-id=none",
                f"-Wl,-Ttext={base:#x},-e," + ",-u,".join(entries),
                ROOT / f"src/media/{source}.c", "-lgcc", "-o", elf], check=True)
            for line in read("objdump", "-h").splitlines():
                fields = line.split()
                if len(fields) > 2 and fields[1].startswith((".rodata", ".data", ".bss", ".got")):
                    assert int(fields[2], 16) == 0, line
            listing = read("objdump", "-d")
            assert not re.search(r"\t(v\w+|bic\S*\s+sp,|\w+\s+p1[01],)", listing)
            subprocess.run(["arm-none-eabi-objcopy", "-j", ".text", "-O", "binary", elf, raw], check=True)
            code = raw.read_bytes()
            symbols = {name: int(addr, 16) - base for addr, name in
                       re.findall(rf"^(\w+) T ({prefix}_\w+)$", read("nm"), re.M)}
            # ARM ELF mapping symbols separate executable ranges from literal pools.
            marks = sorted((int(row[1], 16) - base, row[7][1])
                           for row in map(str.split, read("readelf", "-sW").splitlines())
                           if len(row) >= 8 and row[6] == "1" and row[7].startswith(("$a", "$t", "$d")))
            assert marks[0] == (0, "t")
            marks.append((len(code), "d"))
            count = sum(imu.audit(disassemble(code[a:b], base + a, thumb=mode == "t"))
                        for (a, mode), (b, _) in zip(marks, marks[1:]) if mode != "d")
            versions.append((code, symbols, count))
    assert versions[0] == versions[1], "non-PIC kernel text"
    return versions[0]


def build(with_fn_lut=False, both=False):
    OUT.mkdir(exist_ok=True, parents=True)
    generate(OUT / "np3")
    stock = FIRMWARE.read_bytes()
    code, symbols, count = compile_kernel()
    fn = menu(sound=True, view=True, fx=True, capture=True, recipe=True, feature_only=True)
    reference = Plan(stock, tail_base=LINK_BASE, card=True)
    fn(reference)
    # Use the actual edit lengths of this checkout, even for a standalone build.
    imu.check_overlap([CardEdit(reference.image.base + e.offset, e.expected, e.replacement)
                       for e in reference.edits])

    def gyro(plan):
        imu.install(plan, code, symbols)

    for combo in ((False, True) if both else (with_fn_lut,)):
        out = OUT / "with-fn-lut" if combo else OUT
        out.mkdir(exist_ok=True)
        features = [fn, gyro] if combo else [gyro]
        blob, _ = build_card_patch(stock, features=features)
        patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
        assert len(patch.edits) == (70 if combo else 2) and len(patch.init) == 1 + combo
        assert len(blob) < 600000
        for base in (*CHECK_BASES, LINK_BASE):
            plan = Plan(stock, tail_base=base, card=True)
            for feature in features:
                feature(plan)
            assert relocate(patch.tail, patch.relocs, base - LINK_BASE) == bytes(plan.tail)
            assert [base + f for f in patch.init] == plan.init_functions
            for e, linked in zip(patch.edits, plan.edits, strict=True):
                assert e.address == plan.image.base + linked.offset and e.expected == linked.expected
                assert relocate(e.replacement, e.relocs, base - LINK_BASE) == linked.replacement
            for addr, size, thumb, name in plan.code_spans:
                insns = disassemble(plan.tail[addr-base:addr-base+size], addr, thumb=thumb)
                imu.audit(insns)
        offsets = {k: v - LINK_BASE for k, v in plan.features["imu_embed"].items()}
        info = dict(bytes=len(blob), sha256=sha256(blob).hexdigest(), offsets=offsets,
                    kernel_bytes=len(code), instructions=count, vfp=0, bic_sp=0, fn_overlap=0,
                    fn_edits=68, edit_count=len(patch.edits), relocations=len(patch.relocs),
                    camera_verified=False)
        if combo:
            info["fx"] = {k: v - LINK_BASE for k, v in plan.features["fx"].items()}
        (out / "WL.PAT").write_bytes(blob)
        (out / "static.json").write_text(json.dumps(info, indent=2) + "\n")
        print(info)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-fn-lut", action="store_true")
    parser.add_argument("--both", action="store_true")
    build(**vars(parser.parse_args()))
