"""Build the two offline Batch 3 profiles and compare all inherited edits."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from build_m13 import ROOT, FIRMWARE, build as menu, compile_thumb_kernel, MENU_SOURCES, M9_SOURCES
from build_m17 import ENTRY, UI, FROZEN
from build_m18 import compile_kernel
from zfc_prism.assembly import disassemble
from zfc_prism.loader import batch3 as b3, imu_embed as imu, precapture as pre, photo_fx
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID, build_card_patch
from zfc_prism.plan import Plan
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

OUT = ROOT / "outputs/phase4/batch3"
B3 = tuple("b3_"+k for k in "init action latch prepare row search drive overlay star".split())
M17_OLD = "e656b4aa049f810bf54f73a546b132932afeffb1fa0443cbdeb58382ed19e5b8"
M17_CURRENT = "630692c6457fb135190f8a291cf4f194df0c3eeb45156a965abb8fe026e0681f"


def historical_m17():
    # Reproduce the requested baseline independently of the subsequent SAVE fix.
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        tree = Path(tmp)/"baseline"
        tree.mkdir()
        (tree.parent/"zfc-qemu").symlink_to(ROOT.parent/"zfc-qemu")
        archive = subprocess.check_output(["git", "archive", "b9582f6bbcfc86841e641a3724d5674915d70057",
                                           "src", "tools"], cwd=ROOT)
        subprocess.run(["tar", "xf", "-"], cwd=tree, input=archive, check=True)
        env = dict(os.environ, PYTHONPATH=f"{tree}/src:{tree}/tools:{os.environ['PYTHONPATH']}")
        subprocess.run([sys.executable, "-c", """
from build_m17 import *
OUT.mkdir(parents=True)
pc = compile_kernel('precapture', ENTRY, OUT)
ui = compile_thumb_kernel(ROOT/'src/media', MENU_SOURCES, UI[0], UI, no_jump_tables=True, defines=('M17',))
blob, _ = build_card_patch(FIRMWARE.read_bytes(), features=[lambda p: pre.install(p,*pc[:2],ui)])
assert sha256(blob).hexdigest() == """ + repr(M17_OLD)], cwd=tree, env=env, check=True)


def audit(stock, features, old, combo):
    blob, _ = build_card_patch(stock, features=features)
    patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
    assert len(blob) < 896*1024
    edits = {e.address: e.expected for e in patch.edits}
    assert len(edits) == len(patch.edits)
    sites = sorted(edits)
    assert all(a+len(edits[a]) <= b for a, b in zip(sites, sites[1:]))
    added = {a: bytes.fromhex(raw) for a, raw in b3.SITES.items()}
    assert {a: v for a, v in edits.items() if a not in old} == added
    if combo:
        assert edits == {**old, **added}
        for pc in (photo_fx.CRD_SITE, pre.OSD, photo_fx.ENCODE_GATEWAY, 0x1039CD32):
            assert sum(e.address == pc for e in patch.edits) == 1
    assert all(a+len(v)<=0x1072B78C or a>=0x1072B78C+638 for a, v in edits.items())
    for base in (*CHECK_BASES, LINK_BASE):
        plan = Plan(stock, tail_base=base, card=True)
        for feature in features:
            feature(plan)
        assert relocate(patch.tail, patch.relocs, base-LINK_BASE) == bytes(plan.tail)
        assert [base+f for f in patch.init] == plan.init_functions
        for e, linked in zip(patch.edits, plan.edits, strict=True):
            assert e.address == plan.image.base + linked.offset and e.expected == linked.expected
            assert relocate(e.replacement, e.relocs, base-LINK_BASE) == linked.replacement
        for addr, size, thumb, _ in plan.code_spans:
            imu.audit(disassemble(plan.tail[addr-base:addr-base+size], addr, thumb=thumb))
        assert plan.features["batch3"]["state"] % 64 == 0
    return blob, patch, plan.features


def build():
    OUT.mkdir(exist_ok=True, parents=True)
    stock = FIRMWARE.read_bytes()
    pre.check(stock)
    b3.check(stock)
    kernel, sym, insns = compile_kernel("batch3", B3, OUT)
    photo = compile_thumb_kernel(ROOT/"src/media", M9_SOURCES, "m9_call",
        ("m9_init", "m9_done", "m9_bind", "m9_start", "m9_export", "m16_set_fx"),
        adaptive=True, ml=True, no_jump_tables=True, defines=("M16", "BATCH3"))
    ui = compile_thumb_kernel(ROOT/"src/media", MENU_SOURCES, UI[0], UI,
                              no_jump_tables=True, defines=("BATCH3",))
    kw = dict(sound=True, view=True, fx=True, capture=True, recipe=True, feature_only=True)
    full = menu(pre=True, batch3=True, **kw)
    pc = compile_kernel("precapture", ENTRY, OUT)
    pc_ui = compile_thumb_kernel(ROOT/"src/media", MENU_SOURCES, UI[0], UI,
                                 no_jump_tables=True, defines=("M17",))
    gyro_kernel = compile_kernel(out=OUT)

    def gyro(plan):
        imu.install(plan, *gyro_kernel[:2])

    def capture(plan):
        pre.install(plan, *pc[:2])

    historical_m17()
    old = {}
    for feature, digest in zip((menu(**kw), gyro, lambda p: pre.install(p, *pc[:2], pc_ui)),
                               (*FROZEN, M17_CURRENT), strict=True):
        blob, _ = build_card_patch(stock, features=[feature])
        assert sha256(blob).hexdigest() == digest
        old.update({e.address: e.expected for e in unpack_wlcp(blob).edits})
    assert len(old) == 75
    for a, raw in b3.SITES.items():
        assert all(a+len(bytes.fromhex(raw)) <= b or b+len(v) <= a for b, v in old.items())
    for combo in (False, True):
        out = OUT/"with-full" if combo else OUT
        out.mkdir(exist_ok=True)

        def portrait(plan):
            b3.install(plan, kernel, sym, None if combo else (photo, ui))

        features = [capture, portrait, full, gyro] if combo else [portrait]
        blob, patch, f = audit(stock, features, old, combo)
        mf = f["menu_framework"]
        offsets = {k: v-LINK_BASE for k, v in dict(f["batch3"], menu_box=mf["menu_box"],
                   **mf["funcs"]).items() if not k.startswith("_")}
        info = dict(bytes=len(blob), sha256=sha256(blob).hexdigest(), offsets=offsets,
                    kernel_bytes=len(kernel), instructions=insns, windows=len(b3.WINDOWS),
                    vfp=0, bic_sp=0, overlap=0, missing_glyphs=0, edit_count=len(patch.edits),
                    relocations=len(patch.relocs), camera_verified=False,
                    frozen=(*FROZEN, M17_OLD, M17_CURRENT))
        if combo:
            for key in ("m16_fx_grain_row", "m16_fx_lut_blend_row", "nv65_pairs"):
                offsets[key] = f["m9"][key]-LINK_BASE
            info["imu_state"] = f["imu_embed"]["state"]-LINK_BASE
        (out/"WL.PAT").write_bytes(blob)
        (out/"static.json").write_text(json.dumps(info, indent=2)+"\n")
        print(out, len(blob), info["sha256"], info["edit_count"])


if __name__ == "__main__":
    build()
