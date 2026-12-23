"""Build M16 Batch 2 unified photo effects + Cloud Color NP3 over M15/M14/M13."""
from build_m13 import ROOT, build as build_menu

OUT = ROOT / "outputs/phase4/m16"


def build(out=OUT):
    return build_menu(out, sound=True, view=True, fx=True)


if __name__ == "__main__":
    blob, _, _ = build()
    print(len(blob), OUT / "WL.PAT")
