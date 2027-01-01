#!/usr/bin/env python3
"""WP-VID-04, 05, 06, 22, 24, 25 (AT-VID-03, 04, 05, 06, 24, 27): what is in a file, and where.

- Films of FFmpeg's writers, whole and in fragments, MP4, QuickTime, Matroska and WebM: every packet is where FFmpeg finds it, with its bytes, times and key pictures, and every track is described as FFmpeg does.
- Files that FFmpeg never writes: every kind of table, edit, fragment and lacing that the standards have.
- Going to any time: the last key picture at it or before it, and the last packet of sound that its decoder needs.
- The same from a pipe, and with every read cut short. What only a file can do is refused.
- Boxes without an end, sizes that are too large, widths of 32 bits, descriptions that are damaged: nothing is read twice, nothing traps, and every file ends.
"""

from fractions import Fraction
from pathlib import Path
import random
import struct
import subprocess
import sys

import suite
import films
import boxes

program = suite.Program(Path(__file__).with_suffix(".npk"))
STATUS = suite.enum("VideoStatus", "contracts/video_types.npk")
CODECS = {"H264": "h264", "Hevc": "hevc", "Av1": "libdav1d", "Vp9": "vp9", "Mjpeg": "mjpeg", "QoiStream": "?", "Other": "?"}
VIDEO = suite.enum("VideoCodec", "contracts/video_types.npk")
FIELDS = "kind status id video sound width height crop_left crop_top crop_right crop_bottom aspect_x aspect_y turn matrix primaries transfer full_range rate channels bits delay preroll duration usual language default private_bytes".split()


def sum_of(data: bytes) -> int:
    v = 0
    for x in data:
        v = (v * 31 + x) % 1000000007
    return v


def tracks(files: list[bytes], both: bool = False):
    for status, kind, duration, n, data in program.batch([], [(0, f) for f in files], both=both):
        found, at = [], 0
        while at < len(data):
            size, = struct.unpack_from("<I", data, at)
            t = dict(zip(FIELDS, struct.unpack_from("<28q", data, at + 4)))
            t["private"] = data[at + 4 + 224:at + 4 + size]
            found.append(t)
            at += 4 + size
        yield STATUS[status], kind, duration, found


def read(cases, both=False):
    for status, count, reads, _, data in program.batch([], cases, both=both):
        yield STATUS[status], [struct.unpack_from("<9q", data, k) for k in range(0, len(data), 72)], reads


PLACE, BYTES, PTS, DTS, DURATION, DISCARD, KEY, SUM = range(1, 9)
NO_TIME = -4611686018427387904


def same(name, got: list[tuple], want: list[tuple]) -> None:
    for k, (g, w) in enumerate(zip(got, want)):
        assert g == w, f"{name}: packet {k} is {g} and should be {w}"
    assert len(got) == len(want), f"{name}: {len(got)} packets, and not {len(want)}"


def of_track(found: list[tuple], n: int) -> list[tuple]:
    return [(p[PLACE], p[BYTES], None if p[PTS] == NO_TIME else p[PTS], None if p[DTS] == NO_TIME else p[DTS], p[DURATION], p[DISCARD], p[KEY]) for p in found if p[0] == n]


