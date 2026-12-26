"""Display-referred creative curves for the existing M16 Direct-ISP slots."""
import math
from pathlib import Path

from .np3_yf4 import pack_direct_isp_yf4

NAMES = ("Flat-Pro", "Pseudo-Log", "Cine-709", "Mono-Cine")


def preset(name: str) -> bytes:
    """Sample the same normalized transfer for RG01 and the fallback tone table."""
    def transfer(x):
        if name == "Flat-Pro":
            return x + 0.64*x*(1-x)*(1-2*x)
        if name == "Pseudo-Log":
            return math.log1p(5*x) / math.log(6)
        if name == "Cine-709":
            return x + 0.55*x*(1-x)*(2*x-1)
        if name == "Mono-Cine":
            return x + 0.8*x*(1-x)*(2*x-1)
        raise ValueError(name)

    mono = name == "Mono-Cine"
    matrix = (218, 732, 74)*3 if mono else (1024, 0, 0, 0, 1024, 0, 0, 0, 1024)
    rgb = tuple(round(4095*transfer(i/64)) for i in range(65))
    tone = tuple(round(4096*transfer(i/16)) for i in range(17))
    return pack_direct_isp_yf4(name, cmat_q10=matrix, bw=mono, rgb65=(rgb,)*3,
                               tone17_q12=(tone,)*3, y2c_q10=(0 if mono else 1024,)*5)


def generate(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    for slot, name in enumerate(NAMES, 1):
        (directory / f"V{slot:02}.YF4").write_bytes(preset(name))
