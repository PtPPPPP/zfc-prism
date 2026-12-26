"""Cold-boot the real backend via M16 menus. Require explicit partial scope."""
import argparse
import json
import numpy as np

from build_fn_lut import OUT
from nv65_table import _grid65_samples, _pack_yuv65
from verify_batch1_qemu import Capture, fx, ui


class Recipe(Capture):
    out = OUT
    report = "qemu-backend.json"

    def prepare(self, fs):
        pixels = _grid65_samples().clip(0, 255)
        self.first = _pack_yuv65(pixels)
        self.second = _pack_yuv65(255 - pixels)
        for name, data in (("LUTCFG.BIN", ui.pack_lut_cfg(1, 0)), ("LUT01.BIN", self.first),
                           ("LUT08.BIN", self.second), ("LUT16.BIN", b"short")):
            fs.mkdir_and_write("ZFC", name, data)

    def check_recipe(self, s, base, info, read, key):
        ctx = base + info["fn_recipe"]["ctx"]
        sel = base + info["offsets"]["m11_arena"]
        assert read(ctx+48) == 1 and read(ctx+52) == 1, "recipe worker not ready"
        assert read(sel) == 0x10102 and read(sel+4) == 1
        old = read(sel+132)
        assert s.remote.memory(old, len(self.first)) == self.first
        for slot in (8, 16):
            key(ui.KEY_RIGHT)  # enter the picker, initially focused on the active slot
            key(ui.KEY_DOWN)
            key(ui.KEY_RIGHT)
            for _ in range(30):
                if read(ctx+56) != 1:
                    break
                s.run_for(0.1)
            state = (read(ctx+52), read(ctx+56), read(sel+4))
            assert state == (2, 0 if slot == 8 else 2, 8), (slot, state)
            assert read(sel+132) != old
            assert s.remote.memory(read(sel+132), len(self.second)) == self.second
            if slot == 8:
                assert s.remote.memory(old, len(self.first)) == self.first
                active = read(sel+132)
            else:
                # The failed load may dirty retired, unpinned 01. The live
                # 08 address and every byte of 08 must survive unchanged.
                assert read(sel+132) == active

    def check_restore(self, session, base, info):
        def get(addr):
            return int.from_bytes(session.remote.memory(addr, 4), "little")
        assert get(base + info["fn_recipe"]["ctx"]+48) == 1
        assert get(base + info["offsets"]["m11_arena"]+4) == 0
        assert get(base + info["fx"]["fx_state"]+8) == 1
        assert get(base + info["fx"]["np3_box"]+8) == 1

    def verify(self, fs):
        assert not any(fs.read_file("ZFC", "FNPREV.BIN"))
        assert ui.unpack_lut_cfg(fs.read_file("ZFC", "LUTCFG.BIN"))["active_slot"] == 0
        return dict(super().verify(fs), backend_only=True, fn_strip_tested=False,
                    recipe_switch=True, bad_candidate_preserved=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend-only", action="store_true")
    args = parser.parse_args()
    info = json.loads((OUT / "static.json").read_text())
    if not args.backend_only or not info.get("backend_only"):
        parser.error("Full Fn gate unavailable until the reviewed fn_strip installer and UI tests land")
    fx.main(OUT, capture=Recipe())