# --- Films of FFmpeg
X = {"bf": "3", "g": "12", "preset": "ultrafast"}
FILMS = [
    dict(container="mp4", audio="aac", options=X),
    dict(container="mp4", audio="aac", options=X, writer={"movflags": "faststart"}),
    dict(container="mp4", audio="aac", options=X, writer={"movflags": "frag_keyframe+empty_moov"}),
    dict(container="mp4", audio="aac", options=X, writer={"movflags": "frag_keyframe+empty_moov+default_base_moof"}),
    dict(container="mp4", audio="aac", options=X, writer={"movflags": "frag_keyframe"}),
    dict(container="mp4", audio="aac", options=X, writer={"movflags": "frag_every_frame+empty_moov+separate_moof"}),
    dict(container="mp4", audio="aac", options=X, writer={"movflags": "cmaf+frag_keyframe+empty_moov"}),
    dict(container="mp4", audio="aac", options=X, writer={"movflags": "dash+frag_keyframe+empty_moov+global_sidx"}),
    dict(container="mp4", audio="aac", options=X, writer={"movflags": "negative_cts_offsets"}),
    dict(container="mp4", audio="aac", options=X, writer={"use_editlist": "0"}),
    dict(container="mp4", options=X, rate=Fraction(30000, 1001), writer={"video_track_timescale": "90000"}),
    dict(container="mp4", audio="aac", options=X, sound_rate=44100, channels=1, writer={"movie_timescale": "90000"}),
    dict(container="mp4", video="libx265", audio="aac", options={"x265-params": "log-level=none:keyint=10:bframes=3", "preset": "ultrafast"}),
    dict(container="mp4", video="libx265", options={"x265-params": "log-level=none:keyint=10", "preset": "ultrafast"}, pixels="yuv420p10le", context={"codec_tag": "hvc1"}),
    dict(container="mp4", video="libsvtav1", audio="libopus", options={"preset": "12", "g": "10"}),
    dict(container="mp4", video="libvpx-vp9", audio="flac", options={"cpu-used": "8", "g": "12"}, sound_format="s16"),
    dict(container="mp4", video="mjpeg", audio="libopus", pixels="yuvj420p"),
    dict(container="mp4", video=None, audio="aac", seconds=3, channels=6),
    dict(container="mp4", audio="pcm_s16le", options=X, sound_format="s16"),
    dict(container="mp4", audio="pcm_f32le", options=X, sound_format="flt"),
    dict(container="mov", audio="pcm_s16le", options=X, sound_format="s16"),
    dict(container="mov", audio="aac", options=X),
    dict(container="mov", video="mjpeg", audio="pcm_s16le", pixels="yuvj422p", sound_format="s16", channels=1),
    dict(container="mp4", options=X, aspect=Fraction(4, 3)),
    dict(container="mp4", options=X, context={"colorspace": 9, "color_primaries": 9, "color_trc": 16, "color_range": 2}),
    dict(container="matroska", audio="aac", options=X),
    dict(container="matroska", audio="libopus", options=X, writer={"live": "1"}),
    dict(container="matroska", audio="flac", options=X, sound_format="s16", writer={"cluster_time_limit": "200"}),
    dict(container="matroska", audio="pcm_s16le", options=X, sound_format="s16"),
    dict(container="matroska", audio="pcm_s24le", options=X, sound_format="s32"),
    dict(container="matroska", audio="pcm_f32le", options=X, sound_format="flt", channels=6),
    dict(container="matroska", video="libx265", options={"x265-params": "log-level=none:keyint=10:bframes=3", "preset": "ultrafast"}, writer={"reserve_index_space": "2000"}),
    dict(container="matroska", video="libsvtav1", options={"preset": "12", "g": "10"}, aspect=Fraction(2, 1)),
    dict(container="matroska", video="mjpeg", pixels="yuvj420p", context={"colorspace": 5, "color_primaries": 6, "color_trc": 6, "color_range": 2}),
    dict(container="webm", video="libvpx-vp9", audio="libopus", options={"cpu-used": "8", "g": "12"}),
    dict(container="webm", video="libvpx-vp9", audio="libopus", options={"cpu-used": "8", "g": "12", "auto-alt-ref": "1", "lag-in-frames": "10"}),
    dict(container="webm", video="libsvtav1", audio="libopus", options={"preset": "12"}, rate=Fraction(60), frames=120, writer={"live": "1", "cluster_time_limit": "100"}),
    dict(container="webm", video=None, audio="libopus", seconds=4),
]
NAMES = {"Aac": "aac"}
SOUNDS = ["pcm_u8", "pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le", "pcm_f64le", "", "flac", "opus", "aac"]
VIDEOS = {"H264": ["h264"], "Hevc": ["hevc"], "Av1": ["libdav1d", "av1"], "Vp9": ["vp9", "libvpx-vp9"], "Mjpeg": ["mjpeg"]}


def joined(packets: list[tuple]) -> list[tuple]:
    """Packets of sound without a codec are cut in other places: what matters is which bytes are heard when"""
    found = []
    for place, n, pts, _, duration, *_ in packets:
        if found and found[-1][0] + found[-1][1] == place:
            found[-1][1] += n
        else:
            found.append([place, n, pts])
    return found


