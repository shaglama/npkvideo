#!/usr/bin/env python3
"""WP-VID-27 (AT-VID-16): what pictures cost. What counts is how much longer something takes than copying the same picture on the same machine in the same run, for a slow or busy machine is slow at both."""

from pathlib import Path
import struct
import sys

import suite

MOST = 8            # times as long as a copy, for a picture of 1920 x 1080 from a film. The gate allows 16
program = suite.Program(Path(__file__).with_suffix(".npk"))
NAMES = "copied", "I420", "I422", "I444", "NV12", "P010", "two thirds as large", "a whole picture of a recording", "one with changes"


def measured() -> list[tuple]:
    data = program.run(sys.argv[1] if len(sys.argv) > 1 else "31")
    return [struct.unpack_from("<11q", data, k) for k in range(0, len(data), 88)]


# The middle of 31 tries is steady, but other programs may be busy for longer than that
for attempt in range(3):
    found = measured()
    if all(t <= MOST * found[0][0] for t in found[0][1:6]):
        break
for (w, h), (*took, whole, part) in zip(((1920, 1080), (3840, 2160)), found):
    print(f"{w} x {h}:", ", ".join(f"{name} {t / 1e6:.2f} ms ({t / took[0]:.1f})" for name, t in zip(NAMES, took)), f"({whole // 1024} and {part // 1024} KiB)")
assert all(t <= MOST * found[0][0] for t in found[0][1:6]), "too slow"
print("WP-27 PASS: pictures of films are made in time")
