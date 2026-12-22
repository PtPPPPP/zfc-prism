"""Command-line interface for zfc-prism."""

from __future__ import annotations

import argparse
import importlib
import json
import pathlib
import shutil
import subprocess
import sys

from .container import extract_eg_from_container, rebuild_container_with_eg
from .loader.card_loader import (
    DEFAULT_RESIDENT_ID,
    ZfcLoaderConfig,
    build_card_patch,
    install_resident_loader,
)
from .loader.firmware_banner import install_firmware_banner, install_minimal_cave_probe
from .diagnostics import analyze_nor_boot
from .loader.nor_diag import install_nor_diag
from .loader.gyro_card import install_gyro_card
from .loader import gyro_rec, lv_lut, m9
from .loader.lut_combo import LV1_SOURCES, M9_SOURCES, compile_thumb_kernel, install_combo
from .plan import Plan
from .platform.zfc_181 import RESIDENT_CAVE_BASE, RESIDENT_CAVE_END, UPDATE_FILENAME, sha256
from .recon.probe_eg import run_recon
from .verify.static_gate import verify_build
from .wlcp import unpack_wlcp


def _cmd_verify_env(_args: argparse.Namespace) -> int:
    print(f"Python: {sys.version.split()[0]} ({sys.executable})")
    required_ok = True
    for mod, role in (
        ("keystone", "Thumb-2/ARM assembler (.[asm])"),
        ("capstone", "Disassembly gate (.[asm])"),
        ("unicorn", "CPU instruction emulation (.[verify])"),
        ("pytest", "Test runner (.[dev])"),
    ):
        try:
            m = importlib.import_module(mod)
            ver = getattr(m, "__version__", "installed")
            print(f"  [OK]      {mod:<10} {ver} -- {role}")
        except ImportError:
            print(f"  [MISSING] {mod:<10} -- {role}")
            required_ok = False

    for cmd, note in (
        ("arm-none-eabi-gcc", "Optional C payload compiler (13.2.1 recommended)"),
        ("wsl", "Windows Subsystem for Linux (for zfc-qemu port)"),
    ):
        found = shutil.which(cmd)
        print(f"  [{'FOUND' if found else 'ABSENT ':7}] {cmd:<18} {found or note}")

    if shutil.which("wsl"):
        try:
            out = subprocess.run(["wsl", "-l", "-q"], capture_output=True, timeout=5)
            distros = out.stdout.decode("utf-16-le", "replace").strip()
            print(f"  WSL distros: {distros or '(none installed yet -- see docs/QEMU-PORTING-PLAN.md)'}")
        except Exception:
            pass

    return 0 if required_ok else 1


def _cmd_recon(args: argparse.Namespace) -> int:
    fw_path = pathlib.Path(args.firmware)
    if not fw_path.exists():
        print(f"Firmware not found: {fw_path}", file=sys.stderr)
        return 2
    tables = pathlib.Path(args.tables) if args.tables else None
    zsamples = pathlib.Path(args.zero_samples) if args.zero_samples else None
    eg = extract_eg_from_container(
        fw_path.read_bytes(),
        tables_path=tables,
        zero_samples_path=zsamples,
        verify_stock_hash=not args.no_hash_check,
    )
    report = run_recon(eg, strict=not args.no_hash_check)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        out_path = pathlib.Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
        print(f"Wrote recon report to {out_path}")
    else:
        print(text)
    return 0


def _cmd_inspect_wlcp(args: argparse.Namespace) -> int:
    blob = pathlib.Path(args.file).read_bytes()
    patch = unpack_wlcp(blob)
    summary = {
        "resident_id": hex(patch.resident_id),
        "link_base": hex(patch.link_base),
        "tail_bytes": len(patch.tail),
        "relocs_count": len(patch.relocs),
        "edits_count": len(patch.edits),
        "init_offsets": [hex(x) for x in patch.init],
        "extra_sections": len(patch.extra),
    }
    print(json.dumps(summary, indent=2))
    return 0


