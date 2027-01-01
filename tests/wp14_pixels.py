#!/usr/bin/env python3
"""WP-VID-14, 15, 16, 23 (AT-VID-16, 17, 21, 24): the pixels of films that need no graphics hardware, and of those that do.

- All 2^24 colours with 8 bits, by five formulas and in both ranges, and pictures of all forms with 8 and 10 bits: no colour is further than 1 of 255 from the formulas of ITU-R, worked out with whole numbers.
- Other sizes, parts of pictures and turned ones are what a calculation with real numbers gives, to 1 of 255.
- A recording of a screen: every pixel comes back, two recordings are the same bytes, FFmpeg finds the same packets at the same times in it, and a small decoder written here reads the same pictures.
- Motion JPEG is what libjpeg makes of it, also where the tables for Huffman's codes are left out.
"""

from fractions import Fraction
from pathlib import Path
import io
import random
import struct
import subprocess
import tempfile

import suite
import films
import av
import numpy
from PIL import Image, ImageDraw

program = suite.Program(Path(__file__).with_suffix(".npk"))
STATUS = suite.enum("VideoStatus", "contracts/video_types.npk")
MATRICES = {1: (2126, 722), 4: (3000, 1100), 6: (2990, 1140), 7: (2120, 870), 9: (2627, 593)}        # how bright red and blue are, in 10,000ths


