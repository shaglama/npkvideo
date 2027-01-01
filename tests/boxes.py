"""Writes MP4 and Matroska files in all the ways that the standards allow and FFmpeg never does, together with what has to be found in them. Packets are random bytes: nobody decodes them here."""

from dataclasses import dataclass, field
import random
import struct


@dataclass
class Packet:
    data: bytes
    dts: int                # of the units of the track, before any edit
    shift: int              # from decoding to showing
    delta: int
    key: bool
    place: int = -1


@dataclass
class Track:
    kind: str               # "vide" or "soun"
    scale: int
    packets: list[Packet]
    offset: int = 0         # what an edit list adds
    until: int | None = None
    id: int = 1
    preroll_us: int = 0


def us(t: int, scale: int) -> int:
    return (2000000 * t + scale) // (2 * scale)


def expected(track: Track, n: int) -> list[tuple]:
    """(track, place, bytes, pts, dts, duration, discard, key) of each packet, as the library should find it"""
    found = []
    for p in track.packets:
        over = 0 if track.until is None else min(max(p.dts + p.shift + p.delta - track.until, 0), p.delta)
        found.append((n, p.place, len(p.data), us(p.dts + p.shift + track.offset, track.scale), us(p.dts + track.offset, track.scale), us(p.delta, track.scale), us(over, track.scale), int(p.key)))
    return found


