"""Boot the integrated card. Use real menu keys and injected State 9 inputs."""

from build_fn_lut import OUT
from nv65_table import _grid65_samples, _pack_yuv65
from verify_batch1_qemu import Capture, fx, ui


class Recipe(Capture):
    out = OUT

    def prepare(self, fs):
        pixels = _grid65_samples().clip(0, 255)
        self.first = _pack_yuv65(pixels)
        self.second = _pack_yuv65(255 - pixels)
        for name, data in (("LUTCFG.BIN", ui.pack_lut_cfg(6, 0)), ("LUT01.BIN", self.first),
                           ("LUT08.BIN", self.second), ("LUT16.BIN", b"short")):
            fs.mkdir_and_write("ZFC", name, data)

    def check_recipe(self, s, base, info, read, key):
        ctx = base + info["fn_recipe"]["ctx"]
        sel = base + info["offsets"]["m11_arena"]
        strip = base + info["fn_strip"]["state"]
        f = {k:base+v for k,v in info["fn_strip"]["functions"].items()}
        assert read(ctx+48) == 1 and read(ctx+52) == 1, "recipe worker not ready"
        assert read(sel) == 0x10102 and read(sel+4) == 0 and read(ctx+56)==2
        assert read(strip)==ctx and read(strip+48,1)==0

        def settled(gen, status, slot):
            for _ in range(40):
                if read(ctx+56)!=1:
                    break
                s.run_for(0.1)
            state = read(ctx+52), read(ctx+56), read(sel+4)
            assert state == (gen,status,slot), (state, gen, status, slot)

        for slot in (1, 8, 16):
            key(ui.KEY_RIGHT)
            key(ui.KEY_DOWN)
            key(ui.KEY_RIGHT)
            if slot == 1:
                settled(2,0,1)
                old = read(sel+132)
                assert s.remote.memory(old, len(self.first)) == self.first
            elif slot == 8:
                settled(3,0,8)
                active = read(sel+132)
                assert active!=old and s.remote.memory(old,len(self.first))==self.first
            else:
                settled(3,2,8)
                assert read(sel+132)==active
                assert s.remote.memory(active,len(self.second))==self.second

        # Assign in the real Photo colour menu, then restore cursor to row 0.
        for _ in range(5):
            key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)
        settled(3,0,8)
        assert read(strip+48,1)==1
        self.fn_prop=int(s.input(0x1045d964,[0x1045])["registers"]["r0"],16)
        assert self.fn_prop==0
        for _ in range(5):
            key(ui.KEY_UP)
        print("Menu selection, rollback and assignment passed", flush=True)

        def invoke(name,*args):
            res = s.input(f[name],[strip,*args])
            return int(res["registers"]["r0"],16)

        # Explicitly inject State 9 and the Fn held bit. These checks do not
        # establish physical switch polarity, native event delivery or pixels.
        def write(address,data):
            assert s.remote.command(f"M{address:x},{len(data):x}:"+data.hex())=="OK"

        state, hold = read(strip+44), read(strip+28)
        saved = {a:s.remote.memory(a,n) for a,n in ((state,2),(hold,2),(read(strip+32),28),
                 (read(strip+36)+12,2),(read(strip+40)+12,2))}
        def held(on):
            write(hold, ((int.from_bytes(saved[hold],"little") & ~0x4000) |
                         (0x4000 if on else 0)).to_bytes(2,"little"))

        def turn(code):
            return invoke("fn_native_action",code,9)

        try:
            write(state+1,b"\x19")
            held(False)
            assert invoke("fn_strip_bind_mode",0x1045)==0x19
            assert invoke("fn_strip_bind_mode",0x1087)==0
            assert int(s.input(0x10080914,[0x19])["registers"]["r0"],16)==0x18
            assert invoke("fn_strip_open")==1
            assert invoke("fn_strip_exit")==0 and read(strip+112)==0
            assert invoke("fn_strip_open")==1 and turn(0x46)==1
            assert turn(0x53)==0 and invoke("fn_strip_exit")==0
            assert read(strip+112)==0 and read(strip+58,1)==0
            assert invoke("fn_strip_open")==1
            # Exercise the real relocated State 9 dial router 0x10303246.
            assert int(s.input(0x10303246,[0x46])["registers"]["r0"],16) in (0x46, 1)
            assert turn(0x46)==1 and turn(0x48)==1
            assert read(strip+84)==1 and read(strip+88)==1
            assert read(strip+0x99,1)==1  # last_caption_row == 1 (sub/strength)
            held(True)
            assert invoke("fn_strip_exit")==0 and read(strip+54,1)==1
            assert invoke("fn_strip_open")==1 and read(strip+84)==1
            for language in (4,27,26):
                s.input(ui.PROP_SET_FN,[ui.PROP_LANGUAGE_ID,language])
                s.input(ui.UI_LANG_SYNC_FN,[])
                result = s.input(f["fn_strip_format_caption"],[strip,1,("scratch",0),("scratch",64)],
                                 payload=bytes(72))
                buf=bytes.fromhex(result["scratch"]["result"])
                assert int.from_bytes(buf[64:68],"little")==int(language==26)
                assert "75%" in buf[:64].decode("utf-16le" if language==26 else "ascii")
            # Preserve the M16 strength regression below by returning to 100%.
            assert turn(0x49)==1
            held(False)
            assert invoke("fn_strip_exit")==1
            assert invoke("fn_strip_exit")==0 and read(strip+112)==1
            settled(4,0,1)
            assert s.remote.memory(read(sel+132),len(self.first))==self.first
        finally:
            for addr,data in saved.items():
                write(addr,data)
        print("Injected strip inputs and integrated submit passed",flush=True)

    def before_mount(self, session):
        # QEMU starts a fresh stock property store on each process (0x22).
        # Model only the camera property saved in boot 1 before mounting SD.
        # Leave the alternate boot at factory defaults to test stock priority.
        current=int(session.input(0x1045d964,[0x1045])["registers"]["r0"],16)
        assert current==0x22
        if self.persist_property:
            session.input(0x1045d970,[0x1045,self.fn_prop])
            assert int(session.input(0x1045d964,[0x1045])["registers"]["r0"],16)==self.fn_prop

    def check_restore(self, session, base, info):
        def get(addr,n=4):
            return int.from_bytes(session.remote.memory(addr,n), "little")
        assert get(base + info["fn_recipe"]["ctx"]+48) == 1
        assert get(base + info["offsets"]["m11_arena"]+4) == 0
        assert get(base + info["fx"]["fx_state"]+8) == 1
        assert get(base + info["fx"]["np3_box"]+8) == 1
        state=base+info["fn_strip"]["state"]
        assert get(state+49,1)==1
        assert get(state+48,1)==int(self.persist_property)

    def verify(self, fs):
        assert not any(fs.read_file("ZFC", "FNPREV.BIN"))
        assert ui.unpack_lut_cfg(fs.read_file("ZFC", "LUTCFG.BIN"))["active_slot"] == 0
        cfg = fs.read_file("ZFC","FNCFG.BIN")
        assert len(cfg)==32 and cfg[:4]==b"FNS1" and cfg[8]==1
        self.persist_property=True
        restored=super().verify(fs)
        self.restore_dir="stock-override"
        self.persist_property=False
        stock=super().verify(fs)
        return dict(restored, fn_strip_tested=True, fn_inputs="injected",
                    fn_property_restore="simulated", stock_override=stock["cold_restore"],
                    native_fn_events_verified=False, lcd_evf_pixels_verified=False,
                    recipe_switch=True, bad_candidate_preserved=True, missing_fallback=True)


if __name__ == "__main__":
    fx.main(OUT, capture=Recipe())
