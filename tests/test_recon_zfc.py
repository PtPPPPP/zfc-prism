"""Read-only reconnaissance regression test against local official Z_fc_0181.bin."""

from __future__ import annotations

import pathlib

import pytest

from zfc_prism.container import extract_eg_from_container
from zfc_prism.platform.zfc_181 import CONTAINER_NAME
from zfc_prism.recon.probe_eg import run_recon

ROOT = pathlib.Path(__file__).resolve().parent.parent
FW_PATH = ROOT / "inputs" / CONTAINER_NAME


def test_optional_official_zfc_recon() -> None:
    if not FW_PATH.exists():
        pytest.skip(f"Official {CONTAINER_NAME} not placed in {FW_PATH}; skipping hardware-image recon")

    # Zero-external-tables self-contained decode using built-in zfc_181_zero_samples.json
    eg = extract_eg_from_container(FW_PATH.read_bytes(), verify_stock_hash=True)
    report = run_recon(eg, strict=True)

    assert report["scatter"] is not None
    assert report["dram_mirror"]["matches_expeed6_7mb_mirror"] is True
    assert report["anchors"]["slowmo_limit_ms"] == 180_000
    assert report["imu_probe"]["imu_hook_site"]["matches_expected"] is True
    assert report["wlcp_symbols"]["all_verified"] is True
    assert report["ptp_service_table"]["matches_94fd_94fe_94ff"] is True