def _load_stock_container_and_eg(args: argparse.Namespace) -> tuple[bytes, bytes]:
    fw_path = pathlib.Path(args.firmware)
    if not fw_path.exists():
        raise FileNotFoundError(f"Firmware not found: {fw_path}")
    raw = fw_path.read_bytes()
    tables = pathlib.Path(args.tables) if args.tables else None
    zsamples = pathlib.Path(args.zero_samples) if args.zero_samples else None
    eg = extract_eg_from_container(
        raw,
        tables_path=tables,
        zero_samples_path=zsamples,
        verify_stock_hash=not args.no_hash_check,
    )
    return raw, eg


def _write_eg_outputs(
    args: argparse.Namespace,
    stock_bin: bytes,
    out_eg: bytes,
    *,
    eg_filename: str,
    gate_spans: list[str] | int,
    extra_manifest: dict[str, object],
) -> None:
    """Write EG198581.BIN, raw EG module, offline container, and manifest.json."""
    tables = pathlib.Path(args.tables) if args.tables else None
    zsamples = pathlib.Path(args.zero_samples) if args.zero_samples else None
    rebuilt_bin = rebuild_container_with_eg(
        stock_bin, out_eg, tables_path=tables, zero_samples_path=zsamples
    )

    out_dir = pathlib.Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sd_update_path = out_dir / UPDATE_FILENAME
    eg_path = out_dir / eg_filename
    bin_path = out_dir / "Z_fc_0181.unkeyed_container.bin"
    (out_dir / "Z_fc_0181.bin").unlink(missing_ok=True)
    manifest_path = out_dir / "manifest.json"
    sd_update_path.write_bytes(out_eg)
    eg_path.write_bytes(out_eg)
    bin_path.write_bytes(rebuilt_bin)

    eg_digest = sha256(out_eg)
    manifest: dict[str, object] = {
        **extra_manifest,
        "sd_update_path": str(sd_update_path),
        "sd_update_filename": UPDATE_FILENAME,
        "sd_update_sha256": eg_digest,
        "sd_update_bytes": len(out_eg),
        "flash_instructions": (
            f"Copy ONLY {UPDATE_FILENAME} to the SD card root directory "
            f"(A:\\{UPDATE_FILENAME}). Do NOT copy Z_fc_*.bin."
        ),
        "eg_path": str(eg_path),
        "eg_sha256": eg_digest,
        "eg_bytes": len(out_eg),
        "container_path": str(bin_path),
        "container_sha256": sha256(rebuilt_bin),
        "container_bytes": len(rebuilt_bin),
        "static_gate": {"passed": True, "disassembled_spans": gate_spans},
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))


def _cmd_build_resident(args: argparse.Namespace) -> int:
    try:
        stock_bin, stock_eg = _load_stock_container_and_eg(args)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    cfg = ZfcLoaderConfig()
    cfg.require_flash_ready()
    if args.placement == "cave":
        plan = Plan(
            stock_eg,
            tail_base=RESIDENT_CAVE_BASE,
            cave_end=RESIDENT_CAVE_END,
            strict=not args.no_hash_check,
        )
    else:
        plan = Plan(stock_eg, strict=not args.no_hash_check)
    loader_syms = install_resident_loader(
        plan, cfg, telemetry_banner=bool(args.telemetry_banner)
    )
    loader_eg, report = plan.finish()
    gate = verify_build(loader_eg, report)
    if not gate.passed:
        print(f"Static gate failed: {gate.errors}", file=sys.stderr)
        return 1

    _write_eg_outputs(
        args,
        stock_bin,
        loader_eg,
        eg_filename="eg1985_018100_loader.bi",
        gate_spans=gate.disassembled_spans,
        extra_manifest={
            "qemu_verified": cfg.qemu_verified,
            "placement": args.placement,
            "telemetry_banner": bool(args.telemetry_banner),
            "loader_symbols": {k: hex(v) for k, v in loader_syms.items()},
        },
    )
    return 0