def exact(y, u16, v16, matrix: int, full: bool, ten: bool) -> numpy.ndarray:
    """Blue, green and red by the formulas, rounded at the very end. Colours are 16ths."""
    kr, kb = MATRICES[matrix]
    kg, k = 10000 - kr - kb, 4 if ten else 1
    yr, cr = ((1023, 1023) if ten else (255, 255)) if full else (219 * k, 224 * k)
    a = (y.astype(numpy.int64) - (0 if full else 16 * k)) * 255 * 16 * 10000 * cr
    u, v = ((c.astype(numpy.int64) - 16 * 128 * k) * 255 * yr for c in (u16, v16))
    below = yr * cr * 16 * 10000
    parts = ((a + 2 * (10000 - kb) * u, below), (a * kg - 2 * (10000 - kb) * kb * u - 2 * (10000 - kr) * kr * v, below * kg), (a + 2 * (10000 - kr) * v, below))
    return numpy.stack([numpy.clip((2 * n + d) // (2 * d), 0, 255) for n, d in parts], -1)


def all_colors(case) -> str:
    matrix, full = case
    out = numpy.frombuffer(program.batch([], [(0, matrix, full, b"")], both=True)[0][4], numpy.uint8).reshape(-1, 4)
    at = numpy.arange(1 << 24)
    worst, same = 0, 0
    for part in numpy.array_split(at, 16):
        off = numpy.abs(out[part, :3] - exact(part & 255, 16 * (part >> 8 & 255), 16 * (part >> 16), matrix, bool(full), False))
        worst, same = max(worst, int(off.max())), same + int((off == 0).sum())
    assert worst <= 1 and (out[:, 3] == 255).all()
    return f"matrix {matrix}, {'full' if full else 'narrow'} range: {100 * same / (3 << 24):.3f} % of all colours are exact, and none is off by more than {worst}"


def between(c: numpy.ndarray, n: int, axis: int, halved: bool, center: bool) -> numpy.ndarray:
    """4 times the colours at each of n places, going evenly from one that is there to the next"""
    at = numpy.arange(n)
    if not halved:
        return 4 * numpy.take(c, at, axis)
    q = 2 * at - center
    low, part = numpy.clip(q >> 2, 0, c.shape[axis] - 1), q & 3
    high = numpy.clip((q >> 2) + 1, 0, c.shape[axis] - 1)
    part = part.reshape(-1, 1) if axis == 0 else part
    return (4 - part) * numpy.take(c, low, axis) + part * numpy.take(c, high, axis)


def picture(n: int) -> str:
    """A picture of any form and size, whose rows may have something behind them"""
    ask = random.Random(f"picture {n}")
    many = numpy.random.default_rng(n)
    form = n % 5
    w, h = (2048, 2048) if n < 5 else (ask.choice([1, 2, 3, ask.randint(1, 80)]), ask.choice([1, 2, 3, ask.randint(1, 80)]))
    ten, both = form == 4, form >= 3
    half_x, half_y = form != 2, form in (0, 3, 4)
    cw, ch = (w + 1) // 2 if half_x else w, (h + 1) // 2 if half_y else h
    y, u, v = (many.integers(0, 1024 if ten else 256, s) for s in ((h, w), (ch, cw), (ch, cw)))
    pad, color_pad = ask.randint(0, 9), ask.randint(0, 9)

    def plane(a, more):
        raw = (a << 6).astype("<u2").view(numpy.uint8) if ten else a.astype(numpy.uint8)
        return numpy.pad(raw, ((0, 0), (0, more)), constant_values=77).tobytes(), raw.shape[1] + more
    first, stride = plane(y, pad)
    second, color_stride = plane(numpy.stack([u, v], -1).reshape(ch, 2 * cw) if both else u, color_pad)
    third = b"" if both else plane(v, color_pad)[0]
    cx, cy, matrix, full = ask.randint(0, 1), ask.randint(0, 1), ask.choice([*MATRICES, 5, 10, 2]), ask.randint(0, 1)
    how = form | w << 4 | h << 20 | cx << 36 | cy << 37 | full << 38 | matrix << 40
    good, *_, out = program.batch([], [(1, how, stride, color_stride, len(first), len(second), first + second + third)], both=True)[0]
    real = {5: 6, 10: 9, 2: 1 if h >= 720 else 6}.get(matrix, matrix)
    u16, v16 = (between(between(c, h, 0, half_y, cy), w, 1, half_x, cx) for c in (u, v))
    off = numpy.abs(numpy.frombuffer(out, numpy.uint8).reshape(h, w, 4)[..., :3] - exact(y, u16, v16, real, bool(full), ten))
    assert good == 1 and off.max() <= 1, (n, form, w, h, off.max())
    # With a byte less it isn't a picture, and rows that are too short aren't, either
    cut = color_pad + 1
    a_little = (len(first), len(second) - (cut if both else 0), (first + second + third)[:-cut])
    assert program.batch([], [(1, how, stride, color_stride, *a_little)])[0][0] == 0 and program.batch([], [(1, how, stride - pad - 1, color_stride, len(first), len(second), first + second + third)])[0][0] == 0
    return f"form {form}, {w} x {h}"


def taps(old: int, new: int) -> numpy.ndarray:
    """What each old pixel counts for each new one"""
    t = numpy.zeros((new, old))
    for i in range(new):
        if old <= 2 * new:
            at = max(Fraction(0), min(Fraction((2 * i + 1) * old, 2 * new) - Fraction(1, 2), Fraction(old - 1)))
            k = int(at)
            t[i, k] += float(1 - (at - k))
            if at > k:
                t[i, k + 1] += float(at - k)
        else:
            low, high = Fraction(i * old, new), Fraction((i + 1) * old, new)
            for k in range(int(low), old):
                if k >= high:
                    break
                t[i, k] = float((min(high, k + 1) - max(low, k)) / (high - low))
    return t


def size(n: int) -> str:
    """A part of a picture, in another size and turned"""
    ask = random.Random(f"size {n}")
    w, h = ask.randint(1, 90), ask.randint(1, 90)
    left, top = ask.randint(0, w - 1), ask.randint(0, h - 1)
    pw, ph = ask.randint(1, w - left), ask.randint(1, h - top)
    turn = ask.choice([0, 90, 180, 270])
    nw, nh = (pw, ph) if n % 5 == 0 else (ask.randint(1, 200), ask.randint(1, 200)) if n % 5 == 1 else (ask.randint(1, pw), ask.randint(1, ph))
    if turn % 180:
        nw, nh = nh, nw
    more = 4 * ask.randint(0, 3)
    source = numpy.random.default_rng(n).integers(0, 256, (h, w, 4), numpy.uint8)
    if n % 3 == 0:
        source[:] = numpy.indices((h, w, 4)).sum(0) % 256
    rows = b"".join(r.tobytes() + bytes(more) for r in source)
    good, *_, out = program.batch([], [(2, 4 * w + more, left | top << 15 | pw << 30 | ph << 45, turn, nw | nh << 20, rows)], both=True)[0]
    out = numpy.frombuffer(out, numpy.uint8).reshape(nh, nw, 4)
    uw, uh = (nh, nw) if turn % 180 else (nw, nh)
    part = source[top:top + ph, left:left + pw, :3].astype(float)
    want = numpy.rot90(numpy.einsum("ij,jkc,lk->ilc", taps(ph, uh), part, taps(pw, uw)), -(turn // 90))
    assert good == 1 and (out[..., 3] == 255).all()
    off = numpy.abs(out[..., :3] - want).max()
    assert off <= 0.6 and ((uw, uh) != (pw, ph) or off == 0), f"size {n}: {w}x{h} {pw}x{ph} {nw}x{nh} {turn}: {off}"
    return f"{pw} x {ph} -> {nw} x {nh}"


def shown() -> str:
    """How large a picture is shown: with square pixels, in the right direction, within what is wanted, and never larger than it is"""
    ask, cases = random.Random("shown"), []
    for _ in range(2000):
        cases.append((3, ask.randint(1, 8192), ask.randint(1, 8192), ask.choice([(1, 1), (4, 3), (8, 9), (64, 45), (ask.randint(1, 20), ask.randint(1, 20))]), ask.choice([0, 90, 180, 270]), ask.choice([0, ask.randint(1, 4000)]), ask.choice([0, ask.randint(1, 4000)])))
    got = program.batch([], [(3, w, h, ax | ay << 20 | turn << 40, mw, mh, b"") for _, w, h, (ax, ay), turn, mw, mh in cases], both=True)
    for (_, w, h, (ax, ay), turn, mw, mh), (gw, gh, *_) in zip(cases, got):
        ww, wh = Fraction(w * ax, ay) if ax > ay else Fraction(w), Fraction(h * ay, ax) if ay > ax else Fraction(h)
        ww, wh = min(ww, Fraction(8192)), min(wh, Fraction(8192))
        if turn % 180:
            ww, wh = wh, ww
        by = min(Fraction(1), Fraction(mw) / ww if mw else Fraction(1), Fraction(mh) / wh if mh else Fraction(1))
        assert abs(gw - max(1, ww * by)) <= 1 + ww / wh and abs(gh - max(1, wh * by)) <= 1 + wh / ww and (not mw or gw <= mw) and (not mh or gh <= mh), (w, h, ax, ay, turn, mw, mh, gw, gh)
    return "2,000 sizes are right"


# --- QOI-Stream
def lz4(b: bytes) -> bytes:
    """A block of LZ4, the simplest way"""
    out, i = bytearray(), 0
    while i < len(b):
        token = b[i]
        i += 1
        n = token >> 4
        if n == 15:
            while True:
                n += b[i]
                i += 1
                if b[i - 1] != 255:
                    break
        out += b[i:i + n]
        i += n
        if i == len(b):
            return bytes(out)
        back = b[i] | b[i + 1] << 8
        i += 2
        n = (token & 15) + 4
        if token & 15 == 15:
            while True:
                n += b[i]
                i += 1
                if b[i - 1] != 255:
                    break
        for _ in range(n):
            out.append(out[-back])
    return bytes(out)


def frames_of(packets: list[bytes], w: int, h: int):
    """The pictures in packets of QOI-Stream, by what the head of src/pixels/qoi_stream.npk says of them"""
    now = None
    for b in packets:
        magic, kind, log2, zero, plain, packed = struct.unpack_from("<4sBBHII", b)
        assert magic == b"NQS1" and log2 == 6 and zero == 0 and 16 + packed == len(b)
        data = lz4(b[16:])
        assert len(data) == plain
        if kind == 0:
            now = numpy.array(Image.open(io.BytesIO(data)).convert("RGBA"))
            assert now.shape == (h, w, 4)
        elif kind == 1:
            across, down = (w + 63) // 64, (h + 63) // 64
            bits = (across * down + 7) // 8
            tiles = [i for i in range(across * down) if data[i // 8] >> i % 8 & 1]
            image = numpy.array(Image.open(io.BytesIO(data[bits:])).convert("RGBA"))
            assert image.shape == (64 * len(tiles), 64, 4)
            now = now.copy()
            for k, i in enumerate(tiles):
                x, y = 64 * (i % across), 64 * (i // across)
                tw, th = min(64, w - x), min(64, h - y)
                tile = image[64 * k:64 * k + 64]
                assert (tile[th:] == tile[th - 1]).all() and (tile[:, tw:] == tile[:, tw - 1:tw]).all()
                assert (now[y:y + th, x:x + tw] != tile[:th, :tw]).any()        # only what has changed
                now[y:y + th, x:x + tw] = tile[:th, :tw]
        else:
            assert kind == 2 and plain == packed == 0
        yield now[..., [2, 1, 0, 3]]


def screen(ask: random.Random, w: int, h: int, n: int) -> list[bytes]:
    """What a screen might show: windows that come and go, text, something that moves, and mostly nothing new"""
    image = Image.new("RGB", (w, h), (24, 26, 30))
    draw = ImageDraw.Draw(image)
    out = []
    for k in range(n):
        for _ in range(ask.choice([0, 0, 1, 1, 2])):
            x, y = ask.randint(-20, w), ask.randint(-20, h)
            what = ask.randrange(4)
            color = tuple(ask.randrange(256) for _ in range(3))
            if what == 0:
                draw.rectangle((x, y, x + ask.randint(1, w), y + ask.randint(1, h)), color)
            elif what == 1:
                draw.text((x, y), f"frame {k}", color)
            elif what == 2:
                draw.ellipse((x, y, x + 30, y + 30), color)
            else:
                part = Image.frombytes("RGB", (min(w, 20), min(h, 20)), ask.randbytes(3 * min(w, 20) * min(h, 20)))
                image.paste(part, (max(x, 0), max(y, 0)))
        out.append(numpy.array(image)[..., [2, 1, 0]])
    return out


def recording(n: int) -> str:
    ask = random.Random(f"recording {n}")
    w, h, count = [(250, 190, 300), (640, 360, 130), (64, 64, 10), (1, 1, 5), (65, 129, 40), (1283, 721, 12)][n]
    pictures = screen(ask, w, h, count)
    times, t = [], ask.choice([0, 1234])
    for _ in pictures:
        times.append(t)
        t += ask.choice([16667, 16666, 1, 33333, 100000, 5000000 if count < 50 else 40000])
    raw = struct.pack("<4q", w, h, count, t)
    for p, at in zip(pictures, times):
        alpha = numpy.random.default_rng(at).integers(0, 256, (h, w, 1), numpy.uint8)                # doesn't count
        raw += struct.pack("<q", at) + numpy.concatenate([p, alpha], -1).tobytes()
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder, "raw")
        source.write_bytes(raw)
        files = []
        for level in "O0", "O2", "O2":
            with open(Path(folder, "film.mkv"), "wb") as f:
                subprocess.run([f"{program.prefix}.{level}", "record", source], stdout=f, check=True)
            files.append(Path(folder, "film.mkv").read_bytes())
        assert files[0] == files[1] == files[2], "two recordings aren't the same"
        piped = subprocess.run([f"{program.prefix}.O2", "record", source], stdout=subprocess.PIPE, check=True).stdout
    film = files[0]
    for data, whole in (film, True), (piped, False):
        with av.open(io.BytesIO(data)) as c:
            s = c.streams.video[0]
            packets = [p for p in c.demux(s) if p.size]
            assert [round(p.pts * p.time_base * 1000000) for p in packets] == times
            keys = [k for k, p in enumerate(packets) if p.is_keyframe]
            assert keys == list(range(0, count, 120)), keys
            assert not whole or c.duration == t, (c.duration, t)
            stored = [bytes(p) for p in packets]
    for k, (got, want) in enumerate(zip(frames_of(stored, w, h), pictures, strict=True)):
        assert (got[..., :3] == want).all() and (got[..., 3] == 255).all(), f"picture {k}"
    for level in "O0", "O2":
        shown_ = pieces(subprocess.run([f"{program.prefix}.{level}", "show", "0", "0", "-1"], input=film, stdout=subprocess.PIPE, check=True).stdout)
        assert [a[0] for a in shown_] == times and all(a[3] == 0 and (numpy.frombuffer(a[4], numpy.uint8).reshape(h, w, 4)[..., :3] == p).all() for a, p in zip(shown_, pictures, strict=True))
    # Anywhere in it at most 120 pictures have to be read
    with tempfile.NamedTemporaryFile() as f:
        f.write(film)
        f.flush()
        for _ in range(12):
            k = ask.randrange(count)
            with open(f.name, "rb") as again:
                some = pieces(subprocess.run([f"{program.prefix}.O2", "show", "0", "0", str(times[k])], stdin=again, stdout=subprocess.PIPE, check=True).stdout)
            first = count - len(some)
            assert first == k - k % 120 and some[0][0] == times[first], (k, first)
            assert (numpy.frombuffer(some[k - first][4], numpy.uint8).reshape(h, w, 4)[..., :3] == pictures[k]).all()
    return f"{count} pictures of {w} x {h}: {len(film) / (3 * w * h * count):.3f} of what they are"


def pieces(out: bytes) -> list[tuple]:
    got, at = [], 0
    while at < len(out):
        n, *numbers = struct.unpack_from("<5q", out, at)
        got.append((*numbers, out[at + 40:at + 40 + n]))
        at += 40 + n
    return got


# --- Motion JPEG
def without_tables(jpeg: bytes) -> bytes:
    """Without the tables for Huffman's codes, as many cameras write it"""
    out, at = jpeg[:2], 2
    while jpeg[at + 1] != 0xDA:
        n = 2 + int.from_bytes(jpeg[at + 2:at + 4])
        out += b"" if jpeg[at + 1] == 0xC4 else jpeg[at:at + n]
        at += n
    return out + jpeg[at:]


def motion_jpeg(n: int) -> str:
    """Films of images: of FFmpeg and of libjpeg, in other forms of colour, and with pixels that aren't square"""
    ask = random.Random(f"jpeg {n}")
    w, h = ask.choice([(160, 120), (161, 91), (33, 47)])
    sampling = ask.choice([0, 1, 2])
    images, file = [], io.BytesIO()
    with av.open(file, "w", format=["matroska", "mov", "mp4"][n % 3]) as c:
        s = c.add_stream("mjpeg", rate=25)
        s.codec_context.width, s.codec_context.height, s.codec_context.pix_fmt = w, h, "yuvj420p"
        aspect = ask.choice([Fraction(1), Fraction(4, 3), Fraction(8, 9)])
        s.codec_context.sample_aspect_ratio = aspect
        for k in range(12):
            x, y = numpy.meshgrid(numpy.arange(w), numpy.arange(h))
            a = numpy.stack([(x * 3 + 9 * k) % 256, (y * 2 + x) % 256, 128 + 100 * numpy.sin((x + y + k) / 17)], -1).astype(numpy.uint8)
            b = io.BytesIO()
            Image.fromarray(a).save(b, "JPEG", quality=ask.choice([60, 90]), subsampling=sampling)
            data = b.getvalue()
            images.append(numpy.array(Image.open(io.BytesIO(data)).convert("RGB"))[..., ::-1])
            p = av.Packet(without_tables(data) if k % 3 == 1 else data)
            p.stream, p.pts, p.dts, p.time_base, p.duration, p.is_keyframe = s, k, k, Fraction(1, 25), 1, True
            c.mux(p)
    for level in "O0", "O2":
        with tempfile.TemporaryFile() as f:
            f.write(file.getvalue())
            f.seek(0)
            got = pieces(subprocess.run([f"{program.prefix}.{level}", "show", "0", "0", "-1"], stdin=f, stdout=subprocess.PIPE, check=True).stdout)
        assert len(got) == 12
        for k, (t, gw, gh, status, pixels) in enumerate(got):
            a = numpy.frombuffer(pixels, numpy.uint8).reshape(gh, gw, 4)
            assert STATUS[status] == "Ok" and abs(t - 40000 * k) < 1000, (k, STATUS[status], t)
            if aspect == 1:
                assert (gw, gh) == (w, h) and numpy.abs(a[..., :3].astype(int) - images[k]).max() <= 2, numpy.abs(a[..., :3].astype(int) - images[k]).max()
            else:
                assert abs(Fraction(gw, gh) / (Fraction(w, h) * aspect) - 1) < Fraction(1, 20), (gw, gh, w, h, aspect)
    return f"12 images of {w} x {h}"


def hostile(n: int) -> str:
    """Packets with wrong bytes, and ones that are too short: each says that something is wrong, or is a picture, and the builds agree"""
    ask = random.Random(f"hostile {n}")
    if n % 2:
        w, h = ask.choice([(200, 130), (64, 64), (65, 1)])
        pictures = screen(ask, w, h, 20)
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "raw")
            source.write_bytes(struct.pack("<4q", w, h, 20, 21 * 40000) + b"".join(struct.pack("<q", 40000 * k) + numpy.pad(p, ((0, 0), (0, 0), (0, 1))).tobytes() for k, p in enumerate(pictures)))
            film = program.run("record", source)
        with av.open(io.BytesIO(film)) as c:
            packets = [bytes(p) for p in c.demux() if p.size]
    else:
        w, h = 48, 40
        packets = []
        for k in range(20):
            b = io.BytesIO()
            Image.frombytes("RGB", (w, h), ask.randbytes(3 * w * h)).save(b, "JPEG", quality=50, progressive=k % 4 == 3)
            packets.append(b.getvalue())
    cases = []
    for _ in range(25):
        some = []
        for p in packets:
            p = bytearray(p)
            for _ in range(ask.choice([0, 0, 1, 1, 3])):
                what = ask.randrange(4)
                at = ask.randrange(min(len(p), ask.choice([24, 700, 10 ** 9]))) if p else 0
                if what == 0 and p:
                    p[at] = ask.randrange(256)
                elif what == 1 and p:
                    p[at] ^= 1 << ask.randrange(8)
                elif what == 2:
                    del p[at:]
                elif len(p) >= 16:
                    struct.pack_into("<I", p, ask.choice([8, 12]), ask.choice([0, 1, 21, 22, 2 ** 31, 2 ** 32 - 1, ask.randrange(100000)]))
            if ask.random() < 0.95:
                some.append(bytes(p))
        cases.append((4, 1 - n % 2, w | h << 20, b"".join(struct.pack("<q", len(p)) + p for p in some)))
    got = program.batch([], cases, both=True)
    said = {STATUS[v] for *_, b in got for v in struct.unpack(f"<{len(b) // 8}q", b)[::2]}
    return f"{'QOI-Stream' if n % 2 else 'JPEG'}: {len(packets) * 25} packets, {', '.join(sorted(said))}"


PARTS = {"all_colors": (all_colors, lambda: [(m, f) for m in MATRICES for f in (0, 1)]), "picture": (picture, lambda: range(suite.count(400))), "size": (size, lambda: range(suite.count(600))),
         "recording": (recording, lambda: range(6)), "motion_jpeg": (motion_jpeg, lambda: range(12)), "hostile": (hostile, lambda: range(suite.count(100)))}


def main() -> None:
    print("   ", suite.apart(shown))
    for name, (part, items) in PARTS.items():
        lines = suite.spread(part, list(items()), 5)
        for line in lines if len(lines) <= 12 else lines[:3]:
            print("   ", line)
        print(f"   {name}: {len(lines)} are right")
    print("WP-14 PASS: colours, sizes, recordings of a screen, and Motion JPEG")


if __name__ == "__main__":
    main()