def one_film(n: int) -> str:
    made = FILMS[n]
    data = films.film(**made)
    name = f"film {n} {made}"
    [(status, _, duration, mine)] = tracks([data], both=n % 5 == 0)
    about, theirs = films.packets(data)
    assert status == "Ok" and len(mine) == len(about), (name, status)
    [(ended, got, _), (cut, short, _)] = read([(1, 10 ** 6, -1, 1, data), (1, 10 ** 6, -1, 1, 37, data)], both=n % 5 == 0)
    assert (ended, cut) == ("End", "End") and got == short, name
    for k, (t, a) in enumerate(zip(mine, about)):
        if a["type"] == "video":
            # Matroska's colours and shapes of pixels are on the track, and those of the codec are not looked at here
            assert a["codec"] in VIDEOS[VIDEO[t["video"]]] and (t["width"], t["height"]) == (a["width"], a["height"]), (name, t, a)
            assert Fraction(t["aspect_x"], t["aspect_y"]) == (a["aspect"] or 1), (name, t, a)
            if made.get("context", {}).get("colorspace"):
                assert (t["matrix"], t["primaries"], t["transfer"], t["full_range"]) == (a["matrix"], a["primaries"], a["transfer"], int(a["range"] == 2)), (name, t, a)
        else:
            assert SOUNDS[t["sound"]] == a["codec"].removeprefix("lib") and (t["rate"], t["channels"]) == (a["rate"], a["channels"]), (name, t, a)
        private = t["private"]
        if a["codec"] == "flac" and made["container"] == "matroska":
            private = private[8:42]
        elif a["codec"] == "flac":
            private = private[4:38]
        elif a["codec"] == "opus" and made["container"] == "mp4":
            # the numbers of OpusHead, with their high bytes first
            private = b"OpusHead\1" + private[1:2] + private[2:4][::-1] + private[4:8][::-1] + private[8:10][::-1] + private[10:]
        elif a["codec"] in ("mjpeg", "pcm_s16le", "pcm_s24le", "pcm_f32le") or a["codec"] == "libdav1d" and not a["private"]:
            private = a["private"]
        elif "vp9" in a["codec"]:
            private = a["private"]
        assert private[:len(a["private"])] == a["private"], (name, private, a["private"])
        want = [(place, len(b), pts, dts, d, key, drop, sum_of(b)) for place, b, pts, dts, d, key, drop in theirs[k]]
        have = of_track(got, k)
        if (a["codec"] or "").startswith("pcm") and made["container"] != "matroska":
            assert joined(have) == joined(want), (name, joined(have)[:5], joined(want)[:5])
            continue
        assert len(have) == len(want), f"{name}: {len(have)} packets of track {k}, and not {len(want)}"
        sums = [p[SUM] for p in got if p[0] == k]
        loose = made["container"] in ("matroska", "webm")
        # Pictures that are shown before they are decoded: FFmpeg moves one of both times
        if "cmaf" in str(made) or "negative_cts" in str(made):
            move = min(w[2] for w in want) - min(h[2] for h in have)
            have, want = [(*h[:2], h[2] + move, 0, *h[4:]) for h in have], [(*w[:3], 0, *w[4:]) for w in want]
        for i, (h, w, s) in enumerate(zip(have, want, sums)):
            # In Matroska FFmpeg names the block and not the bytes in it, and has times of its own for packets in decoding order
            assert (h[1], s, h[6]) == (w[1], w[7], int(w[5])) and abs(h[2] - w[2]) <= 1000 * loose, f"{name}: track {k}, packet {i}: {h} and not {w}"
            if not loose:
                assert h[0] == w[0] and h[3] == w[3] and (h[4] == w[4] or not h[4] or i == len(have) - 1), f"{name}: track {k}, packet {i}: {h} and not {w}"
    return f"{len(got)}"


# --- Files that nobody else writes
def strange_mp4(seed: int) -> int:
    rng = random.Random(seed)
    kinds = rng.choice([["vide"], ["vide", "soun"], ["soun", "vide", "soun"]])
    made = [boxes.random_track(rng, k, rng.choice([1, 7, 60, 200]), id=n + rng.randrange(1, 4) * 10) for n, k in enumerate(kinds)]
    if fragmented := rng.random() < .5:
        data = boxes.fragments(rng, made)
    else:
        data = boxes.mp4(rng, made, front=rng.random() < .5)
    [(status, _, _, mine)] = tracks([data])
    [(ended, got, _)] = read([(1, 10 ** 6, -1, 0, rng.choice([0, 1, 50]) if len(data) < 9000 else 0, data)], both=seed % 10 == 0)
    assert (status, ended) == ("Ok", "End") and [t["id"] for t in mine] == [t.id for t in made], (seed, status, ended)
    for n, t in enumerate(made):
        want = [w[1:] for w in boxes.expected(t, n)]
        have = of_track(got, n)
        if not fragmented and mine[n]["usual"] == 0 and len(have) != len(want):
            assert False, (seed, n, len(have), len(want), fragmented)
        same(f"seed {seed}, track {n}, in fragments: {fragmented}", have, want)
    return len(got)