def _cmd_build_diag_card(args: argparse.Namespace) -> int:
    try:
        _, stock_eg = _load_stock_container_and_eg(args)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    features = [install_nor_diag]
    if not args.no_banner:
        features.insert(0, lambda p: install_firmware_banner(p, label="WL", value="DIAG"))

    blob, patch = build_card_patch(
        stock_eg,
        resident_id=DEFAULT_RESIDENT_ID,
        features=features,
        strict=not args.no_hash_check,
    )
    unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)

    out_path = pathlib.Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(blob)
    summary = {
        "out": str(out_path),
        "bytes": len(blob),
        "sha256": sha256(blob),
        "resident_id": hex(patch.resident_id),
        "relocs_count": len(patch.relocs),
        "edits_count": len(patch.edits),
        "init_offsets": [hex(x) for x in patch.init],
    }
    print(json.dumps(summary, indent=2))
    return 0


def _cmd_build_gyro_card(args: argparse.Namespace) -> int:
    try:
        _, stock_eg = _load_stock_container_and_eg(args)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    sample_count = int(args.samples)
    features = [lambda p: install_gyro_card(p, sample_count=sample_count, clocked=args.clocked)]
    if not args.no_banner:
        features.insert(0, lambda p: install_firmware_banner(p, label="WL", value="GYRO"))

    blob, patch = build_card_patch(
        stock_eg,
        resident_id=DEFAULT_RESIDENT_ID,
        features=features,
        strict=not args.no_hash_check,
    )
    unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)

    out_path = pathlib.Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(blob)
    summary = {
        "out": str(out_path),
        "bytes": len(blob),
        "sha256": sha256(blob),
        "resident_id": hex(patch.resident_id),
        "sample_count": sample_count,
        "record_size": 20 if args.clocked else 16,
        "relocs_count": len(patch.relocs),
        "edits_count": len(patch.edits),
        "init_offsets": [hex(x) for x in patch.init],
    }
    print(json.dumps(summary, indent=2))
    return 0


def _cmd_build_gyro_rec(args: argparse.Namespace) -> int:
    fw_path = pathlib.Path(args.firmware)
    if not fw_path.exists():
        print(f"Firmware not found: {fw_path}", file=sys.stderr)
        return 2
    raw = fw_path.read_bytes()
    if len(raw) == 35_021_690 and (
        args.no_hash_check or sha256(raw) == "cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"
    ):
        stock_eg = raw
    else:
        try:
            _, stock_eg = _load_stock_container_and_eg(args)
        except FileNotFoundError as exc:
            print(str(exc), file=sys.stderr)
            return 2

    max_samples = int(args.max_samples)
    i2c_base = int(args.i2c_base, 0)
    repo_root = pathlib.Path(__file__).resolve().parents[2]
    kernel, symbols = gyro_rec.compile_g1_kernel(repo_root / "src/media")

    blob, patch = build_card_patch(
        stock_eg,
        resident_id=DEFAULT_RESIDENT_ID,
        features=[lambda p: gyro_rec.install(p, kernel, symbols, max_samples=max_samples, i2c_base=i2c_base)],
        strict=not args.no_hash_check,
    )
    unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)

    out_path = pathlib.Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(blob)
    summary = {
        "out": str(out_path),
        "bytes": len(blob),
        "sha256": sha256(blob),
        "resident_id": hex(patch.resident_id),
        "max_samples": max_samples,
        "i2c_base": hex(i2c_base),
        "relocs_count": len(patch.relocs),
        "edits_count": len(patch.edits),
        "init_offsets": [hex(x) for x in patch.init],
    }
    print(json.dumps(summary, indent=2))
    return 0


