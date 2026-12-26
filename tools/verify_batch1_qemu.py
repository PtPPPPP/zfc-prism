"""Cold-boot the exact batch with the M16 regression and native movie getters."""
import struct
from build_batch1 import OUT
import verify_m16_qemu as fx

ui = fx.ui


class Capture:
    out = OUT

    def before_mount(self, session):
        pass

    def check_restore(self, session, base, info):
        pass

    def exercise(self, s, info, base, read, key, frame):
        state = base + info["capture"]["state"]
        assert read(state,7) == 0
        assert read(state+7,1) == 1
        self.records = []

        def movie():
            # Synthetic 4K 30p HIGH request and slow-motion flag on guest stack.
            result = s.input(0x103544C4, [("scratch",0),("scratch",4)],
                             payload=b"\0\2"+bytes(30))
            rates = struct.unpack_from("<II",bytes.fromhex(result["scratch"]["result"]),24)
            result = s.input(0x102A03FE,[0,("scratch",0)],payload=struct.pack("<5I",0,0,1,0,0))
            return (*rates, int(result["registers"]["r0"],16))

        self.records.append(movie())
        assert self.records[-1] == (144000000,120000000,180000)
        key(ui.KEY_LEFT)
        key(ui.KEY_DOWN)
        key(ui.KEY_RIGHT)
        fx._check_no_missing_glyphs_strict(frame("capture_defaults"))
        for row in range(7):
            if row:
                key(ui.KEY_DOWN)
            key(ui.KEY_RIGHT)
            assert read(state+row,1)==1, f"capture row {row} did not change"
            assert read(state+7,1)==1
        self.records.append(movie())
        assert self.records[-1] == (168000000,140000000,300000)
        fx._check_no_missing_glyphs_strict(frame("capture_selected"))
        key(ui.KEY_LEFT)
        for lang,code in (("en",4),("zh_hant",27),("zh_hans",26)):
            s.input(ui.PROP_SET_FN,[ui.PROP_LANGUAGE_ID,code])
            s.input(ui.UI_LANG_SYNC_FN,[])
            key(ui.KEY_RIGHT)
            fx._check_no_missing_glyphs_strict(frame("capture_"+lang))
            key(ui.KEY_LEFT)
        # Hand control back to the shared M16 scenario on its Photo FX page.
        key(ui.KEY_UP)
        key(ui.KEY_RIGHT)

    def verify(self, fs):
        raw = fs.read_file("ZFC","CAPCFG.BIN")
        assert len(raw)==32 and raw[:4]==b"CAP1" and raw[4:11]==bytes([1]*7)
        words=struct.unpack("<8I",raw)
        h=words[0]
        for w in words[:7]:
            h=((h*33)^w)&0xffffffff
        assert words[7]==h
        # The same virtual card must restore every choice on a fresh boot.
        import json
        info = json.loads((self.out / "static.json").read_text())
        s = ui.display_session.Session(
            fs.path.parent.name + "/" + getattr(self, "restore_dir", "restore"), firmware_image=ui.RESIDENT,
            sd_image=fs.path, sd_snapshot=True, fresh=True, icount_shift=6,
            device_env={"Z30_PATCHED_EG_SHA256": ui.RESIDENT_SHA,
                        "Z30_SD_CMD12_TRAN_STATE_RESPONSE": "1"},
        )
        try:
            s.run_to(ui.INIT_SLEEP_PC, seconds=90)
            self.before_mount(s)
            cell, base = ui.wait_for_autonomous_load(
                s, ui.ZfcLoaderConfig(), label="batch1-restore", max_polls=80)
            assert cell == 1
            state = base + info["capture"]["state"]
            assert s.remote.memory(state,7) == raw[4:11]
            self.check_restore(s, base, info)
        finally:
            s.close()
        dev = (s.out / "devices.log").read_text(errors="replace")
        assert "Z30_LAB_UNMODELED" not in dev and "Z30_COPY_REJECT" not in dev
        return dict(capture_choices=list(raw[4:11]),movie_requests=self.records,
                    cold_restore=True)


if __name__=="__main__":
    fx.main(OUT,capture=Capture())
