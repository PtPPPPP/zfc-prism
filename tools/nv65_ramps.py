"""Render test vectors side by side, with the reference above NV65 for each hue."""
import subprocess
from pathlib import Path

OUT=Path(__file__).resolve().parents[1]/"outputs/phase3/lut-bench"


def ramp(kind):
    ref=(OUT/f"{kind}-ramps.ref").read_bytes()
    actual=(OUT/f"{kind}-nv65.ramps").read_bytes()
    rows=[]
    for i in range(4):
        for pixels in (ref,actual):
            line=pixels[i*512:(i+1)*512]
            rows.extend([line]*44)
    packed=b"".join(rows)
    y=bytearray(len(packed)//2)
    y[::2],y[1::2]=packed[::4],packed[1::4]
    raw=bytes(y)+packed[2::4]+packed[3::4]
    return subprocess.check_output(["ffmpeg","-v","error","-f","rawvideo","-s","256x352",
        "-pix_fmt","yuvj422p","-i","pipe:0","-frames:v","1","-pix_fmt","rgb24",
        "-f","rawvideo","pipe:1"],input=raw)


if __name__=="__main__":
    left,right=ramp("nonlinear"),ramp("curve")
    canvas=bytearray()
    for row in range(352):
        if row and row%88==0:
            canvas.extend(bytes([35,35,35])*1032*6)
        for image in (left,right):
            if image is right:
                canvas.extend(bytes([35,35,35])*8)
            for offset in range(row*768,(row+1)*768,3):
                canvas.extend(image[offset:offset+3]*2)
    subprocess.run(["ffmpeg","-v","error","-y","-f","rawvideo","-s","1032x370",
        "-pix_fmt","rgb24","-i","pipe:0","-frames:v","1",str(OUT/"ramps.png")],input=canvas,check=True)