def _cmd_build_probe(args: argparse.Namespace) -> int:
    try:
        stock_bin, stock_eg = _load_stock_container_and_eg(args)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    plan = Plan(
        stock_eg,
        tail_base=RESIDENT_CAVE_BASE,
        cave_end=RESIDENT_CAVE_END,
        strict=not args.no_hash_check,
    )
    probe_syms = install_minimal_cave_probe(plan, marker_char=args.marker)
    probe_eg, report = plan.finish()
    gate = verify_build(probe_eg, report)
    if not gate.passed:
        print(f"Static gate failed: {gate.errors}", file=sys.stderr)
        return 1

    _write_eg_outputs(
        args,
        stock_bin,
        probe_eg,
        eg_filename="eg1985_018100_probe.bi",
        gate_spans=gate.disassembled_spans,
        extra_manifest={
            "placement": "cave",
            "marker_addr": hex(probe_syms["marker_addr"]),
            "marker_char": args.marker,
            "hook_addr": hex(probe_syms["hook_addr"]),
            "hook_size": probe_syms["hook_size"],
        },
    )
    return 0


def _cmd_analyze_nor(args: argparse.Namespace) -> int:
    try:
        nor = pathlib.Path(args.nor).read_bytes()
        diag = pathlib.Path(args.diag).read_text(encoding="ascii") if args.diag else None
        report = analyze_nor_boot(nor, diag_text=diag)
    except (OSError, ValueError) as exc:
        print(f"analyze-nor: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if diag is not None and not report["diag"]["consistent"] else 0


def _cmd_build_lut_card(args: argparse.Namespace) -> int:
    if args.adaptive and args.mode != "m9":
        print("--adaptive requires --mode m9", file=sys.stderr)
        return 2
    if (args.presets or args.slots) and args.mode != "m11":
        print("--presets and --slots require --mode m11", file=sys.stderr)
        return 2
    fw_path = pathlib.Path(args.firmware)
    if not fw_path.exists():
        print(f"Firmware not found: {fw_path}", file=sys.stderr)
        return 2
    raw = fw_path.read_bytes()
    if len(raw) == 35_021_690 and (args.no_hash_check or sha256(raw) == "cd47efc126ce5e4ce98fe95bcfe30089a07e86d7f256a4eb0df2f6bc6e9233e3"):
        stock_eg = raw
    else:
        try:
            _, stock_eg = _load_stock_container_and_eg(args)
        except FileNotFoundError as exc:
            print(str(exc), file=sys.stderr)
            return 2

    repo_root = pathlib.Path(__file__).resolve().parents[2]
    media_dir = repo_root / "src/media"
    if args.mode in ("combo", "m9", "m10", "m11"):
        m9_kernel, m9_syms = compile_thumb_kernel(
            media_dir, M9_SOURCES, "m9_call", ("m9_init", "m9_done", "m9_bind", "m9_start", "m9_export"),
            adaptive=args.adaptive or args.mode in ("m10", "m11"), ml=args.mode in ("m10", "m11"),
        )
    if args.mode in ("combo", "lv1", "m11"):
        lv_kernel, lv_syms = compile_thumb_kernel(
            media_dir, LV1_SOURCES, "lv_hook", ("lv_init", "lv_hook", "lv_export")
        )
    if args.mode == "m11":
        from .loader.m11 import M11_SOURCES, install_m11

        m11_kernel, m11_syms = compile_thumb_kernel(
            media_dir, M11_SOURCES, "m11_init", ("m11_init", "m11_register_widget", "m11_page_open", "m11_on_key")
        )

    if args.mode == "m11":
        features = [lambda p: install_m11(p, m9_kernel, m9_syms, lv_kernel, lv_syms, m11_kernel, m11_syms)]
    elif args.mode == "combo":
        features = [lambda p: install_combo(p, m9_kernel, m9_syms, lv_kernel, lv_syms)]
    elif args.mode in ("m9", "m10"):
        features = [lambda p: m9.install(p, m9_kernel, m9_syms)]
    else:
        features = [lambda p: lv_lut.install(p, lv_kernel, lv_syms)]

    blob, patch = build_card_patch(
        stock_eg,
        resident_id=DEFAULT_RESIDENT_ID,
        features=features,
        strict=not args.no_hash_check,
    )
    unpack_wlcp(blob, expected_resident_id=DEFAULT_RESIDENT_ID)

    out_dir = pathlib.Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    wl_path = out_dir / "WL.PAT"
    wl_path.write_bytes(blob)

    files_meta: dict[str, dict[str, object]] = {
        "WL.PAT": {"path": str(wl_path), "bytes": len(blob), "sha256": sha256(blob)}
    }

    if args.cube or args.presets or args.slots:
        tools_dir = str(repo_root / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        try:
            import fit_liveview_lut
            import nv65_table
        except ImportError as exc:
            print(f"--cube/--presets/--slots requires numpy/tools ({exc})", file=sys.stderr)
            return 2

    if args.mode == "m11" and (args.presets or args.slots):
        import tempfile
        from .presets import (
            BUILTIN_PRESETS,
            PRESET_LABELS_ZH,
            generate_preset_cube_array,
            pack_lut_cfg,
            pack_lut_names,
            sanitize_name,
            write_cube,
        )

        def _resolve_cmat_flags(lv_ver: int, lv_ref_p: pathlib.Path | None) -> int:
            if args.cmat_flags is not None:
                return int(args.cmat_flags)
            if lv_ver == 2 and lv_ref_p is not None:
                ref_info = fit_liveview_lut.inspect_ref(lv_ref_p.read_bytes())
                if ref_info.get("cmat_seen", 0) > 0:
                    return 9
            return 0

        slot_names: list[str] = []
        with tempfile.TemporaryDirectory(prefix="m11-cubes-") as td:
            td_path = pathlib.Path(td)
            cube_items: list[tuple[str, pathlib.Path]] = []
            if args.presets:
                for idx in range(len(BUILTIN_PRESETS)):
                    name, title, arr = generate_preset_cube_array(idx)
                    cpath = write_cube(td_path / f"preset_{idx+1:02d}.cube", title, arr)
                    cube_items.append((PRESET_LABELS_ZH[idx], cpath))
            else:
                if len(args.slots) > 16:
                    print("--slots supports at most 16 .cube files", file=sys.stderr)
                    return 2
                for idx, raw_p in enumerate(args.slots, 1):
                    cpath = pathlib.Path(raw_p)
                    if not cpath.exists():
                        print(f".cube file not found: {cpath}", file=sys.stderr)
                        return 2
                    cube_items.append((sanitize_name(cpath.stem.upper().replace("_", " ")), cpath))

            for idx, (name, cpath) in enumerate(cube_items, 1):
                slot_names.append(name)
                lut_name = f"LUT{idx:02d}.BIN"
                lut_bytes = nv65_table.pack_cube(cpath)
                lut_path = out_dir / lut_name
                lut_path.write_bytes(lut_bytes)
                files_meta[lut_name] = {"path": str(lut_path), "bytes": len(lut_bytes), "sha256": sha256(lut_bytes), "name": name}
                if not args.no_lvlut:
                    lvl_name = f"LVL{idx:02d}.BIN"
                    lv_ver = int(args.lv_version) if args.lv_version is not None else 2
                    lv_ref_p = pathlib.Path(args.lv_ref) if args.lv_ref else None
                    eff_cmat_flags = _resolve_cmat_flags(lv_ver, lv_ref_p)
                    lvl_bytes, lv_metrics = fit_liveview_lut.fit_cube_to_lvlut(
                        cpath,
                        version=lv_ver,
                        cmat_flags=eff_cmat_flags,
                        ref_path=lv_ref_p,
                    )
                    lvl_path = out_dir / lvl_name
                    lvl_path.write_bytes(lvl_bytes)
                    files_meta[lvl_name] = {"path": str(lvl_path), "bytes": len(lvl_bytes), "sha256": sha256(lvl_bytes), "fit_metrics": lv_metrics}

        nam_bytes = pack_lut_names(slot_names)
        nam_path = out_dir / "LUTNAM.BIN"
        nam_path.write_bytes(nam_bytes)
        files_meta["LUTNAM.BIN"] = {"path": str(nam_path), "bytes": len(nam_bytes), "sha256": sha256(nam_bytes)}

        cfg_bytes = pack_lut_cfg(1 if slot_names else 0, 0 if args.no_lvlut else 1)
        cfg_path = out_dir / "LUTCFG.BIN"
        cfg_path.write_bytes(cfg_bytes)
        files_meta["LUTCFG.BIN"] = {"path": str(cfg_path), "bytes": len(cfg_bytes), "sha256": sha256(cfg_bytes)}
    elif args.cube:
        cube_path = pathlib.Path(args.cube)
        if not cube_path.exists():
            print(f".cube file not found: {cube_path}", file=sys.stderr)
            return 2
        if args.mode in ("combo", "m9", "m10", "m11"):
            lut65_bytes = nv65_table.pack_cube(cube_path)
            lut65_path = out_dir / "LUT65.BIN"
            lut65_path.write_bytes(lut65_bytes)
            files_meta["LUT65.BIN"] = {
                "path": str(lut65_path),
                "bytes": len(lut65_bytes),
                "sha256": sha256(lut65_bytes),
            }
        if args.mode in ("combo", "lv1", "m11") and not args.no_lvlut:
            lv_ver = int(args.lv_version) if args.lv_version is not None else (2 if args.mode == "m11" else 1)
            lv_ref_p = pathlib.Path(args.lv_ref) if args.lv_ref else None
            if args.cmat_flags is not None:
                eff_cmat_flags = int(args.cmat_flags)
            elif lv_ver == 2 and lv_ref_p is not None and fit_liveview_lut.inspect_ref(lv_ref_p.read_bytes()).get("cmat_seen", 0) > 0:
                eff_cmat_flags = 9
            else:
                eff_cmat_flags = 0
            lvlut_bytes, lv_metrics = fit_liveview_lut.fit_cube_to_lvlut(
                cube_path,
                version=lv_ver,
                cmat_flags=eff_cmat_flags,
                ref_path=lv_ref_p,
            )
            lvlut_path = out_dir / "LVLUT.BIN"
            lvlut_path.write_bytes(lvlut_bytes)
            files_meta["LVLUT.BIN"] = {
                "path": str(lvlut_path),
                "bytes": len(lvlut_bytes),
                "sha256": sha256(lvlut_bytes),
                "fit_metrics": lv_metrics,
            }

    manifest = {
        "mode": args.mode,
        **({"experimental": "parallel-ml"} if args.mode=="m10" else
           {"experimental": "adaptive-m9"} if args.adaptive else {}),
        "resident_id": hex(patch.resident_id),
        "relocs_count": len(patch.relocs),
        "edits_count": len(patch.edits),
        "init_count": len(patch.init),
        "files": files_meta,
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="zfc-prism", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_env = sub.add_parser("verify-env", help="Check local toolchain and emulation dependencies")
    p_env.set_defaults(func=_cmd_verify_env)

    p_rec = sub.add_parser("recon", help="Run read-only static reconnaissance on Z_fc_0181.bin")
    p_rec.add_argument("--firmware", required=True, help="Path to official Z_fc_0181.bin")
    p_rec.add_argument("--tables", help="Optional path to XOR tables JSON")
    p_rec.add_argument("--zero-samples", help="Optional path to zero-samples JSON")
    p_rec.add_argument("--out", help="Optional output JSON report path")
    p_rec.add_argument("--no-hash-check", action="store_true", help="Skip strict C 1.81 hash check")
    p_rec.set_defaults(func=_cmd_recon)

    p_wl = sub.add_parser("inspect-wlcp", help="Validate and inspect a WLCP v2 card patch file")
    p_wl.add_argument("file", help="Path to WL.PAT")
    p_wl.set_defaults(func=_cmd_inspect_wlcp)

    p_res = sub.add_parser("build-resident", help="Build flashable WLCP v2 resident loader EG and Nikon container")
    p_res.add_argument("--firmware", required=True, help="Path to official Z_fc_0181.bin")
    p_res.add_argument("--tables", help="Optional path to XOR tables JSON")
    p_res.add_argument("--zero-samples", help="Optional path to zero-samples JSON")
    p_res.add_argument("--no-hash-check", action="store_true", help="Skip strict C 1.81 hash check")
    p_res.add_argument(
        "--placement",
        choices=("cave", "append"),
        default="cave",
        help="Where to place resident loader code/data: 7 MiB DRAM zero cave (default) or NOR tail append",
    )
    p_res.add_argument(
        "--telemetry-banner",
        action="store_true",
        help="Embed live InitTask/SD/WLCP telemetry rows on Setup -> Firmware version page",
    )
    p_res.add_argument("--out-dir", required=True, help="Output directory for loader EG, container, and manifest")
    p_res.set_defaults(func=_cmd_build_resident)

    p_diag = sub.add_parser("build-diag-card", help="Build read-only Step 3 NOR boot dump + IMU diagnostic WL.PAT")
    p_diag.add_argument("--firmware", required=True, help="Path to official Z_fc_0181.bin")
    p_diag.add_argument("--tables", help="Optional path to XOR tables JSON")
    p_diag.add_argument("--zero-samples", help="Optional path to zero-samples JSON")
    p_diag.add_argument("--no-hash-check", action="store_true", help="Skip strict C 1.81 hash check")
    p_diag.add_argument(
        "--no-banner",
        action="store_true",
        help="Omit [WL] DIAG banner edit (use with --telemetry-banner resident firmware)",
    )
    p_diag.add_argument("--out", required=True, help="Output WL.PAT file path (e.g. outputs/card/ZFC/WL.PAT)")
    p_diag.set_defaults(func=_cmd_build_diag_card)

    p_gyro = sub.add_parser(
        "build-gyro-card",
        help="Build Phase 3B QEMU startup 6-axis ICM-42605 sampler WL.PAT (A:\\ZFC\\GYRO.BIN)",
    )
    p_gyro.add_argument("--firmware", required=True, help="Path to official Z_fc_0181.bin")
    p_gyro.add_argument("--tables", help="Optional path to XOR tables JSON")
    p_gyro.add_argument("--zero-samples", help="Optional path to zero-samples JSON")
    p_gyro.add_argument("--no-hash-check", action="store_true", help="Skip strict C 1.81 hash check")
    p_gyro.add_argument("--samples", default="8", help="Number of indexed samples to capture (default: 8)")
    p_gyro.add_argument("--clocked", action="store_true",
                        help="Write GYRO.TS6 with a 64-bit counter reading before each I2C read")
    banner = p_gyro.add_mutually_exclusive_group()
    banner.add_argument("--no-banner", dest="no_banner", action="store_true",
                        help="Use the resident telemetry banner (default for the archived resident)")
    banner.add_argument("--banner", dest="no_banner", action="store_false",
                        help="Add a card banner for a resident without a telemetry banner")
    p_gyro.set_defaults(no_banner=True)
    p_gyro.add_argument("--out", required=True, help="Output WL.PAT file path (e.g. outputs/card/ZFC/WL.PAT)")
    p_gyro.set_defaults(func=_cmd_build_gyro_card)

    p_grec = sub.add_parser(
        "build-gyro-rec",
        help="Build Phase 3B recording-lifecycle ICM-42605 gyro WL.PAT (A:\\ZFC\\GYRO.TS6)",
    )
    p_grec.add_argument("--firmware", required=True, help="Path to Z_fc_0181.bin or raw stock EG (.bi)")
    p_grec.add_argument("--tables", help="Optional path to XOR tables JSON")
    p_grec.add_argument("--zero-samples", help="Optional path to zero-samples JSON")
    p_grec.add_argument("--no-hash-check", action="store_true", help="Skip strict C 1.81 hash check")
    p_grec.add_argument("--max-samples", default=str(gyro_rec.DEFAULT_MAX_SAMPLES), help="Private DRAM ring capacity (default: 4096)")
    p_grec.add_argument("--i2c-base", default=hex(gyro_rec.DEFAULT_I2C_BASE), help="I2C MMIO base address (default: 0x2C019000)")
    p_grec.add_argument("--out", required=True, help="Output WL.PAT file path (e.g. outputs/phase3/gyro-rec/G1.wlcp)")
    p_grec.set_defaults(func=_cmd_build_gyro_rec)

    p_probe = sub.add_parser(
        "build-probe",
        help="Build minimal 2-in-1 hardware diagnostic probe ('C'->'Z' + pure cave passthrough)",
    )
    p_probe.add_argument("--firmware", required=True, help="Path to official Z_fc_0181.bin")
    p_probe.add_argument("--tables", help="Optional path to XOR tables JSON")
    p_probe.add_argument("--zero-samples", help="Optional path to zero-samples JSON")
    p_probe.add_argument("--no-hash-check", action="store_true", help="Skip strict C 1.81 hash check")
    p_probe.add_argument("--marker", default="Z", help="Single ASCII replacement for 'C' label (default: Z)")
    p_probe.add_argument("--out-dir", required=True, help="Output directory for probe EG, container, and manifest")
    p_probe.set_defaults(func=_cmd_build_probe)

    p_an = sub.add_parser("analyze-nor", help="Analyze dumped 128 KiB NORBOOT.BIN (and optional DIAG.TXT)")
    p_an.add_argument("--nor", required=True, help="Path to NORBOOT.BIN (131072 bytes)")
    p_an.add_argument("--diag", help="Optional path to DIAG.TXT")
    p_an.set_defaults(func=_cmd_analyze_nor)

    p_lut = sub.add_parser(
        "build-lut-card",
        help="Build unified/standalone Phase 3C WL.PAT and optional LUT65.BIN / LVLUT.BIN from Adobe .cube",
    )
    p_lut.add_argument("--firmware", required=True, help="Path to Z_fc_0181.bin or raw stock EG (.bi)")
    p_lut.add_argument("--tables", help="Optional path to XOR tables JSON")
    p_lut.add_argument("--zero-samples", help="Optional path to zero-samples JSON")
    p_lut.add_argument("--no-hash-check", action="store_true", help="Skip strict C 1.81 hash check")
    p_lut.add_argument("--out-dir", required=True, help="Output directory for WL.PAT, LUT files, and manifest.json")
    p_lut.add_argument("--mode", choices=("combo", "m9", "m10", "m11", "lv1"), default="combo", help="Card mode (default: combo). m11 adds 16-slot selector + M10 + LV1")
    p_lut.add_argument("--adaptive", action="store_true",
                       help="Offline experimental M9 chroma row cache (requires --mode m9)")
    p_lut.add_argument("--cube", help="Optional Adobe .cube file to compile into LUT65.BIN / LVLUT.BIN")
    p_lut.add_argument("--presets", action="store_true", help="Pack 8 built-in film presets into LUT01..08.BIN / LVL01..08.BIN (requires --mode m11)")
    p_lut.add_argument("--slots", nargs="+", help="Pack 1..16 custom .cube files into LUT01..nn.BIN / LVL01..nn.BIN (requires --mode m11)")
    p_lut.add_argument("--no-lvlut", action="store_true", help="Omit LVLUT.BIN / LVLxx.BIN even when --cube/--presets/--slots is passed")
    p_lut.add_argument("--lv-version", type=int, choices=(1, 2), default=None, help="LVLUT format version (default: 2 for m11, 1 otherwise)")
    p_lut.add_argument("--lv-ref", help="Optional verified camera LVREF.BIN (LVR1/LVR2) to calibrate chroma33/CMAT")
    p_lut.add_argument("--cmat-flags", type=int, default=None, help="LVL2 CMAT bitmask (default: 9 when --lv-ref confirms cmat_seen>0, else 0; 1=slot0, 8=compose)")
    p_lut.set_defaults(func=_cmd_build_lut_card)

    args = ap.parse_args(argv)
    return args.func(args)
