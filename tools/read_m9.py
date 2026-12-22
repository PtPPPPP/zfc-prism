"""Parse and verify A:\\ZFC\\M9.BIN, WL.LOG, and sample pixel pairs against LUT65.BIN or .cube."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

MAGIC = 0x3156394D  # 'M9V1'
SIZE = 4096
LUT65_BYTES = 512 + 65 * 65 * 65 * 4

STATUS_NAMES = [
    "未触发",
    "已发布",
    "池8余量不足",
    "锁或元数据异常",
    "时钟或排队超限",
    "微基准超限",
    "处理超时回退",
    "参数变化或未提交",
    "编码结果异常",
    "未确认DMA完成",
    "非同步入口",
    "布局不匹配",
    "预览时 LUT 已变化或不可用",
    "预览重排超时",
    "重新排队后已发布",
    "预览重排时源地址变化",
]
OWNERSHIP_NAMES = ["未借", "在用", "已还", "待还", "隔离"]
LUT_STATUS_NAMES = ["UNINIT", "READY", "MISSING", "BAD_SIZE", "IO_ERR", "BAD_HEADER"]

HEADER_FIELDS = (
    "magic",
    "version",
    "bytes",
    "lut_status",
    "lut_hash",
    "total_m",
    "published_m",
    "skipped_no_lut",
    "skipped_pool_low",
    "skipped_timeout",
    "skipped_error",
    "quarantined",
    "last_status",
    "n_records",
    "dropped",
    "hash",
)
SHOT_FIELDS = (
    "seq",
    "src_y",
    "dst_base",
    "status",
    "ownership",
    "before",
    "after",
    "returned",
    "copy_us",
    "lut_us",
    "write_us",
    "elapsed_us",
    "orig_us",
    "codec_bytes",
    "flags_and_status",
    "error",
)


def checksum(words: tuple[int, ...] | list[int]) -> int:
    h = 0
    for w in words:
        h = ((h * 33) ^ w) & 0xFFFFFFFF
    return h


def eval_nv65_pair(table: bytes, in_word: int) -> int:
    """Reference software evaluator matching nv65.S on one packed NV16 2-pixel word."""
    y0 = in_word & 0xFF
    y1 = (in_word >> 8) & 0xFF
    cb = (in_word >> 16) & 0xFF
    cr = (in_word >> 24) & 0xFF
    ui, vi = cb >> 2, cr >> 2
    uf, vf = cb & 3, cr & 3
    base = (vi * 65 + ui) * 65
    nodes = memoryview(table[512:]).cast("I")

    def pix(y: int) -> int:
        yi, yf = y >> 2, y & 3
        off = ((vf << 4) | (uf << 2) | yf) * 8
        o0, o1, o2 = struct.unpack_from("<3H", table, off)
        idx = base + yi
        return (nodes[idx] + nodes[idx + o0] + nodes[idx + o1] + nodes[idx + o2]) & 0xFFFFFFFF

    a0, a1 = pix(y0), pix(y1)
    oy0 = ((a0 + 0x800000) >> 24) & 0xFF
    oy1 = ((a1 + 0x800000) >> 24) & 0xFF
    s = (a0 + a1 + 8196) & 0xFFFFFFFF
    ocb = (s >> 3) & 0xFF
    ocr = (s >> 14) & 0xFF
    return oy0 | (oy1 << 8) | (ocb << 16) | (ocr << 24)


def decode_shot(words: tuple[int, ...]) -> dict:
    d = dict(zip(SHOT_FIELDS, words, strict=True))
    fs = d["flags_and_status"]
    d["codec_valid"] = (fs >> 24) & 1
    d["codec_status"] = (fs >> 16) & 0xFF
    d["event_bits"] = fs & 0xFFFF
    d["status_name"] = STATUS_NAMES[d["status"]] if d["status"] < len(STATUS_NAMES) else f"UNKNOWN({d['status']})"
    d["ownership_name"] = (
        OWNERSHIP_NAMES[d["ownership"]] if d["ownership"] < len(OWNERSHIP_NAMES) else f"UNKNOWN({d['ownership']})"
    )
    return d


def parse_bin(data: bytes, table: bytes | None = None) -> dict:
    if len(data) != SIZE:
        raise ValueError(f"M9.BIN length {len(data)} != {SIZE}")
    words = struct.unpack(f"<{SIZE // 4}I", data)
    hdr = dict(zip(HEADER_FIELDS, words[:16], strict=True))
    if hdr["magic"] != MAGIC or hdr["version"] != 1 or hdr["bytes"] != SIZE:
        raise ValueError(f"Invalid M9.BIN header: {hdr}")
    expected_hash = checksum(words[:15]) ^ checksum(words[16:])
    if hdr["hash"] != expected_hash:
        raise ValueError(f"M9.BIN checksum mismatch: {hdr['hash']:#x} != {expected_hash:#x}")

    n_rec = min(hdr["n_records"], 16)
    shots = [decode_shot(words[16 + i * 16 : 32 + i * 16]) for i in range(n_rec)]
    if words[784] == 0x30314c4d:
        fields = ("width", "height", "pool", "caller_rows", "helper_rows", "caller_cpu",
                  "helper_cpu", "ready", "palette", "prepare_us", "process_us", "joined")
        for i, shot in enumerate(shots):
            start = 785 + i * len(fields)
            diag = dict(zip(fields, words[start:start+len(fields)], strict=True))
            shot["ml"] = diag
            if shot["status"] == 1 and (
                (diag["width"], diag["height"]) not in ((4176, 2784), (5568, 3712))
                or diag["pool"] not in (8, 16) or not diag["joined"]
                or diag["caller_rows"] + diag["helper_rows"] != diag["height"]
                or (diag["helper_rows"] and diag["helper_cpu"] == diag["caller_cpu"])
            ):
                raise ValueError("Invalid M10 publication record")
    raw_pairs = words[272 : 272 + 512]
    sample_pairs = [(raw_pairs[2 * i], raw_pairs[2 * i + 1]) for i in range(256)]

    lut_check = None
    if table is not None:
        if len(table) != LUT65_BYTES:
            raise ValueError(f"LUT table size {len(table)} != {LUT65_BYTES}")
        tbl_words = struct.unpack(f"<{LUT65_BYTES // 4}I", table)
        tbl_hash = checksum(tbl_words)
        mismatches = 0
        if hdr["published_m"] > 0:
            for inp, outp in sample_pairs:
                if eval_nv65_pair(table, inp) != outp:
                    mismatches += 1
        lut_check = dict(
            table_hash_match=(tbl_hash == hdr["lut_hash"]),
            table_checksum=hex(tbl_hash),
            sample_mismatches=mismatches,
            samples_checked=256 if hdr["published_m"] > 0 else 0,
        )

    ls = hdr["lut_status"]
    hdr["lut_status_name"] = LUT_STATUS_NAMES[ls] if ls < len(LUT_STATUS_NAMES) else f"UNKNOWN({ls})"
    previews = {}
    if words[977] == 0x31565250:
        fields = ("status", "src_y", "rows", "elapsed_us", "submits", "completions", "codec_bytes", "ownership")
        sizes = ("1620x1080", "640x424", "160x120")
        for i, size in enumerate(sizes):
            start = 978 + 8*i
            previews[size] = dict(zip(fields, words[start:start+8], strict=True))
        for i, shot in enumerate(shots):
            shot["lut_hash"] = words[1002+i]
            # Older PRV1 captures have zeros in these six reserved words.
            if any(words[1018:1024]):
                shot["preview_status"] = {
                    size: STATUS_NAMES[(words[1018 + 2*k + i//8] >> (4*(i%8))) & 15]
                    for k, size in enumerate(sizes)
                }
    return dict(
        header=hdr,
        shots=shots,
        previews=previews,
        lut_check=lut_check,
        sha256=hashlib.sha256(data).hexdigest(),
    )


def verify_log_line(log_bytes: bytes, parsed_bin: dict) -> dict:
    lines = log_bytes.decode("ascii", errors="replace").splitlines()
    if not lines or lines[0] != "S=01":
        raise ValueError(f"Unexpected WL.LOG prefix: {lines[:1]}")
    m9_lines = [ln for ln in lines[1:] if ln.startswith("M91 ")]
    if not m9_lines:
        raise ValueError("Missing M91 summary line in WL.LOG")
    parts = m9_lines[0].split()[1:]
    if len(parts) != 13:
        raise ValueError(f"Unexpected M91 field count: {len(parts)}")
    vals = [int(x, 16) for x in parts]
    hdr = parsed_bin["header"]
    hdr_vals = [hdr[k] for k in HEADER_FIELDS[3:16]]
    if vals != hdr_vals:
        raise ValueError(f"WL.LOG M91 mismatch against M9.BIN header: {vals} != {hdr_vals}")
    return dict(line=m9_lines[0], fields=vals)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bin", type=Path, required=True, help="Path to M9.BIN")
    ap.add_argument("--log", type=Path, help="Optional path to WL.LOG")
    ap.add_argument("--table", type=Path, help="Optional path to LUT65.BIN")
    ap.add_argument("--cube", type=Path, help="Optional path to Adobe .cube file")
    args = ap.parse_args()

    table = None
    if args.table is not None:
        table = args.table.read_bytes()
    elif args.cube is not None:
        from nv65_table import pack_cube

        table = pack_cube(args.cube)

    res = parse_bin(args.bin.read_bytes(), table=table)
    if args.log is not None:
        res["log_check"] = verify_log_line(args.log.read_bytes(), res)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    if res["lut_check"] is not None:
        lc = res["lut_check"]
        if res["header"]["lut_status"] == 1 and not lc["table_hash_match"]:
            raise SystemExit("LUT65 hash mismatch")
        if lc["sample_mismatches"]:
            raise SystemExit(f"Sample mismatches: {lc['sample_mismatches']}")


if __name__ == "__main__":
    main()
