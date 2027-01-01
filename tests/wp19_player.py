#!/usr/bin/env python3
"""WP-VID-19, 21, 24, 26 and 35 (AT-VID-18, 19, 21, 22, 23, 24, 27): a film as an application sees it. Nothing here waits for a real clock: the test says what time it is, what is heard, and when a decoder is done.

- Each picture is seen when it is due, for films of 23.976 to 60 pictures in a second on screens of 50 to 144, without sound, and led by one that runs a little faster or slower than the clock. When the worker stands still for a while, what is over is left out.
- Pictures of H.264, HEVC, AV1 and VP9 come to a decoder in the order in which it needs them, and are seen in the order of their times.
- 200 jumps in films of eight kinds: to the last picture that stands alone, and to exactly the one that is seen at a time; the sound begins where it has to.
- A decoder that dies, comes back, and dies again.
- Opening and closing 200 times leaves nothing behind.
"""

from fractions import Fraction
from pathlib import Path
import bisect
import io
import itertools
import os
import random
import re
import struct
import sys
import tempfile

import films
import players
from players import *
import suite
import av

recorder = suite.Program(Path(__file__).with_name("wp14_pixels.npk"))
X = {"bf": "3", "g": "12", "preset": "ultrafast"}


def recording(times: list[int], until: int, size: tuple[int, int] = (64, 48)) -> bytes:
    """A film of a screen, made by this library: a box moves, and everything else stays"""
    w, h = size
    data = bytearray(struct.pack("<4q", w, h, len(times), until))
    for k, t in enumerate(times):
        rows = bytearray(bytes([40, 80, 120, 255]) * (w * h))
        x = 4 * (k % (w - 8))
        for y in range(8):
            rows[4 * w * y + x:4 * w * y + x + 32] = bytes([k % 256, k // 256, 200, 255]) * 8
        data += struct.pack("<q", t) + rows
    with tempfile.NamedTemporaryFile() as f:
        f.write(data)
        f.flush()
        return recorder.run("record", f.name)


def motion_jpeg(rate: Fraction, frames: int, container: str = "matroska", **more) -> bytes:
    return films.film(container, video="mjpeg", pixels="yuvj420p", rate=rate, frames=frames, **more)


def times_of(film: bytes) -> list[int]:
    """When each picture is seen, sorted, by FFmpeg"""
    streams, packets = films.packets(film)
    k = next(k for k, s in enumerate(streams) if s["type"] == "video")
    return sorted(p[2] for p in packets[k] if not p[6])


# --- When pictures are seen
def schedule(n: int) -> str:
    r = random.Random(n)
    rate = [Fraction(24), Fraction(24000, 1001), Fraction(25), Fraction(30), Fraction(30000, 1001), Fraction(60)][n % 6]
    period = [16667, 8333, 20000, 6944][n // 6 % 4]
    led = n // 24 % 3                                                   # by nothing, by a sound, by one that begins late and runs at another speed
    frames = int(4 * rate)
    if n % 2 and not led:
        pts = [int(k * 1000000 / rate) for k in range(frames)]
        film = recording(pts, 4000000)
    else:
        film = motion_jpeg(rate, frames, **(dict(audio="pcm_s16le", sound_format="s16") if led else {}))
        pts = times_of(film)
    s = Script(film, PLAYING + SOUND)
    ticks = int(4.3e6 / period)
    stall = range(int(1.5e6 / period), int(1.5e6 / period) + int(0.3e6 / period)) if n % 5 == 0 else range(0)
    speed, latency = [(0, 0), (1.0, 0), (r.uniform(0.999, 1.001), 80000)][led]
    for k in range(ticks):
        heard = -1
        if led:
            t = (k * period - latency) * speed
            heard = int(t) if 0 <= t < 3.5e6 else -1
            if t >= 3.5e6:
                s.do(SILENT, 1)
        s.tick(period, heard, steps=0 if k in stall else 200, ahead=period if n % 7 == 0 else 0)
    s.do(METRICS).do(STATE, s.now)
    log = run([s], both=n % 12 == 0)[0]
    ticks = of(log, TICK)
    last, late_since = None, None
    seen = []
    for k, t in enumerate(ticks):
        assert t["there"], (n, k)
        if k:
            want = pts[max(bisect.bisect_right(pts, t["at"] + period // 2) - 1, 0)]
            if k in stall or k == stall.stop:
                assert t["pts"] <= want                                 # what was there already, and no more
            else:
                assert t["pts"] == want, (n, k, t, want)
        assert last is None or t["pts"] >= last
        last = t["pts"]
        if t["fresh"]:
            seen.append(t["pts"])
            # ATSC IS-191: at most 45 ms early and 15 ms late. While the film stood still it can only be late
            assert -15000 <= t["pts"] - t["at"] <= 45000 or k in stall or k == stall.stop, (n, k, t)
    if not stall and led != 2 and 1000000 / rate > period:
        assert seen == pts, (n, len(seen), len(pts), [p for p in pts if p not in seen][:5])
    m, end = of(log, METRICS)[0], of(log, STATE)[0]
    assert end["ended"] and not end["playing"] and ticks[-1]["pts"] == pts[-1] and ticks[-1]["ended"], (n, end)
    assert m["shown"] + 1 == len(seen) and m["shown"] + m["dropped"] + end["left_out"] + 1 == len(pts), (n, m, end, len(pts))
    assert not m["early"] and (m["late"] <= 1 if stall else not m["late"])
    return f"{float(rate):.3f} on {1e6 / period:.0f}"


# --- Pictures that something else decodes
HARD = {
    "H.264 in MP4": dict(container="mp4", audio="libopus", options=X, frames=250, writer={"movflags": "faststart"}),
    "H.264 in pieces of MP4": dict(container="mp4", audio="libopus", options=X, frames=250, writer={"movflags": "dash+frag_keyframe+empty_moov+global_sidx"}),
    "H.264 in Matroska": dict(container="matroska", audio="flac", options=X | {"g": "20", "bf": "2"}, frames=250, sound_format="s16"),
    "H.264 in Matroska without a table": dict(container="matroska", audio="libopus", options=X | {"g": "24"}, frames=250, writer={"live": "1", "cluster_time_limit": "400"}),
    "H.264 with open groups": dict(container="matroska", audio="libopus", options={"preset": "fast", "x264-params": "open-gop=1:bframes=4:b-pyramid=normal:ref=4:keyint=25:min-keyint=25:scenecut=0"}, frames=250),
    "HEVC": dict(container="mp4", video="libx265", audio="flac", options={"x265-params": "log-level=none:keyint=20:bframes=4:b-pyramid=1", "preset": "ultrafast"}, frames=250, sound_format="s16"),
    "HEVC with open groups": dict(container="matroska", video="libx265", audio="libopus", options={"x265-params": "log-level=none:keyint=25:min-keyint=25:bframes=3:open-gop=1:scenecut=0", "preset": "fast"}, frames=250),
    "AV1": dict(container="mp4", video="libsvtav1", audio="libopus", options={"preset": "12", "g": "30"}, frames=250),
    "VP9": dict(container="webm", video="libvpx-vp9", audio="libopus", options={"cpu-used": "8", "g": "25", "auto-alt-ref": "1", "lag-in-frames": "10"}, frames=250),
}


def about(film: bytes) -> tuple[list[tuple], list[tuple], dict]:
    """The packets of pictures, those of sound, and how the sound begins: by FFmpeg"""
    streams, packets = films.packets(film)
    v = next((k for k, s in enumerate(streams) if s["type"] == "video"), None)
    a = next((k for k, s in enumerate(streams) if s["type"] == "audio"), None)
    return packets[v] if v is not None else [], packets[a] if a is not None else [], streams[a] if a is not None else {}


def jobs_of(log: list[tuple]) -> list[tuple]:
    """Each picture that was given to the decoder: a sum of its bytes, its time, and the sums of those that it refers to"""
    sums, found = {}, []
    for j in of(log, JOBS):
        sums[j["number"]] = j["sum"]
        found.append((j["sum"], j["pts"], [sums.get(r) for r in j["refs"]]))
    return found


def decoder(name: str) -> str:
    r = random.Random(name)
    film = films.film(**HARD[name])
    pictures, _, _ = about(film)
    pts = sorted(p[2] for p in pictures)
    s = Script(film, PLAYING + HARDWARE).do(WORK, 5, T0).do(DECODER, THERE, T0).do(DECODER, MADE, T0)
    for k in range(640):
        s.tick(16667, jobs=8, done=r.choice([0, 1, 2, 3, 8]) if k else 8)
        if k % 16 == 0:
            s.do(KEEPS)
    s.do(STATE, s.now).do(METRICS)
    log = run([s], both=True)[0]
    seen = [t["pts"] for t in fresh(log)]
    assert seen == pts, (name, len(seen), len(pts), next(((a, b) for a, b in zip(seen, pts) if a != b), None))
    jobs = of(log, JOBS)
    assert len(jobs) >= len(pictures) and [j["number"] for j in jobs] == list(range(1, len(jobs) + 1))
    for j in jobs:
        assert (j["shown_width"], j["shown_height"]) == (160, 96) and j["width"] >= 160 and all(0 < n < j["number"] for n in j["refs"]), (name, j)
    assert max(len(k) for k in of(log, KEEPS)) <= 5 + max(j["depth"] for j in jobs)
    end = of(log, STATE)[0]
    assert end["ended"] and STATES[end["decoder"]] == "Ended" and not end["broken"] and not end["left_out"] and not of(log, METRICS)[0]["dropped"], (name, end)
    return f"{name}: {len(jobs)} pictures"


# --- Jumps
SOFT = {
    "a recording": lambda: recording([33333 * k for k in range(400)], 13400000),
    "Motion JPEG": lambda: motion_jpeg(Fraction(25), 250, "mp4", audio="libopus"),
}


def jumps(name: str) -> str:
    soft = name in SOFT
    film = SOFT[name]() if soft else films.film(**HARD[name])
    if name == "a recording":
        pictures = [(0, b"", 33333 * k, 0, 0, k % 120 == 0, False) for k in range(400)]
        sounds, sound = [], {}
    else:
        pictures, sounds, sound = about(film)
    pts, keys = sorted(p[2] for p in pictures), sorted(p[2] for p in pictures if p[5])
    last = pts[-1]
    r = random.Random(name)
    jumps = [(r.randrange(0, last + 30000), r.random() < 0.6) for _ in range(suite.count(200))] + [(0, True), (0, False), (last, True), (last, False), (pts[7], True), (pts[7] - 1, True), (keys[2], False), (keys[2] - 1, False)]
    begin = lambda flags: Script(film, flags + SOUND + (0 if soft else HARDWARE)).do(WORK, 5, T0).do(DECODER, THERE, T0).do(DECODER, MADE, T0)
    s = begin(0).tick(jobs=60).do(PUMP)
    for t, exact in jumps:
        s.do(SEEK, t, int(exact))
        for _ in range(8):
            s.tick(jobs=60, steps=30).do(PUMP)
    whole = begin(PLAYING)
    for _ in range(700):
        whole.tick(jobs=60).do(SILENT, 1)
    log, all_of_it = run([s, whole])
    parts, part = [], None
    for what, x in log:
        if what == SEEK:
            assert x == (1,)
            part = []
            parts.append(part)
        elif part is not None:
            part.append((what, x))
    assert len(parts) == len(jumps)
    usual = {}
    for k, (this, t, refs) in enumerate(jobs_of(all_of_it)):
        usual[this] = (k, refs, t)
    if not soft:
        assert len(usual) >= len(pictures), (name, len(usual), len(pictures))
    preroll = 80000 if sound.get("codec") in ("opus", "libopus") else 0
    checked = 0
    for n, ((t, exact), part) in enumerate(zip(jumps, parts)):
        key = ([k for k in keys if k <= t] or keys[:1])[-1]
        want = ([p for p in pts if p <= t] or pts[:1])[-1] if exact else key
        aim = t if exact else max(key, 0)
        seen = fresh(part)
        assert [x["pts"] for x in seen] == [want] and of(part, TICK)[-1]["at"] == aim, (name, t, exact, want, seen)
        # What its decoder is told is what it would have been told without the jump
        sums = jobs_of(part)
        decoded = [x for x, *_ in sums]
        for this, _, refs in sums:
            # For H.264 these are all that are kept, also such that this one doesn't look at: from before the jump, or in front of its place
            before, begin = usual[this][1], usual[decoded[0]]
            if name.startswith("H.264"):
                assert sorted(x for x in refs if x is not None) == sorted(x for x in before if usual[x][0] >= begin[0] and usual[x][2] >= begin[2]), (name, t, refs, before)
            else:
                assert refs == before, (name, t)
            checked += 1
        if sounds:
            heard = of(part, PUMP)
            k = next(k for k, e in enumerate(heard) if e["kind"] == 3)
            assert heard[k]["b"] == aim and all(e["c"] == n for e in heard[:k] if e["kind"] == 2), (name, heard[k], aim)
            first = next((e for e in heard[k + 1:] if e["kind"] == 2), None)
            times = [p[2] for p in sounds]
            before = [x for x in times if x <= aim - preroll] or times[:1]
            # FFmpeg rounds the times of sound to a millisecond, so that one packet more may be needed
            assert first and min(abs(first["a"] - x) for x in before[-2 if name.endswith("table") or aim - preroll - before[-1] < 1000 else -1:]) < 1000, (name, t, exact, first, before[-3:], aim)
    return f"{name}: {len(jumps)} jumps, {checked} pictures for the decoder"


# --- A decoder that dies
def losses(name: str) -> str:
    film = films.film(**HARD[name] | {"frames": 600})
    pts = sorted(p[2] for p in about(film)[0])
    r = random.Random(name)
    s = Script(film, PLAYING + HARDWARE + SOUND).do(WORK, 5, T0).do(DECODER, THERE, T0).do(DECODER, MADE, T0)
    at = lambda k: max(0, k * 16667 - 30000)                # what is heard, whatever becomes of the pictures
    first, back, second, back_2, third = 108, 118, 900, 905, 1000
    for k in range(1500):
        if k in (first, second, third):
            s.do(DECODER, LOST, s.now)
        if k in (back, back_2, third + 10):
            s.do(DECODER, THERE, s.now).do(DECODER, MADE, s.now)
        alive = not (first <= k < back or second <= k < back_2 or k >= third)
        s.tick(heard=at(k) if 0 < at(k) < 23900000 else -1, jobs=40 if alive else 0).do(PUMP)
        if at(k) >= 23900000:
            s.do(SILENT, 1)
        if k in (first + 3, back + 20, third + 20):
            s.do(STATE, s.now)
    s.do(STATE, s.now)
    log = run([s], both=True)[0]
    ticks = of(log, TICK)
    actions = [ACTIONS[x[0]] for x in of(log, DECODER)]
    assert actions == "MakeSession Nothing Forget MakeSession GoToClock Forget MakeSession GoToClock GiveUp Nothing Nothing".split(), (name, actions)
    # The time goes on as if nothing had happened, and the sound is never told to jump
    for k, t in enumerate(ticks):
        if 5 < k < 1430:
            assert t["at"] == at(k), (name, k, t)
    assert [e["kind"] for e in of(log, PUMP)].count(3) == 0
    for lost, there in (first, back), (second, back_2):
        assert not any(t["there"] for t in ticks[lost:there])
        seen = [t for t in ticks[lost:] if t["fresh"]][0]
        # Nothing that comes before the time at which it went on
        last = [p for p in pts if p <= at(there) + 8333]
        assert seen["pts"] >= [p for p in pts if p <= at(there - 1)][-1] and seen["pts"] <= at(there + 5) + 8333, (name, seen, at(there))
    # It catches up within five ticks, and then shows what belongs to the time
    for k in itertools.chain(range(10, first), range(back + 5, second), range(back_2 + 5, third)):
        want = [p for p in pts if p <= at(k) + 8333][-1]
        assert ticks[k]["pts"] == want, (name, k, ticks[k], want)
    assert not any(t["there"] for t in ticks[third:])
    states = of(log, STATE)
    assert [STATES[x["decoder"]] for x in states] == ["Suspended", "Running", "Blocked", "Ended"] and states[-1]["ended"], [STATES[x["decoder"]] for x in states]
    return name


def without_decoder() -> None:
    """Nobody comes who could decode it: after three seconds the sound goes on alone. Or nobody is expected, or the decoder can't"""
    film = films.film(**HARD["H.264 in MP4"])
    last = max(p[2] + p[4] for p in about(film)[0])
    for flags, event in (PLAYING + HARDWARE, None), (PLAYING, None), (PLAYING + HARDWARE, UNFIT), (PLAYING + HARDWARE, REFUSED):
        s = Script(film, flags + SOUND)
        began, over = None, int(last / 16667) + 300
        for k in range(over):
            if event is not None and k == 3:
                s.do(DECODER, event, s.now)
            s.tick().do(PUMP)
            if k > over - 200:
                s.do(SILENT, 1)
        log = run([s.do(STATE, s.now).do(TRACK, 0).do(TRACK, 1)])[0]
        ticks = of(log, TICK)
        began = next(k for k, t in enumerate(ticks) if t["at"] > 0)
        # It waits half a second for a sound that nobody plays here
        assert began == {None: 212 if flags & HARDWARE else 31, UNFIT: 34, REFUSED: 34}[event], (event, flags, began)
        end = of(log, STATE)[0]
        assert end["ended"] and not any(t["there"] for t in ticks) and [STATUS[t["status"]] for t in of(log, TRACK)] == ["Ok" if flags & HARDWARE else "NoDecoder", "Ok"], end
        assert end["picture"] == (0 if flags & HARDWARE else -1) and end["sound"] == 1


# --- Sounds
def sum_of(data: bytes) -> int:
    s = 0
    for x in data:
        s = (s * 31 + x) % 1000000007
    return s


def two_sounds(container: str) -> bytes:
    """Pictures, a sound in AAC that nothing here decodes, one in Opus and one in FLAC"""
    out = io.BytesIO()
    with av.open(out, "w", format=container) as file:
        v = file.add_stream("mjpeg", rate=25)
        v.cctx.width, v.cctx.height, v.cctx.pix_fmt = 64, 48, "yuvj420p"
        tracks = []
        for codec, form, language in ("aac", "fltp", "deu"), ("libopus", "flt", "eng"), ("flac", "s16", "fra"):
            a = file.add_stream(codec, rate=48000)
            a.cctx.layout, a.cctx.format = "stereo", form
            a.metadata["language"] = language
            tracks.append(a)
        for k in range(150):
            frame = av.VideoFrame.from_ndarray(films.picture(k, 64, 48), "rgb24").reformat(format="yuvj420p")
            frame.pts, frame.time_base = k, Fraction(1, 25)
            file.mux(v.encode(frame))
            for i, a in enumerate(tracks):
                sound = av.AudioFrame.from_ndarray(films.sound(1920 * k, 1920, 48000, 2) * (1 + i) / 4, "fltp", "stereo")
                sound.sample_rate, sound.pts, sound.time_base = 48000, 1920 * k, Fraction(1, 48000)
                file.mux(a.encode(sound))
        for stream in v, *tracks:
            file.mux(stream.encode(None))
    return out.getvalue()


def sounds() -> str:
    checked = 0
    for container in "matroska", "mp4":
        film = two_sounds(container)
        _, packets = films.packets(film)
        s = Script(film, PLAYING + SOUND)
        plan = {20: 3, 60: -1, 90: 2, 100: 1, 130: 0, 140: 3}             # when which track is chosen: 1 can't be decoded, and 0 is no sound
        for k in range(200):
            s.tick(heard=int(k * 16667) if k else -1)
            if k in plan:
                s.do(CHOOSE, plan[k]).do(TORN)
            s.do(PUMP).do(STATE, s.now)
        log = run([s], both=True)[0]
        now, track, last, started = 0, None, None, []
        for what, x in log:
            if what == STATE:
                now = x["position"]
                assert x["sound"] in (-1, 2, 3)
            if what == PUMP and x["kind"] == 1:
                track, last = x["a"], None
                started.append(track)
                begin = x["c"]
                # It begins at once, or, while the film goes on, as soon as it can be heard
                assert abs(begin - now - (200000 if len(started) > 1 else 0)) < 40000, (x, now)
            if what == PUMP and x["kind"] == 2:
                mine = [p for p in packets[track]]
                k = min(range(len(mine)), key=lambda k: abs(mine[k][2] - x["a"]))             # FFmpeg rounds them to a millisecond
                assert sum_of(mine[k][1]) == x["sum"] and (last is None or k == last + 1), (container, track, k, last)
                if last is None:
                    wanted = [i for i, p in enumerate(mine) if p[2] <= begin - (80000 if track == 2 else 0)] or [0]
                    assert k in wanted[-2 if container == "matroska" else -1:], (container, track, begin, k, wanted[-1])
                last, checked = k, checked + 1
        assert started == [2, 3, 2, 3], started
    return f"{checked} packets of sound, from the track that was chosen last"


# --- Ends, steps, sizes, waiting
def ends() -> None:
    film = motion_jpeg(Fraction(10), 20, size=(160, 96))
    s = Script(film, PLAYING, size=(80, 1000)).do(REST, T0)
    for _ in range(150):
        s.tick().do(REST, s.now)
    s.do(STATE, s.now).do(PLAY, 1, s.now)
    for _ in range(30):
        s.tick().do(REST, s.now)
    s.do(PLAY, 0, s.now).tick().do(REST, s.now).do(STATE, s.now)
    for _ in range(3):
        s.do(STEP).tick()
    s.do(SIZE, 40, 40).tick().tick().do(STATE, s.now).do(SEEK, 1999999, 1).tick().tick().do(STEP).do(PLAY, 1, s.now)
    for _ in range(10):
        s.tick()
    s.do(SEEK, 500000, 1).do(STATE, s.now).tick().tick().do(STATE, s.now)
    log = run([s], both=True)[0]
    ticks, rests, states = of(log, TICK), [x[0] for x in of(log, REST)], of(log, STATE)
    assert all((t["width"], t["height"]) == (80, 48) for t in ticks[:184])
    assert states[0]["ended"] and states[0]["position"] == 2000000 == states[0]["duration"] and ticks[121]["ended"] and rests[150] == -1, (states[0], rests[140:151])
    assert all(0 <= r <= 100000 for r in rests[1:119]) and max(rests[1:100]) > 80000, rests[:20]
    again = ticks[150:180]
    assert [t["pts"] for t in again if t["fresh"]] == [0, 100000, 200000, 300000, 400000], again
    assert rests[-1] == -1 and not states[1]["playing"] and 450000 < states[1]["position"] < 520000, (rests[-1], states[1])
    stepped = [t["pts"] for t in ticks[181:184]]
    assert stepped == [stepped[0], stepped[0] + 100000, stepped[0] + 200000] and stepped[0] == ticks[180]["pts"] + 100000, (ticks[180], stepped)
    assert [(t["width"], t["height"], t["pts"]) for t in ticks[184:186] if t["fresh"]] == [(40, 24, stepped[2])] and states[2]["position"] == stepped[2], ticks[184:186]
    assert [x for x in of(log, STEP)] == [(1,), (1,), (1,), (0,)]
    assert ticks[187]["pts"] == 1900000 and ticks[197]["ended"] and states[-2]["moving"] and states[-2]["position"] == 500000 and states[-1]["position"] == 500000 and not states[-1]["playing"], (ticks[187], ticks[197], states[-2:])
    # What isn't a film, and what is none that can be seen
    damaged = [(b"", "NotThis"), (b"text " * 300, "NotThis"), (film[:300], None), (films.film("matroska", video="libx264", options=X), "NoDecoder")]
    for (data, status), log in zip(damaged, run([Script(d, PLAYING).tick().tick().do(STATE, T0).do(SEEK, 5, 1).do(STEP).do(REST, T0) for d, _ in damaged], both=True)):
        x = of(log, STATE)[0]
        assert x["known"] and STATUS[x["status"]] == (status or STATUS[x["status"]]) != "Ok" and not any(t["there"] for t in of(log, TICK)) and of(log, SEEK) == of(log, STEP) == [(0,)] and of(log, REST) == [(-1,)], (status, x)


# --- Pipes, and a worker that is late
def pipes() -> str:
    film = motion_jpeg(Fraction(25), 100, audio="libopus", writer={"live": "1"})
    hard = films.film(**HARD["H.264 in Matroska without a table"])
    checked = 0
    for data, flags in (film, PLAYING + SOUND), (hard, PLAYING + SOUND + HARDWARE):
        pictures, sounds, _ = about(data)
        s = Script(None, flags).do(WORK, 5, T0).do(DECODER, THERE, T0).do(DECODER, MADE, T0)
        for k in range(720):
            s.tick(heard=k * 16667 - 20000 if 1 < k < 230 else -1, jobs=40 if flags & HARDWARE else 0).do(PUMP)
            if k > 230:
                s.do(SILENT, 1)
            if k == 30:
                s.do(SEEK, 0, 1)
        log = run_piped(s.do(STATE, s.now), data)
        seen = [t["pts"] for t in fresh(log)]
        assert seen == sorted(p[2] for p in pictures) and of(log, SEEK) == [(0,)], (len(seen), len(pictures))
        heard = [e["sum"] for e in of(log, PUMP) if e["kind"] == 2]
        assert heard == [sum_of(p[1]) for p in sounds] and of(log, PUMP)[-1]["kind"] == 4 and of(log, STATE)[0]["ended"] and not of(log, STATE)[0]["seekable"]
        checked += len(seen) + len(heard)
    return f"{checked} packets from two pipes"


def late() -> str:
    """The worker stands still for two seconds: the first picture that comes then is the one that is due, and nearly nothing of what is over was decoded"""
    left = []
    for name, film, every in ("a recording", recording([33333 * k for k in range(400)], 13400000), 33333), ("Motion JPEG", motion_jpeg(Fraction(50), 500), 20000):
        s = Script(film, PLAYING)
        for k in range(400):
            s.tick(steps=0 if 100 <= k < 220 else 1 if 300 <= k < 360 else 200)
        log = run([s.do(STATE, s.now)], both=True)[0]
        ticks = of(log, TICK)
        for k, t in enumerate(ticks):
            want = (t["at"] + 8333) // every * every
            if 2 < k < 100 or 221 < k < 300 or 362 < k:
                assert abs(t["pts"] - want) <= 1, (name, k, t, want)
        assert all(a["pts"] <= b["pts"] for a, b in zip(ticks, ticks[1:]))
        left.append(of(log, STATE)[0]["left_out"])
    assert min(left) > 50
    return f"{sum(left)} pictures left out that were over"


# --- Nothing stays behind
def sizes_change() -> bytes:
    """Motion JPEG whose pictures have another size after every five"""
    out = io.BytesIO()
    with av.open(out, "w", format="matroska") as file:
        v = file.add_stream("mjpeg", rate=25)
        v.cctx.width, v.cctx.height, v.cctx.pix_fmt = 64, 48, "yuvj420p"
        for k in range(105):
            w, h = 32 + 16 * (k // 5 % 7), 48 + 16 * (k // 5 % 5)
            c = av.CodecContext.create("mjpeg", "w")
            c.width, c.height, c.pix_fmt, c.time_base = w, h, "yuvj420p", Fraction(1, 25)
            for p in c.encode(av.VideoFrame.from_ndarray(films.picture(k, w, h), "rgb24").reformat(format="yuvj420p")) + c.encode(None):
                p.stream, p.pts, p.dts, p.time_base = v, k, k, Fraction(1, 25)
                file.mux(p)
    return out.getvalue()


def leaks() -> str:
    hard = films.film(**HARD["H.264 in MP4"])
    soft, changing = motion_jpeg(Fraction(25), 250, "mp4", audio="libopus"), sizes_change()
    r = random.Random(1)
    scripts = []
    for n in range(200):
        film, flags = [(soft, 0), (hard, HARDWARE), (changing, 0)][n % 3]
        s = Script(film, PLAYING + SOUND + flags).do(OPEN).do(WORK, 5, T0).do(DECODER, THERE, T0).do(DECODER, MADE, T0)
        for k in range(130 if film is changing else 12):
            s.tick(40000, jobs=30 if flags else 0).do(SILENT, 1)
            if n % 20 < 3 and film is not changing and k % 4 == 1:
                s.do(SEEK, r.randrange(9000000), 1)
            if flags and n in (1, 4, 7) and k == 5:
                s.do(DECODER, LOST, s.now).do(DECODER, THERE, s.now).do(DECODER, MADE, s.now)
            if n % 7 == 0 and k % 5 == 2:
                s.do(PUMP).do(SIZE, 20 + k, 0)
        scripts.append(s)
    scripts.append(Script(soft).do(OPEN))
    logs = run(scripts)
    files, pages = zip(*[of(log, OPEN)[0] for log in logs])
    assert len(set(files)) == 1, files
    # The heap of the program grows to what the largest film needs, and then stays
    assert max(pages[100:]) - min(pages[100:]) < 700, pages[::10]
    shown = [(t["width"], t["height"]) for t in of(logs[2], TICK) if t["fresh"]]
    assert len(set(shown)) == 35 or len(shown) > 90 and len(set(shown)) >= 20, set(shown)
    return f"200 films opened and closed: always {files[0]} files open, and {pages[-1] - pages[0]} pages of memory more at the end than at the beginning"


# --- Anything at all
def hostile(seed: int) -> int:
    r = random.Random(f"player {seed}")
    scripts = []
    for _ in range(12):
        name = r.choice([*HARD, "Motion JPEG", "a recording"])
        film = bytearray(SOFT[name]() if name in SOFT else films.film(**HARD[name]))
        for _ in range(r.choice([0, 1, 5, 40])):
            at = r.randrange(len(film))
            n = r.choice([1, 1, 4, 300])
            film[at:at + n] = r.randbytes(n) if r.random() < 0.7 else b""
        if r.random() < 0.2:
            del film[r.randrange(len(film)):]
        s = Script(bytes(film), r.randrange(8), (r.choice([0, 1, 50, 5000]), r.choice([0, 1, 50])), name=f"hostile-{seed}-")
        wild = lambda: r.choice([0, 1, -1, 2 ** 62, -2 ** 62, 2 ** 63 - 1, -2 ** 63, r.randrange(12000000), r.randrange(100)])
        for _ in range(r.randrange(20, 200)):
            k = r.random()
            if k < 0.5:
                s.tick(r.choice([0, 16667, 200000]), heard=r.choice([-1, -1, r.randrange(12000000)]), steps=r.randrange(30), jobs=r.randrange(20), done=r.randrange(20))
            elif k < 0.9:
                s.do(r.choice([PLAY, SEEK, SIZE, CHOOSE, STATE, PUMP, DECODER, JOBS, STEP, REST, KEEPS, TRACK, SILENT]), r.choice([0, 1, 2, 3, 4, 5]), r.choice([0, 1, s.now]))
            elif k < 0.95:
                s.do(SEEK, r.randrange(12000000), r.randrange(2))
            else:
                s.do(r.choice([TICK, SEEK, SIZE, CHOOSE, DONE, STATE, REST, TRACK, TORN]), wild(), wild(), wild(), wild())
        scripts.append(s)
    try:
        return sum(len(log) for log in run(scripts, both=seed % 5 == 0))
    finally:
        for s in scripts:
            s.path.unlink(missing_ok=True)


PARTS = {"schedule": (schedule, lambda: range(72)), "decoder": (decoder, lambda: HARD), "jumps": (jumps, lambda: [*HARD, *SOFT]), "losses": (losses, lambda: ["H.264 in MP4", "H.264 with open groups", "HEVC", "AV1", "VP9"]),
         "hostile": (hostile, lambda: range(suite.count(150)))}
ONCE = {"without_decoder": without_decoder, "sounds": sounds, "ends": ends, "pipes": pipes, "late": late, "leaks": leaks}


def main() -> None:
    if len(sys.argv) > 1:
        # tests/wp19_player.py PART [CASE]...
        part = sys.argv[1]
        if part in ONCE:
            print(ONCE[part]())
            return
        work, cases = PARTS[part]
        cases = [int(c) if c.isdigit() else c for c in sys.argv[2:]] or list(cases())
        for c, said in zip(cases, suite.spread(work, cases)):
            print(c, said)
        return
    found = suite.spread(schedule, range(72))
    print(f"    {len(found)} films with {', '.join(sorted(set(found))[:3])}... pictures in a second: each picture is seen when it is due")
    for part in "decoder", "jumps", "losses":
        print("   ", "; ".join(suite.spread(PARTS[part][0], list(PARTS[part][1]()))))
    for name, work in ONCE.items():
        print("   ", suite.apart(work) or name.replace("_", " "))
    print(f"    {sum(suite.spread(hostile, list(PARTS['hostile'][1]()))):,} answers of films that are damaged, to orders that make no sense")
    players.program.no_floats()
    print("WP-19 PASS: pictures when they are due, jumps to where they should go, and a film that goes on when its decoder dies")


if __name__ == "__main__":
    main()
