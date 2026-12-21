"""Built-in 33^3 photographic film LUT presets and M11 multi-slot metadata packers."""
from __future__ import annotations

from pathlib import Path
import struct

import numpy as np

LUTCFG_MAGIC = 0x3146434C  # 'LCF1'
LUTCFG_BYTES = 64
LUTNAM_BYTES = 512
M11K_MAGIC = 0x4B31314D  # 'M11K'
M11K_BYTES = 1024
M11K_CAP = 60
MAX_SLOTS = 16
NAME_STRIDE = 32

M11K_ACTIONS = {
    1: "SLOT_SWITCH",
    2: "LV_TOGGLE",
    3: "PASS_OPEN_OTHER",
    4: "PASS_EXIT_KEY",
    5: "AUTO_CLOSE_PAGE_LEFT",
    6: "LOCKED_BUSY",
    7: "PAGE_OPEN",
    8: "WIDGET_REG",
}

M11K_REASONS = {
    0: "NONE",
    1: "EXIT_KEY",
    2: "PAGE_LEFT",
}


def checksum(words: tuple[int, ...] | list[int]) -> int:
    h = 0
    for w in words:
        h = ((h * 33) ^ w) & 0xFFFFFFFF
    return h


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _s_curve(x: np.ndarray, strength: float) -> np.ndarray:
    """Gentle photographic S-curve around 0.5 with zero clipping."""
    s = 0.5 + 0.5 * np.tanh((x - 0.5) * strength) / np.tanh(0.5 * strength)
    return np.clip(s, 0.0, 1.0)


def _adjust_sat(rgb: np.ndarray, factor: float) -> np.ndarray:
    luma = 0.2126 * rgb[..., 0:1] + 0.7152 * rgb[..., 1:2] + 0.0722 * rgb[..., 2:3]
    return np.clip(luma + (rgb - luma) * factor, 0.0, 1.0)