def random_track(rng: random.Random, kind: str, count: int, scale: int | None = None, id: int = 1) -> Track:
    scale = scale or rng.choice([1000, 12800, 90000, 48000, 600, 1, 10000000])
    usual = max(1, round(scale * rng.choice([0.02, 0.04, 0.5])))
    dts, packets = 0, []
    steady, all_key, same = rng.random() < .5, kind == "soun" or rng.random() < .2, rng.random() < .25
    size = rng.randrange(1, 60)
    for k in range(count):
        delta = usual if steady else max(1, usual + rng.randrange(-usual // 2, usual // 2 + 1))
        shift = 0 if kind == "soun" else rng.choice([0, 0, delta, 2 * delta, 3 * delta, -delta])
        packets.append(Packet(rng.randbytes(size if same else rng.randrange(0 if rng.random() < .05 else 1, 90)), dts, shift, delta, all_key or k == 0 or rng.random() < .1))
        dts += delta
    return Track(kind, scale, packets, id=id)


# --- MP4
def box(kind: str | bytes, *parts: bytes, long: bool = False) -> bytes:
    body = b"".join(parts)
    kind = kind.encode() if isinstance(kind, str) else kind
    return struct.pack(">I4sQ", 1, kind, len(body) + 16) + body if long else struct.pack(">I4s", len(body) + 8, kind) + body


def full(kind: str, version: int, flags: int, *parts: bytes, long: bool = False) -> bytes:
    return box(kind, struct.pack(">I", version << 24 | flags), *parts, long=long)


def runs(values: list) -> list[tuple[int, object]]:
    found = []
    for v in values:
        if found and found[-1][1] == v:
            found[-1][0] += 1
        else:
            found.append([1, v])
    return [tuple(r) for r in found]


MATRIX = {0: (1, 0, 0, 1), 90: (0, 1, -1, 0), 180: (-1, 0, 0, -1), 270: (0, -1, 1, 0)}


def header(rng: random.Random, t: Track, movie_scale: int, tables: bytes, entry: bytes, turn: int = 0, edits: list[tuple] = (), language: str = "und") -> bytes:
    long = rng.random() < .3
    length = sum(p.delta for p in t.packets)
    a, b, c, d = MATRIX[turn]
    matrix = struct.pack(">9i", a << 16, b << 16, 0, c << 16, d << 16, 0, 0, 0, 1 << 30)
    times = lambda scale, v: struct.pack(">QQIQ", 1, 2, scale, v) if long else struct.pack(">IIII", 1, 2, scale, v & 0xFFFFFFFF)
    tkhd = full("tkhd", int(long), 7, struct.pack(">QQIIQ", 1, 2, t.id, 0, 0) if long else struct.pack(">IIIII", 1, 2, t.id, 0, 0), bytes(16), matrix, struct.pack(">II", 160 << 16, 96 << 16))
    word = 0
    for letter in language:
        word = word << 5 | ord(letter) - 96
    elst = b""
    if edits:
        big = rng.random() < .5
        elst = box("edts", full("elst", int(big), 0, struct.pack(">I", len(edits)), *(struct.pack(">QqI" if big else ">IiI", *e) for e in edits)))
    junk = lambda: box("free", rng.randbytes(rng.randrange(20))) if rng.random() < .3 else b""
    return box("trak", junk(), tkhd, elst, junk(), box("mdia", full("mdhd", int(long), 0, times(t.scale, length), struct.pack(">HH", word, 0)), full("hdlr", 0, 0, bytes(4), t.kind.encode(), bytes(13)),
               box("minf", junk(), full("vmhd", 0, 1, bytes(8)), box("stbl", full("stsd", 0, 0, struct.pack(">I", 1), entry), tables))), long=rng.random() < .1)


def picture_entry(kind: str = "avc1", config: bytes = b"\1d\0\x0b\xff\xe0\0", width: int = 160, height: int = 96, more: bytes = b"") -> bytes:
    name = {"avc1": "avcC", "avc3": "avcC", "hvc1": "hvcC", "hev1": "hvcC", "av01": "av1C", "vp09": "vpcC"}.get(kind)
    return box(kind, bytes(6), struct.pack(">H", 1), bytes(16), struct.pack(">HH", width, height), bytes(50), box(name, config) if name and config is not None else b"", more)


def sound_entry(kind: str = "Opus", channels: int = 2, bits: int = 16, rate: int = 48000, more: bytes = box("dOps", bytes([0, 2, 1, 56, 0, 0, 187, 128, 0, 0, 0])), version: int = 0) -> bytes:
    return box(kind, bytes(6), struct.pack(">H", 1), struct.pack(">HHIHHI", version, 0, 0, channels, bits, 0), struct.pack(">I", rate << 16), bytes({0: 0, 1: 16, 2: 36}[version]), more)


def entry_of(t: Track) -> bytes:
    return picture_entry() if t.kind == "vide" else sound_entry()


def tables(rng: random.Random, t: Track, chunks: list[tuple[int, int]], far: bool) -> bytes:
    """`chunks` are (place, how many packets)"""
    p = t.packets
    time = [part for n, v in runs([q.delta for q in p]) for part in ([(n, v)] if n < 2 or rng.random() < .7 else [(1, v), (0, 5), (n - 1, v)])]
    parts = [full("stts", 0, 0, struct.pack(">I", len(time)), *(struct.pack(">II", *r) for r in time))]
    if any(q.shift for q in p):
        shifts = runs([q.shift for q in p])
        parts.append(full("ctts", int(any(s < 0 for _, s in shifts)), 0, struct.pack(">I", len(shifts)), *(struct.pack(">Ii", *r) for r in shifts)))
    if not all(q.key for q in p) or rng.random() < .2:
        keys = [k + 1 for k, q in enumerate(p) if q.key]
        parts.append(full("stss", 0, 0, struct.pack(">I", len(keys)), *(struct.pack(">I", k) for k in keys)))
    first, entries = 1, []
    for n, each in runs([c[1] for c in chunks]):
        entries.append((first, each, 1))
        if n > 1 and rng.random() < .3:
            entries.append((first + 1, each, 1))
        first += n
    parts.append(full("stsc", 0, 0, struct.pack(">I", len(entries)), *(struct.pack(">III", *e) for e in entries)))
    sizes = [len(q.data) for q in p]
    small = [b for b in (4, 8, 16) if max(sizes) < 1 << b]
    if len(set(sizes)) == 1 and sizes[0] and rng.random() < .8:
        parts.append(full("stsz", 0, 0, struct.pack(">II", sizes[0], len(sizes))))
    elif small and rng.random() < .5:
        bits = rng.choice(small)
        data = b"".join(struct.pack(">B", a << 4 | b) for a, b in zip(sizes[::2], sizes[1::2] + [0])) if bits == 4 else b"".join(s.to_bytes(bits // 8, "big") for s in sizes)
        parts.append(full("stz2", 0, 0, struct.pack(">II", bits, len(sizes)), data))
    else:
        parts.append(full("stsz", 0, 0, struct.pack(">II", 0, len(sizes)), *(struct.pack(">I", s) for s in sizes)))
    parts.append(full("co64" if far else "stco", 0, 0, struct.pack(">I", len(chunks)), *(struct.pack(">Q" if far else ">I", c[0]) for c in chunks)))
    rng.shuffle(parts)
    return b"".join(parts)


def mp4(rng: random.Random, tracks: list[Track], front: bool = True, edits: bool = True, movie_scale: int = 1000, entries: list[bytes] | None = None, turns: list[int] | None = None, more_moov: bytes = b"") -> bytes:
    """Chunks of random lengths that take turns; `moov` in front of them or behind them"""
    far = rng.random() < .3
    each_edits = []
    for t in tracks:
        mine = []
        if edits and rng.random() < .6:
            if rng.random() < .5:
                empty = rng.randrange(1, 3000)
                mine.append((empty, -1, 1 << 16))
                t.offset += (2 * empty * t.scale + movie_scale) // (2 * movie_scale)
            start = rng.choice([0, t.packets[0].shift if t.packets[0].shift > 0 else 0, t.packets[0].delta])
            length = rng.choice([0, 0, sum(p.delta for p in t.packets) * movie_scale // t.scale, 700])
            mine.append((length, start, 1 << 16))
            t.offset -= start
            if length:
                t.until = start + (2 * length * t.scale + movie_scale) // (2 * movie_scale)
        each_edits.append(mine)
    groups = []
    for n, t in enumerate(tracks):
        at, mean = 0, rng.choice([1, 3, 20])
        while at < len(t.packets):
            k = min(rng.randrange(1, 2 * mean), len(t.packets) - at)
            groups.append((t.packets[at].dts / t.scale, n, at, k))
            at += k
    groups.sort()
    ftyp = box("ftyp", b"isom\0\0\2\0isom")
    layout = [(n, at, k, rng.randbytes(rng.choice([0, 0, 0, 7]))) for _, n, at, k in groups]

    def moov(begin: int) -> bytes:
        place, chunks = begin, [[] for _ in tracks]
        for n, at, k, gap in layout:
            place += len(gap)
            chunks[n].append((place, k))
            for p in tracks[n].packets[at:at + k]:
                p.place = place
                place += len(p.data)
        state = rng.getstate()
        rng.seed(77)
        traks = [header(rng, t, movie_scale, tables(rng, t, c, far), (entries or [entry_of(u) for u in tracks])[n], (turns or [0] * len(tracks))[n], e) for n, (t, c, e) in enumerate(zip(tracks, chunks, each_edits))]
        out = box("moov", full("mvhd", 0, 0, struct.pack(">IIII", 0, 0, movie_scale, 5000), bytes(80)), *traks, more_moov)
        rng.setstate(state)
        return out

    data = b"".join(gap + b"".join(p.data for p in tracks[n].packets[at:at + k]) for n, at, k, gap in layout)
    long = rng.random() < .3
    head = len(box("mdat", b"", long=long))
    if front:
        begin = len(ftyp) + len(moov(0)) + head
        return ftyp + moov(begin) + box("mdat", data, long=long)
    return ftyp + box("mdat", data, long=long) + moov(len(ftyp) + head)


def fragments(rng: random.Random, tracks: list[Track]) -> bytes:
    """An empty `moov`, and then fragments with every way to say how large and how long samples are"""
    default = {t.id: (rng.randrange(1, 50), rng.randrange(1, 50), 65536) for t in tracks}
    empty = b"".join(full(k, 0, 0, bytes(4)) for k in ("stts", "stsc", "stco")) + full("stsz", 0, 0, bytes(8))
    traks = [header(rng, Track(t.kind, t.scale, [], id=t.id), 1000, empty, entry_of(t)) for t in tracks]
    mvex = box("mvex", *(full("trex", 0, 0, struct.pack(">IIIII", t.id, 1, default[t.id][0], default[t.id][1], default[t.id][2])) for t in tracks))
    out = box("ftyp", b"iso5\0\0\2\0iso5") + box("moov", full("mvhd", 0, 0, struct.pack(">IIII", 0, 0, 1000, 0), bytes(80)), *traks, mvex)
    at = [0] * len(tracks)
    while any(a < len(t.packets) for a, t in zip(at, tracks)):
        pieces = []
        for n, t in enumerate(tracks):
            k = min(rng.randrange(0, 12), len(t.packets) - at[n])
            if k:
                cuts = sorted({0, k, *(rng.randrange(k + 1) for _ in range(rng.choice([0, 0, 1, 2])))})
                pieces.append((n, [t.packets[at[n] + a:at[n] + b] for a, b in zip(cuts, cuts[1:])]))
                at[n] += k
        if not pieces:
            continue
        rng.shuffle(pieces)
        how = rng.choice(["moof", "base", "after"])             # where places are counted from
        seed = rng.random()

        def moof(size: int) -> bytes:
            inner = random.Random(seed)
            place, trafs, before = len(out) + size + 8, [], None
            for n, lists in pieces:
                t = tracks[n]
                same = {p.delta for l in lists for p in l}, {len(p.data) for l in lists for p in l}
                flags, more = 0, b""
                base = len(out)
                if how == "base":
                    base = len(out) - inner.randrange(0, 20)
                    flags, more = 1, struct.pack(">Q", base)
                elif how == "moof":
                    flags = 131072
                elif before is not None:
                    base = before
                delta, length, _ = default[t.id]
                if len(same[0]) == 1 and inner.random() < .7:
                    flags |= 8
                    delta = next(iter(same[0]))
                    more += struct.pack(">I", delta)
                if len(same[1]) == 1 and max(same[1]) and inner.random() < .7:
                    flags |= 16
                    length = next(iter(same[1]))
                    more += struct.pack(">I", length)
                usual = 65536
                if inner.random() < .5:
                    flags |= 32
                    usual = inner.choice([0, 65536])
                    more += struct.pack(">I", usual)
                truns, told = [], False
                for l in lists:
                    f, rows, head = 0, [], b""
                    if not told or inner.random() < .5:
                        f |= 1
                        head += struct.pack(">i", place - base)
                        told = True
                    wanted = [0 if p.key else 65536 for p in l]
                    if any(w != usual for w in wanted):
                        if all(w == usual for w in wanted[1:]):
                            f |= 4
                            head += struct.pack(">I", wanted[0])
                        else:
                            f |= 1024
                    if any(p.delta != delta for p in l) or inner.random() < .2:
                        f |= 256
                    if any(len(p.data) != length for p in l) or inner.random() < .2:
                        f |= 512
                    if any(p.shift for p in l) or inner.random() < .2:
                        f |= 2048
                    for p, w in zip(l, wanted):
                        rows.append(b"".join(struct.pack(">i", v) for bit, v in ((256, p.delta), (512, len(p.data)), (1024, w), (2048, p.shift)) if f & bit))
                        p.place = place
                        place += len(p.data)
                    truns.append(full("trun", 1, f, struct.pack(">I", len(l)), head, *rows))
                before = place
                time = lists[0][0].dts
                tfdt = full("tfdt", 1, 0, struct.pack(">Q", time)) if time > 0xFFFFFFFF or inner.random() < .5 else full("tfdt", 0, 0, struct.pack(">I", time))
                trafs.append(box("traf", full("tfhd", 0, flags, struct.pack(">I", t.id), more), tfdt, *truns))
            return box("moof", full("mfhd", 0, 0, struct.pack(">I", 1)), *trafs)

        size = len(moof(0))
        out += moof(size) + box("mdat", b"".join(p.data for _, lists in pieces for l in lists for p in l))
        if rng.random() < .2:
            out += box("free", bytes(rng.randrange(30)))
    return out


# --- Matroska
def vint(v: int, size: int | None = None) -> bytes:
    size = size or next(n for n in range(1, 9) if v < (1 << 7 * n) - 1)
    return (1 << 7 * size | v).to_bytes(size, "big")


def el(id: int, *parts: bytes | int, size: int | None = None, unknown: bool = False) -> bytes:
    body = b"".join(p if isinstance(p, bytes) else p.to_bytes(max(1, (p.bit_length() + 7) // 8), "big") for p in parts)
    return id.to_bytes((id.bit_length() + 7) // 8, "big") + (b"\x01" + b"\xff" * 7 if unknown else vint(len(body), size)) + body


def lace(rng: random.Random, how: int, packets: list[bytes]) -> bytes:
    sizes = [len(p) for p in packets]
    if how == 0:
        return packets[0]
    head = bytes([len(packets) - 1])
    if how == 1:
        head += b"".join(b"\xff" * (s // 255) + bytes([s % 255]) for s in sizes[:-1])
    if how == 3 and len(sizes) > 1:
        head += vint(sizes[0], rng.choice([None, 3]))
        for a, b in zip(sizes, sizes[1:-1]):
            n = next(n for n in range(1, 9) if abs(b - a) < (1 << 7 * n - 1) - 1)
            n = max(n, rng.choice([1, 1, 4]))
            head += vint(b - a + (1 << 7 * n - 1) - 1, n)
    return head + b"".join(packets)


PICTURE, SOUND = 1, 2


def mkv_track(number: int, kind: int, codec: str, private: bytes = b"", usual_ns: int = 0, delay_ns: int = 0, preroll_ns: int = 0, more: bytes = b"", strip: bytes = b"", size: tuple[int, int] = (160, 96), picture: bytes = b"",
              sound: bytes | None = None, encodings: bytes | None = None) -> bytes:
    parts = [el(0xD7, number), el(0x73C5, number), el(0x83, kind), el(0x86, codec.encode())]
    if private:
        parts.append(el(0x63A2, private))
    if usual_ns:
        parts.append(el(0x23E383, usual_ns))
    if delay_ns:
        parts.append(el(0x56AA, delay_ns))
    if preroll_ns:
        parts.append(el(0x56BB, preroll_ns))
    if strip:
        encodings = el(0x6D80, el(0x6240, el(0x5031, 0), el(0x5032, 1), el(0x5033, 0), el(0x5034, el(0x4254, 3), el(0x4255, strip))))
    parts.append(encodings or b"")
    parts.append(el(0xE0, el(0xB0, size[0]), el(0xBA, size[1]), picture) if kind == 1 else el(0xE1, sound if sound is not None else el(0xB5, struct.pack(">d", 48000)) + el(0x9F, 2)))
    return el(0xAE, *parts, more)


def mkv_head(tracks: list[bytes], scale: int = 1000000, duration: float | None = None, doctype: str = "matroska") -> tuple[bytes, bytes, bytes]:
    ebml = el(0x1A45DFA3, el(0x4286, 1), el(0x42F7, 1), el(0x42F2, 4), el(0x42F3, 8), el(0x4282, doctype.encode()), el(0x4287, 4), el(0x4285, 2))
    info = el(0x1549A966, el(0x2AD7B1, scale), el(0x4489, struct.pack(">d", duration)) if duration is not None else b"", el(0x4D80, b"tests"), el(0x5741, b"tests"))
    return ebml, info, el(0x1654AE6B, *tracks)


def mkv(rng: random.Random, seconds: float = 4, cues: bool = True, lacing: bool = True, unknown: float = 0.3, sound: bool = True) -> tuple[bytes, list[list[tuple]], dict]:
    """A film with pictures and a sound: the file, what is in each track, and what else is known of it"""
    scale = rng.choice([1000000, 1000000, 100000, 20833])
    fps, strip = rng.choice([24, 25, 30, 60]), rng.choice([b"", b"", b"\0\0\1", b"xyz"])
    usual = rng.choice([0, 1000000000 // fps])
    delay, preroll, sound_ns = rng.choice([0, 6500000]), rng.choice([0, 80000000]), rng.choice([0, 20000000])
    tracks = [mkv_track(1, 1, "V_VP9", usual_ns=usual, strip=strip)] + ([mkv_track(300, 2, "A_OPUS", b"OpusHead\1\2\x38\1\x80\xbb\0\0\0\0\0", sound_ns, delay, preroll)] if sound else [])
    ebml, info, heads = mkv_head(tracks, scale, seconds * 1e9 / scale)
    units = lambda ns: round(ns / scale)
    blocks = []
    for k in range(int(seconds * fps)):
        shown = k + (rng.choice([0, 1, 2]) if 0 < k and rng.random() < .3 else 0)
        blocks.append((k / fps, 0, units(shown * 1e9 / fps), [strip + rng.randbytes(rng.randrange(1, 200))], k == 0 or rng.random() < .08))
    t = 0.0
    while sound and t < seconds:
        n = rng.choice([1, 1, 2, 3, 8]) if lacing else 1
        how = 0 if n == 1 and rng.random() < .8 else rng.choice([1, 2, 3])
        same = rng.randrange(1, 300)
        blocks.append((t, 1, units(t * 1e9), [rng.randbytes(same if how == 2 else rng.choice([rng.randrange(300), rng.randrange(40), 255, 510])) for _ in range(n)], True, how))
        t += 0.02 * n
    blocks.sort(key=lambda b: (b[0], b[1]))
    found = [[] for _ in tracks]
    void = lambda: el(0xEC, bytes(rng.randrange(300))) if rng.random() < .2 else b""
    begin_segment = len(ebml)
    seek_room, cue_list = 80, []
    front = bytes(seek_room) + void() + info + void() + heads + void()
    # The segment's number and a size of 8 bytes
    out = bytearray(ebml + bytes(12) + front)
    segment = begin_segment + 12
    k = 0
    while k < len(blocks):
        n = rng.choice([1, 5, 30])
        # Blocks say by how much they are later than their cluster, in 16 bits
        part = [b for b in blocks[k:k + n] if b[2] - blocks[k][2] < 30000]
        k += len(part)
        time = max(0, min(b[2] for b in part) + rng.choice([0, 0, 5]))
        place = len(out)
        body = bytearray((el(0xBF, bytes(4)) if rng.random() < .2 else b"") + el(0xE7, time) + (el(0xAB, 17) if rng.random() < .3 else b""))
        open_end = rng.random() < unknown
        head = (0x1F43B675).to_bytes(4, "big") + (b"\x01" + b"\xff" * 7 if open_end else b"\0" * 8)
        for _, track, at, data, key, *how in part:
            how = how[0] if how else 0
            stripped = [d[len(strip):] for d in data] if track == 0 else data
            number = vint(300 if track else 1)
            inner = number + struct.pack(">h", at - time) + bytes([how << 1 | (0x80 if key else 0)]) + lace(rng, how, stripped)
            lasts = (usual if track == 0 else sound_ns)
            discard = 0
            if rng.random() < .5:
                block = el(0xA3, inner)
                inside = len(block) - len(inner)
            else:
                inner = number + struct.pack(">h", at - time) + bytes([how << 1]) + inner[len(number) + 3:]
                more = b""
                if not key:
                    more += el(0xFB, b"\xff")
                if rng.random() < .4:
                    lasts = rng.randrange(1, 60) * scale * len(data)
                    more += el(0x9B, lasts // scale)
                    lasts //= len(data)
                if track and rng.random() < .2:
                    discard = rng.randrange(1, 9000000)
                    more += el(0x75A2, discard.to_bytes(4, "big"))
                first = rng.random() < .5
                block = el(0xA0, (more if first else b"") + el(0xA1, inner) + (b"" if first else more))
                inside = block.index(inner)
            p = place + 12 + len(body) + inside + len(inner) - sum(map(len, stripped))
            for n, d in enumerate(stripped):
                ns = at * scale - (delay if track else 0)
                pts = us(ns + n * lasts, 10 ** 9) if n == 0 or lasts else None
                found[track].append((track, p, len(d) + (len(strip) if track == 0 else 0), pts, pts, us(lasts, 10 ** 9), us(discard, 10 ** 9) if n == len(stripped) - 1 else 0, int(key)))
                p += len(d)
            if track == 0 and key:
                cue_list.append((at, place - segment))
            body += block + (void() if not open_end else b"")
        if not open_end:
            head = head[:4] + vint(len(body), 8)
        out += head + body
    place = len(out) - segment
    if cues:
        out += el(0x1C53BB6B, *(el(0xBB, el(0xB3, at), el(0xB7, el(0xF7, 1), el(0xF1, p))) for at, p in cue_list))
        seek = el(0x114D9B74, el(0x4DBB, el(0x53AB, bytes.fromhex("1C53BB6B")), el(0x53AC, place)))
        room = seek_room - len(seek)
    else:
        seek, room = b"", seek_room
    out[segment:segment + seek_room] = seek + b"\xec" + vint(room - 9, 8) + bytes(room - 9)
    out[begin_segment:segment] = (0x18538067).to_bytes(4, "big") + (b"\x01" + b"\xff" * 7 if rng.random() < .3 else vint(len(out) - segment, 8))
    return bytes(out), found, {"strip": strip, "preroll": [0, us(preroll, 10 ** 9)], "delay": us(delay, 10 ** 9), "duration": round(seconds * 1000000)}
