"""Check stock JPEG setup and optional rejection of an invalid virtual submission."""
import argparse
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-input", action="store_true",
                        help="Enable the bounded C 1.81 input-register fixture")
    parser.add_argument("--reject-empty", action="store_true",
                        help="Exercise the model's refusal of missing planes and zero strides")
    args = parser.parse_args()
    if args.reject_empty and not args.model_input:
        parser.error("--reject-empty requires --model-input")
    out = Path(tempfile.mkdtemp(prefix="jpeg-setup-", dir=QEMU_ROOT / ".local"))
    guest = Session(str(out.relative_to(QEMU_ROOT / ".local") / "boot"), fresh=True,
                    device_env={"Z30_JPEG_INPUT_TEST": str(int(args.model_input))})
    report = dict(eg_sha256=STOCK_HASH, qemu_sha256=hashlib.sha256(Path(guest.args[0]).read_bytes()).hexdigest(),
                  source="synthetic JPEG descriptor after stock assisted cold boot",
                  setup_returned=False, start_requested=False, model_input=args.model_input)
    try:
        # Buffer A is the task request. Buffer B is the separate parameter block
        # populated by stock code. The default probe ends after programming registers.
        inputs = bytearray(0xA0 + 0xB0)
        struct.pack_into("<BBHH", inputs, 0, 1, 0, 32, 16)
        result = guest.input(0x10125888, [("scratch", 0), ("scratch", 0xA0)], payload=inputs)
        params = bytes.fromhex(result["scratch"]["result"])[0xA0:]
        assert struct.unpack_from("<HH", params, 0x16) == (32, 16)
        report["descriptor_returned"] = True
        try:
            setup = guest.input(0x1019EB94, [("scratch", 0xB0), ("scratch", 0)],
                                payload=params + bytes(16), seconds=5)
            report["setup_returned"] = True
            if args.reject_empty:
                data = bytes.fromhex(setup["scratch"]["result"])
                scratch = int(setup["scratch"]["address"], 16)
                assert struct.unpack_from("<I", data, 0xB4)[0] == scratch
                assert data[0x68:0x78] == bytes(16)
                assert (int(guest.remote.registers()["r13"],16)-len(data)-64) & ~7 == scratch
                report["start_requested"] = True
                guest.input(0x1019EDCA, [("scratch", 0xB0)], payload=data, seconds=5)
                raise AssertionError("Empty submission returned normally")
        except RuntimeError:
            expected = "0x1019edca" if report["start_requested"] else "0x1019eb94"
            if guest.audit[-1].get("function") != expected:
                raise
            report["stop_pc"] = guest.audit[-1]["registers"]["r15"]
    finally:
        guest.close()
    log = (guest.out / "devices.log").read_text(errors="replace")
    report["unmodeled"] = re.findall(r"Z30_LAB_UNMODELED [^\n]+", log)
    report["copy_rejects"] = log.count("Z30_COPY_REJECT")
    if not report["setup_returned"] and not report["unmodeled"]:
        raise RuntimeError("Unexpected stop without a device diagnosis")
    assert not list(guest.graphics.glob("jpeg-input-*.nv16")), "Setup submitted an image"
    path = out / "summary.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(path)
    if args.reject_empty:
        assert report["start_requested"] and log.count("ZFC_JPEG_INPUT_REJECT") == 1
        assert len(report["unmodeled"]) == 1 and "addr=0x24073404" in report["unmodeled"][0]
        assert not report["copy_rejects"]
    elif args.model_input:
        assert report["setup_returned"] and not report["unmodeled"] and not report["copy_rejects"], report
    else:
        assert not report["setup_returned"] and len(report["unmodeled"]) == 1
        assert "addr=0x24073000" in report["unmodeled"][0]


if __name__ == "__main__":
    main()
