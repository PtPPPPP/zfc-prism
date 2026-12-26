"""Synthetic movie LV callers on the shared Direct-ISP pipeline."""
import struct
import numpy as np
import pytest

from build_m18 import OUT, ROOT
from pc_sim_m16 import run_arm_np3_preview, make_test_scene
from zfc_prism.host.np3_yf4 import parse_direct_isp_yf4
from zfc_prism.host.video_curves import NAMES, preset
from zfc_prism.loader.lut_combo import compile_thumb_kernel


@pytest.fixture(scope="module")
def kernel():
    return compile_thumb_kernel(ROOT/"src/media", ("cloud_np3.c",), "np3_mipu_hook",
                                ("np3_scan_slots", "np3_select_slot", "np3_mipu_hook"),
                                no_jump_tables=True)


@pytest.mark.parametrize("slot,name", list(enumerate(NAMES, 1)))
def test_curves(slot, name, kernel):
    path = OUT / "np3" / f"V{slot:02}.YF4"
    blob = path.read_bytes()
    assert len(blob) == 1024 and blob == preset(name)
    info = parse_direct_isp_yf4(blob)
    assert info["name"] == name and info["has_rg01"] and info["has_hs01"]
    for offset, length, white in [(520, 65, 4095), (124, 17, 4096)]:
        for channel in range(3):
            row = struct.unpack_from(f"<{length}H", blob, offset+2*length*channel)
            assert row[0] == 0 and row[-1] == white
            assert all(a < b for a, b in zip(row, row[1:]))
    for site in (0x100C9784, 0x100C98BE, 0x100C98CE, 0x100C9C9A, 0x100C9CAE):
        report, rgb = run_arm_np3_preview(*kernel, path, caller=site+5)
        assert report["stock_restore_exact"] and report["pc_restored_to"] == 3
        assert not np.array_equal(rgb, make_test_scene())
        if slot == 4:
            assert info["bw"] and not any(info["y2c_q10"])
            assert not np.any(np.ptp(rgb, axis=2))