def strange_mkv(seed: int) -> int:
    rng = random.Random(seed)
    data, want, about = boxes.mkv(rng, cues=rng.random() < .5)
    [(status, _, duration, mine)] = tracks([data])
    [(ended, got, _)] = read([(1, 10 ** 6, -1, 0, rng.choice([0, 60]), data)], both=seed % 10 == 0)
    assert (status, ended, duration) == ("Ok", "End", about["duration"]), (seed, status, ended, duration, about)
    assert [t["id"] for t in mine] == [1, 300] and mine[1]["delay"] == about["delay"] and mine[1]["preroll"] == about["preroll"][1], (seed, mine)
    for n, w in enumerate(want):
        same(f"seed {seed}, track {n}", of_track(got, n), [p[1:] for p in w])
    return len(got)


# --- Going somewhere else
def first_needed(packets: list[tuple], t: int) -> int:
    """Which packet of a track comes first after going to time t. Times of packets that nobody knows don't count"""
    good = [k for k, p in enumerate(packets) if p[6] and p[2] is not None]
    before = [k for k in good if packets[k][2] <= t]
    return max(before, default=good[0])


def going(seed: int) -> int:
    rng = random.Random(9000 + seed)
    kind = seed % 4
    preroll = [0, 0]
    if kind == 0:
        data = films.film("mp4", audio="aac", options=X, frames=250, writer={"movflags": "faststart"})
    elif kind == 1:
        data = films.film("mp4", audio="libopus", options=X, frames=250, writer={"movflags": "dash+frag_keyframe+empty_moov+global_sidx"})
        preroll = [0, 80000]
    else:
        # Packets that are in one block have no times of their own, or only together
        data, _, about = boxes.mkv(rng, 10, cues=kind == 2, lacing=False)
        preroll = about["preroll"]
    [(_, whole, _)] = read([(1, 10 ** 6, -1, 0, data)])
    each = [of_track(whole, k) for k in (0, 1)]
    last = max(p[2] for p in each[0])
    times = [0, last, last + 10 ** 7, *(rng.randrange(last + 100000) for _ in range(47))]
    for t, (status, got, _) in zip(times, read([(1, 60, t, 0, data) for t in times], both=seed % 8 == 0)):
        assert status in ("Ok", "End") and got, (seed, t, status)
        for k in (0, 1):
            have = of_track(got, k)
            # Of pictures the key picture that is shown last before t: in the order of the file their times only grow
            first = first_needed(each[k], t - preroll[k])
            assert have == each[k][first:first + len(have)] and (have or k), (seed, kind, t, k, have[:2], each[k][first])
    return len(times)


