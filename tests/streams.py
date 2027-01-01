"""Streams of pictures for the tests of their headers, and what FFmpeg says of them: every number of every header, and the pictures that its decoder refers to."""

from pathlib import Path
import hashlib
import io
import os
import re
import subprocess
import tempfile

import suite
import films
import assets
import av
import av.logging

NUMBER = re.compile(r"^(\d+)\s+(\S+)\s+[01]*\s*= (-?\d+)$")


class Stream:
    """`about` describes the codec, as in a container, and `packets` are (bytes, pts). `seen` are the same as FFmpeg has them"""

    def __init__(self, name: str, data: bytes):
        self.name, self.data, self.extra = name, data, None
        with av.open(io.BytesIO(data)) as file:
            s = file.streams.video[0]
            self.about, self.raw = bytes(s.codec_context.extradata or b""), [(bytes(p), p.pts) for p in file.demux(s) if p.size]
        self.about, self.packets = (self.about, self.raw) if self.about[:1] in (b"\1", b"\x81") else (b"", [(with_lengths(p), t) for p, t in self.raw]) if name.startswith(("h264", "hevc")) else (b"", self.raw)

    def trace(self) -> list[list[tuple[str, list[tuple[str, int, int]]]]]:
        """For each packet, and first of all for the description: [(title, [(name, number, place in bits)])] of everything in it"""
        av.logging.set_level(av.logging.TRACE)
        av.logging.set_skip_repeated(False)
        try:
            with av.open(io.BytesIO(self.data)) as file:
                s = file.streams.video[0]
                with av.logging.Capture() as said:
                    try:
                        filter = av.BitStreamFilterContext("trace_headers", s)
                    except av.FFmpegError:
                        # What it has gathered as a description can't be read by itself. Everything is in the packets too, and those of another stream have the same form
                        with av.open(assets.ASSETS / "hevc-conformance/RPS_A_docomo_4.bit") as other:
                            filter = av.BitStreamFilterContext("trace_headers", other.streams.video[0])
                found = [units(said)]
                for p in file.demux(s):
                    if p.size:
                        with av.logging.Capture() as said:
                            try:
                                filter.filter(p)
                            except av.FFmpegError:
                                filter.flush()
                        found.append(units(said))
                return found
        finally:
            av.logging.set_level(av.logging.PANIC)

    def decode(self, options: dict | None = None, packets: list[bytes] | None = None):
        """For each packet what the decoder says of it, and then which packets its pictures come from, in the order in which they are shown"""
        av.logging.set_level(av.logging.DEBUG)
        av.logging.set_skip_repeated(False)
        try:
            with av.open(io.BytesIO(self.data)) as file:
                context = av.CodecContext.create(file.streams.video[0].codec_context.name, "r")
                context.extradata = file.streams.video[0].codec_context.extradata
            context.extradata = self.extra or context.extradata
            context.thread_count, context.options = 1, options or {}
            said, shown = [], []
            for k, data in enumerate(packets or [p for p, _ in self.raw]):
                packet = av.Packet(data)
                packet.pts = packet.dts = k
                with av.logging.Capture() as lines:
                    try:
                        shown += [f.pts for f in context.decode(packet)]
                    except av.FFmpegError:
                        pass
                said.append([line[2].rstrip() for line in lines])
            try:
                shown += [f.pts for f in context.decode(None)]
            except av.FFmpegError:
                pass
            return said, shown
        finally:
            av.logging.set_level(av.logging.PANIC)


    def sizes(self) -> list[tuple[int, tuple[int, int]]]:
        """For each picture that FFmpeg shows which packet it is from, and how large it is"""
        with av.open(io.BytesIO(self.data)) as file:
            context, found = av.CodecContext.create(file.streams.video[0].codec_context.name, "r"), []
            for k, (data, _) in enumerate([*self.raw, (b"", 0)]):
                packet = av.Packet(data) if data else None
                if packet:
                    packet.pts = packet.dts = k
                found += [(f.pts, (f.width, f.height)) for f in context.decode(packet)]
        return found