def _split_tone(
    rgb: np.ndarray,
    shadow_rgb: tuple[float, float, float],
    high_rgb: tuple[float, float, float],
    mid_rgb: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> np.ndarray:
    luma = 0.2126 * rgb[..., 0:1] + 0.7152 * rgb[..., 1:2] + 0.0722 * rgb[..., 2:3]
    sw = (1.0 - _smoothstep(0.0, 0.55, luma))
    hw = _smoothstep(0.45, 1.0, luma)
    mw = 1.0 - sw - hw
    shift = (
        sw * np.array(shadow_rgb, dtype=np.float64)
        + mw * np.array(mid_rgb, dtype=np.float64)
        + hw * np.array(high_rgb, dtype=np.float64)
    )
    return np.clip(rgb + shift, 0.0, 1.0)


def _identity_grid(size: int = 33) -> np.ndarray:
    axis = np.linspace(0.0, 1.0, size, dtype=np.float64)
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    return np.stack([r, g, b], axis=-1)


def _preset_warm33(rgb: np.ndarray) -> np.ndarray:
    """Matches the hardware-verified test_warm33.cube transform."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    ro = np.clip(0.90 * r + 0.08 * g + 0.06, 0.0, 1.0)
    go = np.clip(0.95 * g + 0.03 * (1.0 - b), 0.0, 1.0)
    bo = np.clip(0.84 * b + 0.06 * g, 0.0, 1.0)
    return np.stack([ro, go, bo], axis=-1)


def _preset_classic_neg(rgb: np.ndarray) -> np.ndarray:
    """Fuji-inspired warm amber highlights, cool cyan-green shadows, punchy film contrast."""
    out = _s_curve(rgb, 2.35)
    out = _adjust_sat(out, 0.88)
    out = _split_tone(out, (-0.030, 0.015, 0.020), (0.040, 0.010, -0.040), (0.008, 0.002, -0.008))
    # Subtle red richness and lifted toe
    out[..., 0] = np.clip(out[..., 0] * 1.03, 0.0, 1.0)
    out = np.clip(0.018 + out * 0.968, 0.0, 1.0)
    return out


def _preset_portra_400(rgb: np.ndarray) -> np.ndarray:
    """Natural portrait film: soft highlight roll-off, clean neutral-warm skin tones."""
    out = _s_curve(rgb, 1.65)
    out = _adjust_sat(out, 0.92)
    out = _split_tone(out, (-0.008, 0.005, 0.012), (0.022, 0.012, -0.018), (0.010, 0.004, -0.006))
    # Gentle highlight roll-off
    out = np.clip(0.015 + out * (0.975 - 0.03 * out * out), 0.0, 1.0)
    return out


def _preset_kodachrome(rgb: np.ndarray) -> np.ndarray:
    """Classic slide film: crisp shadows, rich reds/golds, restrained blues."""
    out = _s_curve(rgb, 2.55)
    r, g, b = out[..., 0], out[..., 1], out[..., 2]
    ro = np.clip(r * 1.04 + 0.02 * (r - g), 0.0, 1.0)
    go = np.clip(g * 1.00 + 0.01 * (r - b), 0.0, 1.0)
    bo = np.clip(b * 0.94 - 0.01 * (r - g), 0.0, 1.0)
    out = np.stack([ro, go, bo], axis=-1)
    out = _split_tone(out, (-0.015, -0.005, 0.008), (0.030, 0.012, -0.025))
    return out


def _preset_teal_orange(rgb: np.ndarray) -> np.ndarray:
    """Cinema teal-orange separation with balanced midtone skin protection."""
    out = _s_curve(rgb, 2.20)
    out = _adjust_sat(out, 1.06)
    out = _split_tone(out, (-0.048, 0.020, 0.055), (0.055, 0.015, -0.055), (0.012, -0.002, -0.010))
    return out


def _preset_velvia(rgb: np.ndarray) -> np.ndarray:
    """Vivid landscape reversal film: deep saturation and sparkling contrast."""
    out = _s_curve(rgb, 2.40)
    out = _adjust_sat(out, 1.32)
    out = _split_tone(out, (-0.010, 0.000, 0.018), (0.016, 0.008, -0.010))
    return out


def _preset_trix_bw(rgb: np.ndarray) -> np.ndarray:
    """High-contrast monochrome film inspired by Tri-X 400 (red-orange filter bias)."""
    y = 0.33 * rgb[..., 0] + 0.52 * rgb[..., 1] + 0.15 * rgb[..., 2]
    y = _s_curve(y, 2.85)
    y = np.clip(0.012 + y * 0.976, 0.0, 1.0)
    return np.stack([y, y, y], axis=-1)


def _preset_matte_film(rgb: np.ndarray) -> np.ndarray:
    """Faded matte film: lifted blacks, soft pastel highlights, gentle warmth."""
    out = _s_curve(rgb, 1.50)
    out = _adjust_sat(out, 0.80)
    out = 0.065 + out * 0.865
    out = _split_tone(out, (-0.005, 0.008, 0.014), (0.028, 0.016, -0.012))
    return np.clip(out, 0.0, 1.0)


PRESET_LABELS_ZH = (
    "自然暖色", "冷暖对比", "柔和人像", "暖调正片",
    "蓝影暖光", "鲜艳风光", "高反差黑白", "柔和淡彩",
)

BUILTIN_PRESETS: list[tuple[str, str, object]] = [
    ("WARM33", "Warm 33 Film", _preset_warm33),
    ("CLASSIC NEG", "Classic Negative", _preset_classic_neg),
    ("PORTRA 400", "Portra 400", _preset_portra_400),
    ("KODACHROME", "Kodachrome 64", _preset_kodachrome),
    ("TEAL ORANGE", "Cinema Teal Orange", _preset_teal_orange),
    ("VELVIA", "Velvia Vivid", _preset_velvia),
    ("TRI-X BW", "Tri-X 400 B&W", _preset_trix_bw),
    ("MATTE FILM", "Matte Faded Film", _preset_matte_film),
]


def sanitize_name(name: str, max_len: int = 12) -> str:
    cleaned = "".join(ch if 0x20 <= ord(ch) <= 0x7E else " " for ch in name).strip()
    return (cleaned or "LUT")[:max_len]


def generate_preset_cube_array(index: int, size: int = 33) -> tuple[str, str, np.ndarray]:
    """Return (display_name, title, (size, size, size, 3) float64 in [0, 1])."""
    name, title, fn = BUILTIN_PRESETS[index]
    grid = _identity_grid(size)
    lut = np.clip(fn(grid), 0.0, 1.0)
    return name, title, lut


def write_cube(path: Path, title: str, lut_bgr: np.ndarray) -> Path:
    """Write a standard Adobe .cube file from a (N, N, N, 3) [B][G][R] array in [0, 1]."""
    n = lut_bgr.shape[0]
    flat = np.clip(lut_bgr, 0.0, 1.0).reshape(-1, 3)
    lines = [f'TITLE "{title}"', f"LUT_3D_SIZE {n}", ""]
    lines.extend(f"{r:.6f} {g:.6f} {b:.6f}" for r, g, b in flat)
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return path


def pack_lut_names(names: list[str]) -> bytes:
    """Legacy ASCII records or BOM-tagged UTF-16LE Chinese labels."""
    out = bytearray(LUTNAM_BYTES)
    for i in range(MAX_SLOTS):
        label = names[i] if i < len(names) else f"SLOT {i + 1:02d}"
        if label and all("\u4e00" <= c <= "\u9fff" for c in label):
            raw = b"\xff\xfe" + label[:5].encode("utf-16le")
        else:
            raw = sanitize_name(label, NAME_STRIDE - 1).encode("ascii")
        out[i * NAME_STRIDE : i * NAME_STRIDE + len(raw)] = raw
    return bytes(out)


def unpack_lut_names(data: bytes) -> list[str]:
    if len(data) != LUTNAM_BYTES:
        raise ValueError(f"LUTNAM.BIN length {len(data)} != {LUTNAM_BYTES}")
    out = []
    for i in range(MAX_SLOTS):
        chunk = data[i * NAME_STRIDE : (i + 1) * NAME_STRIDE]
        if chunk.startswith(b"\xff\xfe"):
            out.append(chunk[2:12].decode("utf-16le", errors="replace").split("\x00", 1)[0])
        else:
            out.append(chunk.split(b"\x00", 1)[0].decode("ascii", errors="replace"))
    return out


def pack_lut_cfg(active_slot: int, lv_enable: int) -> bytes:
    """Pack 64 B LUTCFG.BIN (LCF1, version 1, active_slot 0..16, lv_enable 0|1, checksum)."""
    if not (0 <= active_slot <= MAX_SLOTS):
        raise ValueError(f"active_slot {active_slot} out of range 0..{MAX_SLOTS}")
    if lv_enable not in (0, 1):
        raise ValueError(f"lv_enable {lv_enable} must be 0 or 1")
    words = [LUTCFG_MAGIC, 1, active_slot, lv_enable] + [0] * 11
    words.append(checksum(words))
    return struct.pack("<16I", *words)


def unpack_lut_cfg(data: bytes) -> dict[str, int]:
    if len(data) != LUTCFG_BYTES:
        raise ValueError(f"LUTCFG.BIN length {len(data)} != {LUTCFG_BYTES}")
    words = struct.unpack("<16I", data)
    if words[0] != LUTCFG_MAGIC or words[1] != 1:
        raise ValueError(f"Invalid LUTCFG.BIN header: {words[:2]}")
    if words[15] != checksum(words[:15]):
        raise ValueError(f"LUTCFG.BIN checksum mismatch: {words[15]:#x} != {checksum(words[:15]):#x}")
    if words[2] > MAX_SLOTS or words[3] > 1:
        raise ValueError(f"Invalid LUTCFG.BIN values: slot={words[2]} lv={words[3]}")
    return {"active_slot": words[2], "lv_enable": words[3]}


def unpack_m11_klog(data: bytes) -> dict:
    """Validate and decode 1,024 B M11K.BIN key-event diagnostic ring buffer."""
    if len(data) != M11K_BYTES:
        raise ValueError(f"M11K.BIN length {len(data)} != {M11K_BYTES}")
    words = struct.unpack(f"<{M11K_BYTES // 4}I", data)
    if words[0] != M11K_MAGIC or words[1] != 1 or words[2] != M11K_BYTES:
        raise ValueError(f"Invalid M11K.BIN header: {words[:3]}")
    expected = checksum(words[:15]) ^ checksum(words[16:])
    if words[15] != expected:
        raise ValueError(f"M11K.BIN checksum mismatch: {words[15]:#x} != {expected:#x}")
    ring_count = words[11]
    ring_head = words[12]
    if ring_count > M11K_CAP or ring_head >= M11K_CAP:
        raise ValueError(f"Invalid M11K.BIN ring state: count={ring_count} head={ring_head}")
    start = (ring_head - ring_count) % M11K_CAP
    events = []
    for i in range(ring_count):
        idx = (start + i) % M11K_CAP
        seq_code, cur_page, meta, page_ids = words[16 + idx * 4 : 16 + (idx + 1) * 4]
        action_id = meta & 0xFF
        flags = (meta >> 8) & 0xF
        reason_id = (meta >> 12) & 0xF
        b_pack = (meta >> 16) & 0xFF
        a_pack = (meta >> 24) & 0xFF
        events.append({
            "seq": (seq_code >> 16) & 0xFFFF,
            "code": seq_code & 0xFFFF,
            "cur_page": cur_page,
            "saved_page_id": page_ids & 0xFFFF,
            "cur_page_id": (page_ids >> 16) & 0xFFFF,
            "action": M11K_ACTIONS.get(action_id, f"UNK({action_id})"),
            "open_before": bool(flags & 1),
            "open_after": bool(flags & 2),
            "page_match": bool(flags & 4),
            "locked": bool(flags & 8),
            "reason": M11K_REASONS.get(reason_id, f"UNK({reason_id})"),
            "before_slot": b_pack & 0x1F,
            "before_lv": (b_pack >> 5) & 1,
            "after_slot": a_pack & 0x1F,
            "after_lv": (a_pack >> 5) & 1,
        })
    return {
        "active_slot": words[3],
        "lv_enable": words[4],
        "slot_mask": words[5],
        "page_open": words[6],
        "page_obj": words[7],
        "page_id": words[8],
        "switches": words[9],
        "total_events": words[10],
        "ring_count": ring_count,
        "ring_head": ring_head,
        "last_er": words[13],
        "events": events,
    }
