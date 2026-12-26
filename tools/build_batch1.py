"""Build the full capture options batch over the M16 photo pipeline."""
from build_m13 import ROOT, build as build_menu

OUT = ROOT / "outputs/phase4/batch1"


def build(out=OUT, *, recipe=False):
    return build_menu(out, sound=True, view=True, fx=True, capture=True, recipe=recipe)


if __name__ == "__main__":
    blob, _, _ = build()
    print(len(blob), OUT / "WL.PAT")