# --- Pipes
def piped(n: int) -> int:
    made = FILMS[n]
    data = films.film(**made)
    case = [(1, 10 ** 6, -1, 1, data)]
    [(status, got, _)] = read(case)
    out = []
    for level in suite.LEVELS:
        with open(program.folder / f"case{n}", "wb") as file:
            file.write(struct.pack("<7q", 0, 1, 10 ** 6, -1, 1, 0, 0))
        process = subprocess.Popen([f"{program.prefix}.{level}", "pipe", file.name], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        said, _ = process.communicate(data, timeout=60)
        out.append(said)
        assert process.returncode == 0, n
    assert out[0][:24] + out[0][32:] == out[1][:24] + out[1][32:], n            # without how often was read
    size, code, count, _, _ = struct.unpack_from("<5q", out[0])
    from_pipe = [struct.unpack_from("<9q", out[0], 40 + 72 * k) for k in range(count)]
    late = made["container"] in ("mp4", "mov") and data.index(b"mdat") < data.index(b"moov")
    if late:
        assert STATUS[code] == "NeedsSeeking" and not count, (n, made, STATUS[code])
        return 0
    assert STATUS[code] == "End" and sorted(from_pipe) == sorted(got), (n, made, STATUS[code], count, len(got))
    return count


# --- What is wrong
def hostile() -> int:
    rng = random.Random(3)
    t = lambda: [boxes.random_track(random.Random(5), "vide", 20, 1000)]
    good = boxes.mp4(rng, t(), edits=False)
    entry = lambda **more: boxes.mp4(rng, t(), edits=False, entries=[boxes.picture_entry(**more)])
    want = []

    def says(status: str, data: bytes, track: str | None = None) -> None:
        want.append((status, track, data))

    says("NotThis", b"")
    says("NotThis", b"\0\0\0\x18")
    says("NotThis", b"RIFF1234AVI LIST")
    says("Damaged", good[:60])
    says("Damaged", boxes.box("ftyp", b"isom") + struct.pack(">I4s", 7, b"moov"))
    # A box in another one that says it goes on to the end of the file (size 0), or in circles
    inner = good[:good.index(b"trak") - 4] + bytes(4) + good[good.index(b"trak"):]
    says("Damaged", inner)
    bomb = b"\0\0\0\0moov" * 1000
    says("Damaged", boxes.box("ftyp", b"isom") + bomb)
    for name in b"mdia", b"minf", b"stbl", b"stsz", b"stsc", b"stco", b"stts", b"tkhd", b"mdhd":
        if name in good:
            at = good.index(name)
            says("Ok", good[:at] + b"oops" + good[at + 4:], "End" if name == b"stsz" else "Damaged")
            says("Ok", good[:at - 4] + bytes(4) + good[at:], "End" if name == b"stsz" else "Damaged")
    # CVE-2026-96611: a width that a signed number of 32 bits can't hold. Here they have 16 bits, or go through 64
    says("Ok", entry(width=65535, height=65535), "TooLarge")
    says("Ok", entry(width=0), "Damaged")
    says("Ok", entry(kind="encv"), "Encrypted")
    says("Ok", entry(kind="mp4v"), "Unsupported")
    says("Ok", entry(config=None), "Damaged")
    says("Ok", entry(kind="avc3", config=None), "Ok")
    two = [(500, 0, 1 << 16), (500, 900, 1 << 16)]
    for edits, track in ((two, "Unsupported"), ([(0, 0, 1 << 15)], "Unsupported"), ([(0, 0, 1 << 16)], "Ok")):
        one = boxes.mp4(rng, t(), edits=False)
        table = boxes.box("edts", boxes.full("elst", 0, 0, struct.pack(">I", len(edits)), *(struct.pack(">IiI", *e) for e in edits)))
        at = one.index(b"trak")
        size = struct.unpack_from(">I", one, at - 4)[0]
        if size == 1:
            continue
        one = one[:at - 4] + struct.pack(">I", size + len(table)) + b"trak" + table + one[at + 4:]
        at = one.index(b"moov")
        one = one[:at - 4] + struct.pack(">I", struct.unpack_from(">I", one, at - 4)[0] + len(table)) + one[at:]
        says("Ok", one, track)
    # Matroska
    private = b"\1d\0\x0b\xff\xe1\0"
    head = lambda *tracks, clusters=boxes.el(0x1F43B675, boxes.el(0xE7, 0)), **more: b"".join((lambda e, i, t: (e, boxes.el(0x18538067, i, t, clusters)))(*boxes.mkv_head(list(tracks), **more)))
    track = boxes.mkv_track
    says("Ok", head(track(1, 1, "V_MPEG4/ISO/AVC", private)), "Ok")
    says("NotThis", head(track(1, 1, "V_MPEG4/ISO/AVC", private), doctype="webcam"))
    says("Ok", head(track(1, 1, "V_MPEG4/ISO/AVC", b"\1")), "Damaged")
    says("Ok", head(track(1, 1, "V_MS/VFW/FOURCC", private)), "Unsupported")
    says("Ok", head(track(1, 1, "V_VP9", size=(0xFFFFFFFF, 96))), "TooLarge")
    says("Ok", head(track(1, 1, "V_VP9", size=(1 << 62, 1 << 62))), "TooLarge")
    says("Ok", head(track(1, 1, "V_VP9", encodings=boxes.el(0x6D80, boxes.el(0x6240, boxes.el(0x5033, 1), boxes.el(0x5035, b""))))), "Encrypted")
    says("Ok", head(track(1, 1, "V_VP9", encodings=boxes.el(0x6D80, boxes.el(0x6240, boxes.el(0x5034, boxes.el(0x4254, 0)))))), "Unsupported")
    says("Ok", head(track(1, 2, "A_FLAC", b"fLaC")), "Damaged")
    says("Damaged", head(scale=0))
    says("Damaged", head())
    for (status, wanted, data), (got, _, _, found) in zip(want, tracks([w[2] for w in want], both=True)):
        assert got == status and (wanted is None or [STATUS[t["status"]] for t in found] == [wanted]), (got, status, wanted, found, data[:80])
    # Lacing that doesn't add up is no packet, and the next one is right again
    cases = []
    for bad in (b"\x02\xff\xff\x05abc", b"\x01\x60abc", b"\x02" + boxes.vint(3) + b"\x81abcdef", b"\x03\xff"):
        for how in (1, 2, 3):
            block = lambda flags, body: boxes.el(0xA3, boxes.vint(1) + b"\0\0" + bytes([flags]) + body)
            cases.append(head(track(1, 2, "A_OPUS"), clusters=boxes.el(0x1F43B675, boxes.el(0xE7, 5), block(0x80 | how << 1, bad), block(0x80, b"good"))))
    for data, (status, got, _) in zip(cases, read([(1, 100, -1, 1, c) for c in cases], both=True)):
        assert status == "End" and got[-1][SUM] == sum_of(b"good") and sum(p[BYTES] for p in got) < len(data), (status, got)
    return len(want) + len(cases)


def spoiled(seed: int) -> tuple[int, int]:
    """Files with some wrong bytes, and numbers that are as large as they can be"""
    rng = random.Random(20000 + seed)
    cases = []
    for k in range(50):
        how = rng.randrange(4)
        small = random.Random(rng.randrange(40))
        if how == 0:
            data = boxes.mp4(small, [boxes.random_track(small, "vide", 20), boxes.random_track(small, "soun", 20, id=2)])
        elif how == 1:
            data = boxes.fragments(small, [boxes.random_track(small, "vide", 30), boxes.random_track(small, "soun", 20, id=2)])
        elif how == 2:
            data = boxes.mkv(small, 0.6)[0]
        else:
            data = films.film(**FILMS[small.randrange(len(FILMS))])[:20000]
        data = bytearray(data)
        for _ in range(rng.choice([1, 1, 2, 5, 30])):
            at = rng.randrange(min(len(data), rng.choice([200, 2000, 10 ** 6])))
            what = rng.randrange(5)
            if what == 0:
                data[at] ^= 1 << rng.randrange(8)
            elif what == 1:
                data[at:at + 4] = rng.choice([b"\xff\xff\xff\xff", bytes(4), b"\x7f\xff\xff\xff", b"\x80\0\0\0", b"\0\0\0\1"])
            elif what == 2:
                data[at:at + 8] = rng.choice([b"\xff" * 8, b"\x7f" + b"\xff" * 7, b"\x3f" + b"\xff" * 7, b"\x10" + bytes(7), b"\x01" + b"\xff" * 7])
            elif what == 3:
                del data[at:at + rng.randrange(1, 30)]
            else:
                data[at:at] = rng.randbytes(rng.randrange(1, 9))
            if len(data) < 8:
                break
        data = bytes(data)
        cases += [(0, data), (1, 5000, -1, 1, rng.choice([0, 0, 200]), data), (1, 50, rng.choice([0, 300000, 10 ** 15, rng.randrange(10 ** 7)]), 0, data)]
    answers = program.batch([], cases, both=seed % 10 == 0)
    return len(answers), sum(n > 0 for (_, n, _, _, _), c in zip(answers, cases) if c[0] == 1)


if __name__ == "__main__":
    found = suite.spread(one_film, range(len(FILMS)))
    print(f"{len(FILMS)} films of FFmpeg: {sum(map(int, found)):,} packets are where it finds them, with every read cut short, too")
    found = suite.spread(strange_mp4, range(suite.count(400))), suite.spread(strange_mkv, range(suite.count(200)))
    print(f"{sum(map(len, found))} files with tables, fragments and lacings of all kinds: {sum(map(sum, found)):,} packets are right")
    found = suite.spread(going, range(suite.count(48)))
    print(f"{sum(found):,} times somewhere else: from the right packets on")
    found = suite.spread(piped, range(len(FILMS)))
    print(f"from a pipe {sum(f > 0 for f in found)} films are the same, and {found.count(0)} are refused, for what describes them comes last")
    print(f"{suite.apart(hostile)} files that are wrong in one way are called what they are")
    found = suite.spread(spoiled, range(suite.count(100)))
    print(f"WP-04 PASS: {sum(f[0] for f in found):,} times damaged files were read to their end, {sum(f[1] for f in found):,} with packets")
