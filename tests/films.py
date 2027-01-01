"""Films for the tests, made by the encoders and writers of FFmpeg: pictures that move, and a sound. They are kept in ~/.cache/npkvideo/films, for making them takes longer than looking at them."""

from fractions import Fraction
import hashlib
import io
import os
from pathlib import Path
import tempfile

import suite
import av
import numpy as np

os.environ.setdefault("SVT_LOG", "0")
av.logging.set_level(av.logging.PANIC)
FOLDER = suite.CACHE / "films"


def picture(k: int, width: int, height: int) -> np.ndarray:
    """Picture k: a slope of colours with boxes that move over it, and some noise, so that encoders have something to do"""
    y, x = np.mgrid[0:height, 0:width]
    p = np.stack([(x * 255 // width + 3 * k) % 256, (y * 255 // height + 5 * k) % 256, ((x + y) // 2 + 7 * k) % 256], -1).astype(np.uint8)
    for n in range(3):
        a, b = (k * (3 + n) * 2 + 31 * n) % max(width - 16, 1), (k * (2 + n) + 17 * n) % max(height - 16, 1)
        p[b:b + 16, a:a + 16] = [(90 * n + 40) % 256, 255 - 60 * n, 30 + 70 * n]
    return p


def sound(k: int, samples: int, rate: int, channels: int) -> np.ndarray:
    t = (np.arange(samples) + k) / rate
    return np.stack([0.4 * np.sin(2 * np.pi * 220 * (c + 1) * t) for c in range(channels)]).astype(np.float32)


def film(container: str, video: str | None = "libx264", audio: str | None = None, frames: int = 50, rate: Fraction = Fraction(25), size: tuple[int, int] = (160, 96), pixels: str = "yuv420p",
         options: dict | None = None, writer: dict | None = None, sound_rate: int = 48000, channels: int = 2, context: dict | None = None, sound_format: str | None = None, seconds: float | None = None,
         sound_options: dict | None = None, first: int = 0, aspect: Fraction | None = None) -> bytes:
    """A whole file. `options` are for the encoder of the pictures, `writer` for the container, `context` attributes of the encoder"""
    key = hashlib.sha256(repr((av.__version__, 3, sorted(locals().items()))).encode()).hexdigest()[:24]
    kept = FOLDER / key
    if kept.is_file():
        return kept.read_bytes()
    FOLDER.mkdir(parents=True, exist_ok=True)
    # Some writers go over their file once more, which has to have a name for that
    with tempfile.NamedTemporaryFile(dir=FOLDER, delete=False) as part:
        pass
    with av.open(part.name, "w", format=container, options=writer or {}) as file:
        v = a = None
        if video:
            v = file.add_stream(video, rate=rate, options=options or {})
            v.cctx.width, v.cctx.height, v.cctx.pix_fmt = *size, pixels
            if aspect:
                v.codec_context.sample_aspect_ratio = aspect
            for name, value in (context or {}).items():
                setattr(v.codec_context, name, value)
        if audio:
            a = file.add_stream(audio, rate=sound_rate, options=sound_options or {})
            a.cctx.layout = {1: "mono", 2: "stereo", 6: "5.1"}[channels]
            if sound_format:
                a.cctx.format = sound_format
        length = seconds if seconds else float(frames / rate)
        done = 0
        for k in range(frames if v else 1):
            if v:
                frame = av.VideoFrame.from_ndarray(picture(first + k, *size), "rgb24").reformat(format=pixels)
                frame.pts, frame.time_base = k, 1 / rate
                file.mux(v.encode(frame))
            until = int(length * sound_rate * (k + 1) / frames) if v else int(length * sound_rate)
            while a and done < until:
                n = min(1024, until - done)
                s = av.AudioFrame.from_ndarray(sound(done, n, sound_rate, channels), "fltp", a.cctx.layout.name)
                s.sample_rate, s.pts, s.time_base = sound_rate, done, Fraction(1, sound_rate)
                file.mux(a.encode(s))
                done += n
        for stream in v, a:
            if stream:
                file.mux(stream.encode(None))
    os.replace(part.name, kept)
    return kept.read_bytes()


def microseconds(t, base) -> int:
    """As the library rounds: to the nearest one, and up from the middle"""
    return None if t is None else (Fraction(t) * base * 1000000 + Fraction(1, 2)).__floor__()


def packets(data: bytes, options: dict | None = None) -> tuple[list, list[list]]:
    """The streams that FFmpeg finds, and the packets of each: (place, bytes, pts, dts, duration, key)"""
    with av.open(io.BytesIO(data), options=options or {}) as file:
        found = [[] for _ in file.streams]
        for p in file.demux():
            if p.size:
                found[p.stream_index].append((p.pos, bytes(p), microseconds(p.pts, p.time_base), microseconds(p.dts, p.time_base), microseconds(p.duration, p.time_base), p.is_keyframe, p.is_discard))
        return [describe(s) for s in file.streams], found


def describe(s) -> dict:
    c = s.codec_context
    d = {"type": s.type, "codec": c.name if c else None, "private": bytes(c.extradata or b"") if c else b"", "language": s.language}
    if s.type == "video":
        d |= {"width": c.width, "height": c.height, "aspect": s.sample_aspect_ratio, "matrix": int(c.colorspace), "primaries": int(c.color_primaries), "transfer": int(c.color_trc), "range": int(c.color_range)}
    elif s.type == "audio":
        d |= {"rate": c.sample_rate, "channels": c.channels}
    return d
