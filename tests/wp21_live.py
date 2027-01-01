#!/usr/bin/env python3
"""WP-VID-21, 26 (AT-VID-19, 22, 23): two films at once, with all their threads, npkaudio's engine, and the clock of this machine. Nobody hears or sees them: the engine plays for no loudspeaker, and the screen is a list of numbers.

- The sound leads: what is seen belongs to what is heard, for both films on their own.
- Jumps, a pause, other sounds, and none at all happen while everything runs, and the picture that is seen next is the right one.
- At the end everything ends by itself, and the program gives back all that it had.
"""

from fractions import Fraction
import io
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

import suite
import av
import numpy as np
import films

program = suite.Program(Path(__file__).with_suffix(".npk"))
SILENT = 3
NOBODY = {"DBUS_SYSTEM_BUS_ADDRESS": "unix:path=/nowhere", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nowhere"}
NOW, HEARD, THERE, FRESH, PTS, POSITION, FLAGS, SOUND, STATUS, LEFT_OUT, DROPPED, PIXEL = range(12)
SECONDS, TICKS, FRAME, REFRESH = 11, 700, 40000, 16667


def shade(k: int) -> int:
    return 16 + 37 * k % 224


def film(container: str) -> bytes:
    """Pictures of one shade of grey each, a sound in Opus, and one in FLAC"""
    out = io.BytesIO()
    with av.open(out, "w", format=container) as file:
        v = file.add_stream("mjpeg", rate=25)
        v.cctx.width, v.cctx.height, v.cctx.pix_fmt = 320, 192, "yuvj420p"
        tracks = []
        for codec, form in ("libopus", "flt"), ("flac", "s16"):
            tracks.append(file.add_stream(codec, rate=48000, layout="stereo", format=form))
        for k in range(25 * SECONDS):
            frame = av.VideoFrame.from_ndarray(np.full((192, 320, 3), shade(k), np.uint8), "rgb24").reformat(format="yuvj420p")
            frame.pts, frame.time_base = k, Fraction(1, 25)
            file.mux(v.encode(frame))
            for a in tracks:
                sound = av.AudioFrame.from_ndarray(films.sound(1920 * k, 1920, 48000, 2), "fltp", "stereo")
                sound.sample_rate, sound.pts, sound.time_base = 48000, 1920 * k, Fraction(1, 48000)
                file.mux(a.encode(sound))
        for stream in v, *tracks:
            file.mux(stream.encode(None))
    return out.getvalue()


def play(level: str, paths: list[str]) -> np.ndarray:
    """[tick, film, number]"""
    r = subprocess.run([f"{program.prefix}.{level}", str(SILENT), "none", str(TICKS), *paths], env=NOBODY, capture_output=True, timeout=60)
    assert r.returncode == 0, (r.returncode, r.stderr.decode()[-300:])
    return np.frombuffer(r.stdout, "<i8").reshape(-1, 2, 12)


def right_picture(at: np.ndarray) -> np.ndarray:
    """When the film is at these times, the picture that is nearest to the next one of the screen"""
    return np.clip((at + REFRESH // 2) // FRAME, 0, 25 * SECONDS - 1) * FRAME


def looked_at(x: np.ndarray, name: str) -> dict:
    """What one film did. What has to be so however busy this machine is raises an AssertionError; the rest is counted"""
    now, heard, pts, at, flags = (x[:, i].astype(np.int64) for i in (NOW, HEARD, PTS, POSITION, FLAGS))
    playing, ended, moving = flags & 1 > 0, flags & 2 > 0, flags & 4 > 0
    there = x[:, THERE] > 0
    assert (x[:, STATUS] == 0).all() and there[20:].all(), name
    # Each picture is what the file has at its time
    shades = np.array([shade(k) for k in range(25 * SECONDS)])
    assert (np.abs(x[there, PIXEL] - shades[pts[there] // FRAME]) <= 3).all(), name
    # What is heard is where the film is
    led = (heard >= 0) & playing & ~moving
    assert (heard[led] == at[led]).all(), name
    # The film goes forwards, but for the jumps. When another sound takes over, it may be a little behind
    steps = [120, 360, 540]
    back = np.diff(at)
    back[[k + d for k in steps for d in range(-1, 2)]] = 0
    assert back.min() > -40000, (name, int(back.argmin()), int(back.min()))
    # While it stands still nothing moves
    assert not playing[210:240].any() and np.ptp(at[211:240]) == 0 and np.ptp(pts[211:240]) == 0, name
    # Jumps: the first new picture is the right one. All of these pictures stand alone, so that there is no difference between both kinds, but for the time at which it goes on
    for k, to in zip(steps, (5000000, 1480000, 9300000)):
        new = k + next(i for i in range(0, 60) if x[k + i, FRESH] and abs(pts[k + i] - to) < 1000000)
        assert pts[new] == to // FRAME * FRAME, (name, k, pts[new])
    # Sounds: the first one, the second, none, and the first
    assert list(dict.fromkeys(x[x[:, SOUND] != 0, SOUND])) == [-1, 1, 2] and (x[430:479, SOUND] == -1).all() and (heard[430:479] == -1).all(), name
    assert ended[-1] and at[-1] >= FRAME * 25 * SECONDS and pts[-1] == FRAME * (25 * SECONDS - 1), (name, x[-1])
    usual = playing & there & ~moving
    for k in steps:
        usual[k:k + 12] = False
    good = usual & (pts == right_picture(at))
    sounds = [(k, next((i for i in range(60) if heard[k + i] >= 0), 60)) for k in (0, 120, 300, 360, 480, 540)]
    gaps = np.abs(np.diff(at) - np.diff(now))[usual[1:] & usual[:-1]]
    return {"right": good.sum() / usual.sum(), "heard again after": max(n for _, n in sounds), "steady": float(np.percentile(gaps, 95)), "dropped": int(x[-1, DROPPED] + x[-1, LEFT_OUT])}


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        paths = []
        for container in "matroska", "mp4":
            paths.append(f"{folder}/{container}")
            Path(paths[-1]).write_bytes(film(container))
        # Another program may take all the time of this machine for a moment. Then it is tried once more, but never more than three times
        for level in program.levels if hasattr(program, "levels") else ("O2", "O0"):
            for attempt in range(4):
                a = play(level, paths)
                found = [looked_at(a[:, which], f"{level} {Path(paths[which]).name}") for which in range(2)]
                if all(f["right"] > 0.97 and f["heard again after"] < 30 and f["steady"] < 4000 for f in found):
                    break
                print("    once more:", found)
            else:
                raise AssertionError(found)
            print(f"    -{level}:", "; ".join(f"{f['right']:.1%} of all times with the right picture, {f['dropped']} left out, sound within {f['heard again after']} pictures of the screen" for f in found))
    print("WP-21 PASS: two films at once with their sounds, from the first picture to the last")


if __name__ == "__main__":
    main()
