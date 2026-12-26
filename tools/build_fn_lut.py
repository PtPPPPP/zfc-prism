"""Integrated Fn strip and photo recipe worker over the complete M16 and Batch 1 image."""
from build_batch1 import build as build_batch
from build_m13 import ROOT

OUT = ROOT / "outputs/phase4/fn-lut"


def build(out=OUT):
    return build_batch(out, recipe=True)


if __name__ == "__main__":
    blob, _, _ = build()
    print(len(blob), "offline", OUT / "WL.PAT")
