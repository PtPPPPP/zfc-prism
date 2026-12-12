"""Check stock JPEG parameter setup on the full emulated board, without starting DMA."""
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import tempfile

QEMU_ROOT = Path(__file__).resolve().parents[2] / "zfc-qemu"
sys.path.insert(0, str(QEMU_ROOT / "tools"))
from display_session import Session
from run import STOCK_HASH


def main():
    out = Path(tempfile.mkdtemp(prefix="jpeg-setup-", dir=QEMU_ROOT / ".local"))
    guest = Session(str(out.relative_to(QEMU_ROOT / ".local") / "boot"), fresh=True)
    report = dict(eg_sha256=STOCK_HASH, qemu_sha256=hashlib.sha256(Path(guest.args[0]).read_bytes()).hexdigest(),
                  source="synthetic JPEG descriptor after stock assisted cold boot",
                  setup_returned=False, start_requested=False)
    try:
        # Buffer A is the task request. Buffer B is the separate parameter block
        # populated by stock code. The board probe ends after programming registers.
        inputs = bytearray(0xA0 + 0xB0)
        struct.pack_into("<BBHH", inputs, 0, 1, 0, 32, 16)
        result = guest.input(0x10125888, [("scratch", 0), ("scratch", 0xA0)], payload=inputs)
        params = bytes.fromhex(result["scratch"]["result"])[0xA0:]
        assert struct.unpack_from("<HH", params, 0x16) == (32, 16)
        report["descriptor_returned"] = True
        try:
            guest.input(0x1019EB94, [("scratch", 0xB0), ("scratch", 0)],
                        payload=params + bytes(16), seconds=5)
            report["setup_returned"] = True
        except RuntimeError:
            if guest.audit[-1].get("function") != "0x1019eb94":
                raise
            report["stop_pc"] = guest.audit[-1]["registers"]["r15"]
    finally:
        guest.close()
    log = (guest.out / "devices.log").read_text(errors="replace")
    report["unmodeled"] = re.findall(r"Z30_LAB_UNMODELED [^\n]+", log)
    report["copy_rejects"] = log.count("Z30_COPY_REJECT")
    if not report["setup_returned"] and not report["unmodeled"]:
        raise RuntimeError("Unexpected stop without a device diagnosis")
    path = out / "summary.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(path)


if __name__ == "__main__":
    main()
