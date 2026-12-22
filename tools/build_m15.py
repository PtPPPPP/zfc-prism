"""Build M15 live view over the M14.1 sound and LUT stack."""
from build_m13 import ROOT, build as build_menu

OUT = ROOT / "outputs/phase4/m15"


def build(out=OUT):
    return build_menu(out, sound=True, view=True)


if __name__ == "__main__":
    blob, _, _ = build()
    print(len(blob), OUT / "WL.PAT")
