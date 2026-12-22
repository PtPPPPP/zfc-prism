"""Short synthesized clicks for the Z fc. No camera or third-party samples."""
import io
import math
import random
import struct
import wave


def wav(samples):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", ""))
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return stream.getvalue()


def demo(index):
    # A paired curtain click, soft tick, deeper snap, bright double and chime.
    hz, decay, gap, noise = [(720, .012, .056, .65), (1050, .007, 0, .36),
                              (390, .021, .076, .56), (1480, .009, .039, .49),
                              (1175, .052, .086, .035)][index]
    rng = random.Random(520 + index)
    data = []
    for i in range(int(8000*(gap+decay*6))):
        value = 0.0
        for start, gain, pitch in [(0, 1, 1), (gap, .7 if gap else 0, 1.5 if index == 4 else .77)]:
            t = i/8000 - start
            if t >= 0 and gain:
                phase = math.tau*hz*pitch*t
                tone = .68*math.sin(phase) + .28*math.sin(phase*1.51)
                v = (1-noise)*tone + noise*rng.uniform(-1, 1)
                value += gain*v*min(1, 2200*t)*math.exp(-t/decay)
        data.append(int(value*15000))
    return wav(data)
