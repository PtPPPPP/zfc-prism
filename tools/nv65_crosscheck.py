"""Check the QEMU CPU record with a one-pass Unicorn replay of the identical LCG."""
import argparse
from pathlib import Path
from nv65_verify import build_fast,execute,OUT
from zfc_prism.loader.lut_benchmark import decode,SIZE


def main(path):
    kernel=build_fast()
    diag=(OUT/"diagnostic.nv65").read_bytes()
    for size in [SIZE,160*120]:
        raw=bytes([58,58,215,191])*(size//2)
        out,_=execute(kernel,diag,raw,True)
        assert out==bytes([197,197,40,64])*(size//2)
    seed=181
    planes=bytearray()
    for _ in range(2*SIZE):
        seed=(1664525*seed+1013904223)&0xffffffff
        planes.append(seed>>24)
    pairs=bytearray(2*SIZE)
    pairs[::4],pairs[1::4]=planes[:SIZE:2],planes[1:SIZE:2]
    pairs[2::4],pairs[3::4]=planes[SIZE::2],planes[SIZE+1::2]
    output,_=execute(kernel,(OUT/"nonlinear.nv65").read_bytes(),bytes(pairs),True)
    dst=bytearray(2*SIZE)
    dst[:SIZE:2],dst[1:SIZE:2]=output[::4],output[1::4]
    dst[SIZE::2],dst[SIZE+1::2]=output[2::4],output[3::4]
    check=0
    for v in dst[::64]:
        check=(check*33+v)&0xffffffff
    result=decode(path.read_bytes())
    print(hex(check),result["output_check"])
    assert hex(check)==result["output_check"]


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record",type=Path)
    main(parser.parse_args().record)