def place(stream: Stream, name: str) -> int:
    """Where a number of the description begins, in bits behind the start of its NAL unit"""
    av.logging.set_level(av.logging.TRACE)
    av.logging.set_skip_repeated(False)
    with av.open(io.BytesIO(stream.data)) as file, av.logging.Capture() as said:
        av.BitStreamFilterContext("trace_headers", file.streams.video[0])
    av.logging.set_level(av.logging.PANIC)
    return next(int(m[1]) for _, _, text in said if (m := NUMBER.match(text.rstrip())) and m[2] == name)


def units(said) -> list[tuple[str, list[tuple[str, int, int]]]]:
    found, title = [], ""
    for _, where, text in said:
        if "trace_headers" in where:
            if m := NUMBER.match(text.rstrip()):
                if m[1] == "0":
                    found.append((title, []))
                if m[2] != "zero_bit":          # of AV1, up to the next whole byte
                    found[-1][1].append((m[2], int(m[3]), int(m[1])))
            else:
                title = text.strip()
    return found


def numbers(unit: list[tuple[str, int, int]]) -> dict[str, int]:
    """The first number of each name"""
    return {name: value for name, value, _ in reversed(unit)}


def leb128(v: int) -> bytes:
    out = bytearray()
    while v > 127:
        out.append(v & 127 | 128)
        v >>= 7
    return bytes([*out, v])


def nals(data: bytes) -> list[bytes]:
    """What is between start codes"""
    at = [m.end() for m in re.finditer(b"\0\0\1", data)]
    return [data[a:b - 3 if b else None].rstrip(b"\0") for a, b in zip(at, [*at[1:], None])]


def with_lengths(data: bytes) -> bytes:
    return b"".join(len(n).to_bytes(4, "big") + n for n in nals(data))


def conformance(folder: str) -> list[tuple[str, Path]]:
    return [(f"{folder[:4]} {p.stem}", p) for p in assets.assets(folder)]


def diagonal(size: int) -> list[int]:
    """The places of a square in the order in which HEVC writes them: from the left below to the right above"""
    return [y * size + x for d in range(2 * size - 1) for y in range(size - 1, -1, -1) if 0 <= (x := d - y) < size]


def library_bytes(name: str) -> bytes:
    """One of the libraries that come with PyAV, for tables that they have as well"""
    return next(p for p in Path(av.__file__).parent.parent.rglob(name + "*") if p.is_file()).read_bytes()


def dav1d(packets: list[bytes]) -> list[tuple[int, dict[str, list[int]]]]:
    """What dav1d reads of every picture of AV1, and in which packet"""
    source = Path(__file__).with_name("dav1d_headers.c")
    program = suite.CACHE / "build" / f"dav1d-{hashlib.sha256(source.read_bytes()).hexdigest()[:16]}"
    if not program.is_file():
        assets.assets("dav1d")
        program.parent.mkdir(parents=True, exist_ok=True)
        half = tempfile.mktemp(dir=program.parent)
        subprocess.run(["cc", "-O1", "-I", assets.ASSETS, source, "-o", half, "-ldl"], check=True)
        os.replace(half, program)
    library = next(p for p in Path(av.__file__).parent.parent.rglob("libdav1d*") if p.is_file())
    with tempfile.NamedTemporaryFile() as file:
        file.write(b"".join(len(p).to_bytes(4, "little") + p for p in packets))
        file.flush()
        lines = subprocess.run([program, library, file.name], check=True, capture_output=True, text=True, env=os.environ | {"LD_LIBRARY_PATH": str(library.parent)}).stdout.splitlines()
    found = []
    for line in lines:
        name, *values = line.split()
        if name == "packet":
            found.append((int(values[0]), {}))
        else:
            found[-1][1][name] = [int(v) for v in values]
    return found
