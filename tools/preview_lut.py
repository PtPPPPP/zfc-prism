"""Render the first decoded frame through a 3D .cube LUT to a new PNG."""
import argparse
import itertools
import os
from pathlib import Path
import shutil
import subprocess
import struct
import tempfile


def render(frame: Path, cube: Path, output: Path) -> None:
    if output.exists():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        shutil.copyfile(cube, work / "grade.cube")
        result = work / "preview.png"
        subprocess.run([
            "ffmpeg", "-nostdin", "-v", "error", "-i", str(frame.resolve()), "-map", "0:v:0",
            "-vf", "format=gbrp16le,lut3d=file=grade.cube:interp=tetrahedral,format=rgb24",
            "-frames:v", "1", "-threads", "1", str(result),
        ], cwd=work, check=True)
        os.link(result, output)


def pack_lut17(cube: Path, output: Path) -> None:
    """Sample a .cube at the 17^3 nodes consumed by apply_lut17."""
    if output.exists():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        shutil.copyfile(cube, work / "grade.cube")
        nodes = [round(x * 65535 / 16) for x in range(17)]
        raster = b"".join(struct.pack("<HHH", r, g, b)
                          for b, g, r in itertools.product(nodes, repeat=3))
        rgb16 = subprocess.check_output([
            "ffmpeg", "-v", "error", "-f", "rawvideo", "-pixel_format", "rgb48le",
            "-video_size", "289x17", "-i", "pipe:0", "-vf",
            "format=gbrp16le,lut3d=file=grade.cube:interp=tetrahedral",
            "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb48le", "-threads", "1", "pipe:1",
        ], cwd=work, input=raster)
        if len(rgb16) != len(raster):
            raise ValueError("Incomplete LUT grid")
        result = work / "table.rgb8"
        result.write_bytes(bytes((v + 128) // 257 for (v,) in struct.iter_unpack("<H", rgb16)))
        os.link(result, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    preview = commands.add_parser("render", help="Apply the LUT to the first frame")
    pack = commands.add_parser("pack", help="Generate a red-fastest 17^3 RGB8 table")
    preview.add_argument("frame", type=Path)
    for command in (preview, pack):
        command.add_argument("cube", type=Path)
        command.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "render":
        render(args.frame, args.cube, args.output)
    else:
        pack_lut17(args.cube, args.output)
