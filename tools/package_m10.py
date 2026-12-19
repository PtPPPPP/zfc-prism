"""Package only the verified M10 bytes and offline audit material. No device access."""
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/phase4/m10"
ZIP = OUT / "M10-review.zip"
EXPECTED_BYTES = 2_057_296
EXPECTED_SHA = "0ef7913002b17d1a1807607fe6ca9feb09b5caaeb620049ea67b9f3e5cdb4a55"
EXPECTED_SCENARIOS = ("no-lut", "multi-cube", "identity", "m-cube", "l-identity")


def digest(b: bytes) -> str:
    return sha256(b).hexdigest()


def main() -> None:
    module = OUT / "M10.wlcp"
    blob = module.read_bytes()
    h = digest(blob)
    assert len(blob) == EXPECTED_BYTES, f"Unexpected M10.wlcp size: {len(blob)}"
    assert h == EXPECTED_SHA, f"Unexpected M10.wlcp SHA-256: {h}"
    assert blob == (OUT / "cli/ZFC/WL.PAT").read_bytes(), "cli/ZFC/WL.PAT differs from M10.wlcp"

    static = json.loads((OUT / "static.json").read_text())
    qc = json.loads((OUT / "qemu-complete.json").read_text())
    rb = json.loads((OUT / "readback.json").read_text())
    mmu = json.loads((OUT / "mmu.json").read_text())
    cli_info = json.loads((OUT / "cli.log").read_text())

    assert static["bytes"] == len(blob) and static["sha256"] == h
    assert qc["wlcp_sha256"] == h
    assert mmu["wlcp_sha256"] == h
    assert cli_info["files"]["WL.PAT"]["sha256"] == h
    assert cli_info["files"]["WL.PAT"]["bytes"] == len(blob)

    assert mmu["startup"] == "S=01\r\n"
    for pool_id in ("8", "9", "16"):
        p = mmu["pools"][pool_id]
        assert p["attributes"] == "0x14422" and p["aliases"] == 0, (pool_id, p)

    scenarios = qc["scenarios"]
    assert [s["label"] for s in scenarios] == list(EXPECTED_SCENARIOS)
    assert len({s["lang"] for s in scenarios}) >= 3
    total_published = 0
    for s in scenarios:
        assert s["copy_reject"] == 0 and s["unmodeled"] == 0, s["label"]
        if s["label"] == "no-lut":
            assert s["er"] == "0x4d392000" and s["header"]["published_m"] == 0
            assert s["lut_check"] is None
            assert all(sh["pri_calls"] == [] for sh in s["shots"])
        else:
            assert s["er"] == "0x4d391002" and s["header"]["published_m"] == 2
            lc = s["lut_check"]
            assert lc["table_hash_match"] is True and lc["sample_mismatches"] == 0 and lc["samples_checked"] == 256
            total_published += s["header"]["published_m"]
            recs = s["records"]
            assert len(recs) == 2
            assert recs[0]["status"] == 1 and recs[0]["ml"]["pool"] == 8 and recs[0]["ml"]["joined"] == 1
            assert (recs[0]["before"], recs[0]["after"], recs[0]["returned"]) == (3, 2, 3)
            assert recs[1]["status"] == 1 and recs[1]["ml"]["pool"] == 16 and recs[1]["ml"]["joined"] == 1
            assert (recs[1]["before"], recs[1]["after"], recs[1]["returned"]) == (6, 5, 6)
            for r in recs:
                ml = r["ml"]
                assert ml["caller_rows"] + ml["helper_rows"] == ml["height"]
                assert r["error"] == 0 and r["ownership"] == 2
            for shot_info in s["shots"]:
                if shot_info["w"] in (4176, 5568):
                    assert shot_info["pri_calls"] == [[0, 40], [0, 0]], shot_info
                else:
                    assert shot_info["pri_calls"] == [], shot_info
    assert total_published == 8

    assert len(rb) == 5
    assert [e["scenario"] for e in rb] == list(EXPECTED_SCENARIOS)
    for e in rb:
        assert e["input_sha256"] == h and e["status"] == "S=01\r\n"
        if e["scenario"] != "no-lut":
            lc = e["report"]["lut_check"]
            assert lc["table_hash_match"] is True and lc["sample_mismatches"] == 0 and lc["samples_checked"] == 256

    assert (OUT / "suite.status").read_text().strip() == "0", "pytest suite failed"
    tree = ElementTree.parse(OUT / "suite.xml")
    tests = tree.findall(".//testcase")
    failures = tree.findall(".//failure")
    errors = tree.findall(".//error")
    skipped_nodes = tree.findall(".//skipped")
    assert not failures and not errors, f"pytest had {len(failures)} failures, {len(errors)} errors"
    focused = [t.get("name") for t in tests if t.get("classname", "").endswith("test_m9")]
    skipped = [
        {
            "classname": t.get("classname"),
            "name": t.get("name"),
            "message": sk.get("message", ""),
        }
        for t in tests
        for sk in t.findall("skipped")
    ]
    passed = len(tests) - len(skipped_nodes)

    tests_report = {
        "wlcp_sha256": h,
        "total": len(tests),
        "passed": passed,
        "skipped": len(skipped_nodes),
        "failed": 0,
        "errors": 0,
        "focused_test_m9_count": len(focused),
        "focused_test_m9": focused,
        "skipped_details": skipped,
        "suite_xml_sha256": digest((OUT / "suite.xml").read_bytes()),
        "qemu_scenarios": len(scenarios),
        "qemu_languages": sorted({s["lang"] for s in scenarios}),
        "qemu_published_total": total_published,
        "scope": "Offline static, Unicorn, and simulated QEMU input/clock/completion only. Zero real-hardware verification.",
    }
    (OUT / "tests.json").write_text(json.dumps(tests_report, indent=2, ensure_ascii=False) + "\n")

    payload: dict[str, bytes] = {module.name: blob}
    for name in (
        "static.json",
        "qemu-complete.json",
        "readback.json",
        "mmu.json",
        "cli.log",
        "targeted.log",
        "tests.json",
    ):
        payload[f"evidence/{name}"] = (OUT / name).read_bytes()

    for rel in (
        "docs/PHASE4-M10-REVIEW.md",
        "docs/M10-CHECKLIST.md",
        "docs/M10-HANDOFF.md",
        "docs/M9-ADAPTIVE.md",
        "src/media/m10.h",
        "src/media/m9.c",
        "src/media/m9_adaptive.h",
        "src/media/ml_row.S",
        "src/media/nv65.S",
        "src/media/nv65_adaptive.S",
        "src/media/nv65_v2.S",
        "src/media/m8_row.S",
        "src/media/probe_ml.c",
        "src/media/dma640_clean.S",
        "src/zfc_prism/loader/m9.py",
        "src/zfc_prism/loader/lut_combo.py",
        "src/zfc_prism/cli.py",
        "tests/test_m9.py",
        "tools/build_m9.py",
        "tools/read_m9.py",
        "tools/verify_m9_qemu.py",
        "tools/package_m10.py",
    ):
        payload[rel] = (ROOT / rel).read_bytes()

    assert h.encode() in payload["docs/PHASE4-M10-REVIEW.md"], "Review doc missing M10.wlcp SHA-256"
    assert not any(k.lower().endswith((".bin", ".pat", ".bi", ".jpg", ".elf")) for k in payload), "Forbidden binary inside review ZIP"

    payload["SHA256SUMS"] = "".join(
        f"{digest(data)}  {name}\n" for name, data in sorted(payload.items())
    ).encode()

    with ZipFile(ZIP, "w") as zf:
        for name, data in sorted(payload.items()):
            info = ZipInfo(name, (2026, 12, 19, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            zf.writestr(info, data, compress_type=ZIP_DEFLATED)

    with ZipFile(ZIP) as zf:
        assert zf.testzip() is None
        assert set(zf.namelist()) == set(payload)
        assert all(zf.read(k) == v for k, v in payload.items())

    line = f"{digest(ZIP.read_bytes())}  {ZIP.name}\n"
    ZIP.with_suffix(".zip.sha256").write_text(line)
    print(line, end="")


if __name__ == "__main__":
    main()
