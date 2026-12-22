"""Build the native sound menu with M13's card linker and static checks."""
from build_m13 import ROOT, build as build_menu

OUT = ROOT / "outputs/phase4/m14"


def build(out=OUT):
    return build_menu(out, sound=True)


if __name__ == "__main__":
    blob, _, _ = build()
    from shutter_samples import demo
    for i in range(5):
        path = OUT / ("SHUTTER.WAV" if not i else f"SHUTTER/{i}.WAV")
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(demo(i))
    print(len(blob), OUT / "WL.PAT")
