"""Offline WLCP builds. The two frozen profiles are rebuilt in memory."""
from hashlib import sha256
import json

from build_m13 import ROOT, FIRMWARE, build as menu, compile_thumb_kernel, MENU_SOURCES
from build_m18 import compile_kernel
from zfc_prism.assembly import disassemble
from zfc_prism.loader import imu_embed as imu, precapture as pre, photo_fx
from zfc_prism.loader.card_loader import DEFAULT_RESIDENT_ID, build_card_patch
from zfc_prism.plan import Plan
from zfc_prism.wlcp import CHECK_BASES, LINK_BASE, relocate, unpack_wlcp

OUT = ROOT / "outputs/phase4/m17"
ENTRY = tuple("pc_" + name for name in
              "init cycle keys input poll complete begin track edge enter intercept leave ack end step icon".split())
UI = tuple("zfc_menu_" + name for name in
           "init get_page is_owned open_root open_direct_lut prepare_row on_rows_build render action fill_page".split())
FROZEN = ("f3ec0a1e9a5e932f3ba6a340a3ccb1215e01a4b8e0a12b4c331538b24b4779a8",
          "84c8f04294b9d3f8a2bbdc9ff02120e4e3318c4f0f4904b7df1e030267632e74")


def build():
    OUT.mkdir(exist_ok=True, parents=True)
    stock = FIRMWARE.read_bytes()
    pre.check(stock)
    kernel, symbols, count = compile_kernel("precapture", ENTRY, OUT)
    single = compile_thumb_kernel(ROOT / "src/media", MENU_SOURCES, UI[0], UI,
                                  no_jump_tables=True, defines=("M17",))
    kw = dict(sound=True, view=True, fx=True, capture=True, recipe=True, feature_only=True)
    gyro_code, gyro_symbols, _ = compile_kernel(out=OUT)

    def gyro(plan):
        imu.install(plan, gyro_code, gyro_symbols)

    old = {}
    for feature, digest in zip((menu(**kw), gyro), FROZEN):
        blob, _ = build_card_patch(stock, features=[feature])
        assert sha256(blob).hexdigest() == digest, sha256(blob).hexdigest()
        old.update({e.address: e.expected for e in unpack_wlcp(blob).edits})
    assert len(old) == 70
    for a, expected in pre.SITES.items():
        assert all(a + len(bytes.fromhex(expected)) <= b or b + len(raw) <= a for b, raw in old.items())
    full = menu(pre=True, **kw)
    for combo in (False, True):
        out = OUT / "with-full" if combo else OUT
        out.mkdir(exist_ok=True)

        def capture(plan):
            pre.install(plan, kernel, symbols, None if combo else single)

        features = [capture, full, gyro] if combo else [capture]
        blob, _ = build_card_patch(stock, features=features)
        patch = unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)
        edits = {e.address: e.expected for e in patch.edits}
        assert len(edits) == len(patch.edits) and len(blob) < 1024 * 1024
        assert not any(a < pre.sdk_entry_copy.POOL_END and a+len(raw) > pre.sdk_entry_copy.ENTRY
                       for a, raw in edits.items())
        if combo:
            assert edits == {**old, **{a: bytes.fromhex(v) for a, v in pre.SITES.items()}}
            for a in (photo_fx.CRD_SITE, pre.OSD):
                assert sum(e.address == a for e in patch.edits) == 1
        else:
            assert set(edits) - old.keys() == pre.SITES.keys()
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
                imu.audit(disassemble(plan.tail[addr-base:addr-base+size], addr, thumb=thumb))
            assert plan.features["precapture"]["state"] % 64 == 0
        ui = plan.features["menu_framework"]
        offsets = {k: v-LINK_BASE for k, v in dict(plan.features["precapture"],
                   menu_box=ui["menu_box"], **ui["funcs"]).items() if not k.startswith("_")}
        info = dict(bytes=len(blob), sha256=sha256(blob).hexdigest(), offsets=offsets,
                    kernel_bytes=len(kernel), instructions=count, sdk=plan.features["sdk_entry_copy"],
                    vfp=0, bic_sp=0, overlap=0, missing_glyphs=0, edit_count=len(edits),
                    relocations=len(patch.relocs), camera_verified=False, frozen=FROZEN)
        if combo:
            for name in ("fx", "view", "imu_embed"):
                info[name] = {k: v-LINK_BASE for k, v in plan.features[name].items()}
        (out / "WL.PAT").write_bytes(blob)
        (out / "static.json").write_text(json.dumps(info, indent=2) + "\n")
        print(out, len(blob), info["sha256"], len(edits))


if __name__ == "__main__":
    build()
