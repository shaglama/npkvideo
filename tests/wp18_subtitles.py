#!/usr/bin/env python3
"""WP-VID-18 (AT-VID-20, 24): texts that go with a film.

- WebVTT: the tests with which browsers try their own readers (web-platform-tests), whose expectations are programs in JavaScript: node runs them on what this library has read.
- SubRip: what FFmpeg finds in files of many kinds: the same times, and the same texts.
- Texts in Arabic, Hebrew and English: their parts, and the direction that each has.
- Which texts are seen at any time, and when that changes next. Files with other ends of lines or in UTF-16, and files that are damaged.
"""

from pathlib import Path
import io
import json
import random
import re
import struct
import subprocess

import assets
import suite
import films
import av

program = suite.Program(Path(__file__).with_suffix(".npk"))
STATUS = suite.enum("VideoStatus", "contracts/video_types.npk")
NOT_SAID = -4611686018427387904
BOLD, ITALIC, UNDERLINE, STRUCK, RUBY, ABOVE = 1, 2, 4, 8, 16, 32


class Reader:
    def __init__(self, b: bytes):
        self.b, self.at = b, 0

    def n(self, many: int) -> tuple[int, ...]:
        self.at += 8 * many
        return struct.unpack_from(f"<{many}q", self.b, self.at - 8 * many)

    def text(self) -> str:
        size = struct.unpack_from("<I", self.b, self.at)[0]
        self.at += 4 + size
        return self.b[self.at - size:self.at].decode()


def read(files: list[bytes]) -> list[dict]:
    """What the library finds in each file"""
    found = []
    for status, cues, regions, _, b in program.batch([], [(0, f) for f in files], both=True):
        r = Reader(b)
        d = {"status": STATUS[status], "regions": [], "cues": []}
        for _ in range(regions):
            d["regions"].append(dict(zip("width lines anchor_x anchor_y view_x view_y scrolls".split(), r.n(7))) | {"id": r.text()})
        for _ in range(cues):
            c = dict(zip("start end number rtl growth line percent line_align position position_align size align region spans".split(), r.n(14)))
            c |= {"id": r.text(), "said": r.text(), "text": r.text()}
            c["spans"] = [dict(zip("style color behind at".split(), r.n(4))) | {"text": r.text(), "classes": r.text(), "voice": r.text(), "language": r.text()} for _ in range(c["spans"])]
            d["cues"].append(c)
        assert r.at == len(b)
        found.append(d)
    return found


# --- WebVTT
ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "f": "\f", "v": "\v"}


def unescaped(t: str) -> str:
    t = t.replace("\\\n", "")                   # a line that goes on
    return re.sub(r"\\x([0-9A-Fa-f]{2})|\\u([0-9A-Fa-f]{4})|\\([nrtfv])", lambda m: chr(int(m[1] or m[2], 16)) if m[1] or m[2] else ESCAPES[m[3]], t)


def as_browser(d: dict) -> dict:
    """What a browser would show to a script"""
    def part(v):
        return "auto" if v == NOT_SAID else v / 1000000
    regions = [{"id": r["id"], "width": r["width"] / 1e6, "lines": r["lines"], "regionAnchorX": r["anchor_x"] / 1e6, "regionAnchorY": r["anchor_y"] / 1e6, "viewportAnchorX": r["view_x"] / 1e6, "viewportAnchorY": r["view_y"] / 1e6,
                "scroll": "up" if r["scrolls"] else ""} for r in d["regions"]]
    cues = [{"id": c["id"], "text": c["said"], "startTime": c["start"] / 1e6, "endTime": c["end"] / 1e6, "vertical": ["", "rl", "lr"][c["growth"]], "line": part(c["line"]), "snapToLines": not c["percent"],
             "lineAlign": ["auto", "start", "center", "end"][c["line_align"]], "position": part(c["position"]), "positionAlign": ["auto", "line-left", "center", "line-right"][c["position_align"]], "size": c["size"] / 1e6,
             "align": ["start", "center", "end", "left", "right"][c["align"]], "region": c["region"]} for c in sorted(d["cues"], key=lambda c: c["number"])]
    return {"regions": regions, "cues": cues}


JUDGE = """
const tests = JSON.parse(require('fs').readFileSync(0));
// Places end at 10^15 here, and have six digits behind the point. To a browser a number with more than 308 digits is none
const near = (a, b) => a === b || (b === 'auto' && Math.abs(a) >= 1e9) || (typeof a === 'number' && typeof b === 'number' && (Math.abs(a - b) < 1e-6 || (Math.abs(a) >= 1e9 && Math.sign(a) === Math.sign(b) && Math.abs(b) > Math.abs(a))));
for (const t of tests) {
    const say = (ok, a, b, m) => { if (!ok) throw new Error(JSON.stringify([a, b, m])); };
    const regions_ = t.found.regions;
    const cues = t.found.cues;
    for (const c of cues) c.region = c.region < 0 ? null : regions_[c.region];
    let bad = null;
    try { new Function('cues', 'document', 'assert_equals', 'assert_true', 'assert_false', 'assert_not_equals', t.code)(cues, {styleSheets: []}, (a, b, m) => say(near(a, b), a, b, m), (a, m) => say(a === true, a, true, m),
        (a, m) => say(a === false, a, false, m), (a, b, m) => say(a !== b, a, b, m)); } catch (e) { bad = String(e); }
    console.log(JSON.stringify([t.name, bad]));
}
"""


def of_browsers() -> str:
    tests = [(p, *p.read_text().split("\n===\n", 1)) for p in assets.assets("wpt") if p.suffix == ".test"]
    found = read([unescaped(body).encode() for _, _, body in tests])
    asked = [{"name": p.name, "code": code.split("\n", 1)[1].replace("<link", "//<link"), "found": as_browser(d)} for (p, code, _), d in zip(tests, found)]
    said = subprocess.run(["node", "-e", JUDGE], input=json.dumps(asked), stdout=subprocess.PIPE, text=True, check=True).stdout
    bad = [line for line in map(json.loads, said.splitlines()) if line[1]]
    assert len(said.splitlines()) == len(tests) and not bad, bad
    # Files that aren't WebVTT: there is nothing in them
    others = [p for p in assets.assets("wpt") if p.suffix == ".vtt"]
    for p, d in zip(others, read([p.read_bytes() for p in others])):
        assert d["status"] == "NotThis" and not d["cues"] or p.name == "signature-missing.vtt" and len(d["cues"]) == 1, (p.name, d)      # a browser doesn't know SubRip, and this is one
    return f"{len(tests)} files of web-platform-tests are read as a browser should"


MARKS = {"b": BOLD, "i": ITALIC, "u": UNDERLINE, "ruby": RUBY, "rt": ABOVE}
# Two characters of HTML 5 that HTML 4 doesn't have: what stands there stays as it is
NOT_KNOWN = {"&ClockwiseContourIntegral;": [("&ClockwiseContourIntegral;", 0, "", "", "", None)], "&nsubE;": [("&nsubE;", 0, "", "", "", None)]}


def spans_of(tree: list[str]) -> list[tuple]:
    """The texts of a tree as the tests of web-platform-tests write it, each with all that holds for it: style, classes, voice, language, and time"""
    spans, stack, when = [], [], None           # of each element that is open: depth, style, classes, voice, language
    for line in tree:
        deep = len(line) - len(line.lstrip(" "))
        line = line[deep:]
        stack = [e for e in stack if e[0] < deep]
        if m := re.fullmatch(r'"(.*)"', line):
            style, classes, voice, language = 0, [], "", ""
            for _, s, c, v, l in stack:
                style = (style & ~RUBY if s == ABOVE else style) | s
                classes, voice, language = classes + c, voice if v is None else v, language if l is None else l
            spans.append((unescaped(m[1]), style, " ".join(classes), voice, language, when))
        elif m := re.fullmatch(r"<\?timestamp (\d+):(\d+):(\d+)\.(\d+)>", line):
            when = ((int(m[1]) * 60 + int(m[2])) * 60 + int(m[3])) * 1000000 + int(m[4]) * 1000
        elif m := re.fullmatch(r"<(\w+)>", line):
            stack.append([deep, MARKS.get(m[1], 0), [], None, None])
        else:
            name, value = re.fullmatch(r'(\w+)="(.*)"', line).groups()
            stack[-1][{"class": 2, "title": 3, "lang": 4}[name]] = value.split() if name == "class" else value
    return spans


def of_browsers_marks() -> str:
    cases = []
    for p in assets.assets("wpt"):
        if p.suffix == ".dat":
            for block in p.read_text().split("#data\n")[1:]:
                data, rest = block.split("\n#errors\n")
                tree = [line[2:] for line in rest.split("#document-fragment")[1].split("\n") if line.startswith("| ")]
                cases.append((data, NOT_KNOWN.get(data) or spans_of(tree)))
    found = read([b"WEBVTT\n\n00:00.000 --> 00:01.000\n" + unescaped(data).encode() for data, _ in cases])
    for (data, want), d in zip(cases, found):
        c = d["cues"][0]
        # Nothing between two texts is the same as one text
        got, wanted = [], []
        for spans, out in (([(s["text"], s["style"], s["classes"], s["voice"], s["language"], None if s["at"] == NOT_SAID else s["at"]) for s in c["spans"]], got), (want, wanted)):
            for s in spans:
                if out and out[-1][1:] == s[1:]:
                    out[-1] = (out[-1][0] + s[0], *s[1:])
                else:
                    out.append(s)
        assert got == wanted and c["text"] == "".join(s[0] for s in want), (data, got, wanted)
    return f"{len(cases)} texts with marks are what a browser makes of them"


# --- SubRip
WORDS = "one two three, four! five? \u0645\u0631\u062d\u0628\u0627 \u05e9\u05dc\u05d5\u05dd na\u00efve \u4f60\u597d 12 <i>soft</i> <b>LOUD</b> <font color=\"#80C0ff\">blue</font> a<b & <3 {x} 7".split(" ")


def subrip(ask: random.Random) -> str:
    """A file as people make them: with and without numbers and empty lines, and times that go back"""
    t, out = ask.randrange(5000), []
    for k in range(ask.randint(1, 40)):
        start = t
        t += ask.randint(1, 4000)
        stamp = [f"{v // 3600000:02}:{v // 60000 % 60:02}:{v // 1000 % 60:02}{ask.choice([',', ',', '.'])}{v % 1000:03}" for v in (start, t)]
        t += ask.choice([0, 0, ask.randint(-2000, 100000)])
        t = max(t, 0)
        lines = [" ".join(ask.choice(WORDS) for _ in range(ask.randint(1, 6))) for _ in range(ask.choice([1, 1, 2, 3]))]
        if ask.random() < 0.1:
            lines.insert(1, "")
        number = [str(k + 1)] if ask.random() < 0.95 else []
        out += number + [" --> ".join(stamp) + ask.choice(["", "", " ", "  X1:10 X2:20 Y1:30 Y2:40"])] + lines + [""] * ask.choice([1, 1, 1, 2])
    return "\n".join(out) + ask.choice(["", "\n"])


def of_ffmpeg() -> str:
    ask = random.Random("subrip")
    files = [subrip(ask) for _ in range(300)]
    many = digits = 0
    for text, d in zip(files, read([f.encode() for f in files])):
        with av.open(io.BytesIO(text.encode()), format="srt") as c:
            want = [(p.pts, p.pts + p.duration, bytes(p).decode()) for p in c.demux() if p.size]
        got = [(c["start"] // 1000, c["end"] // 1000, c["said"]) for c in d["cues"] if c["said"].strip()]
        # In front of a text without a number FFmpeg takes a last line for one when it begins with a digit, and throws it away
        left, other = ([x for x in some if x not in others and x[2].strip()] for some, others in ((got, want), (want, got)))
        for a, b, t in left:
            short = re.sub(r"(^|\n)\d[^\n]*$", "", t)
            assert short != t and (not short or (a, b, short) in other), (a, b, t, other)
            digits += 1
        assert len(other) <= len(left)
        assert [c["start"] for c in d["cues"]] == sorted(c["start"] for c in d["cues"])
        many += len(want)
    return f"{len(files)} files of SubRip: {many:,} texts are those that FFmpeg finds, and {digits} have a line more"


def parts() -> str:
    """Marks of SubRip, and the directions of texts"""
    def srt(text):
        return f"1\n00:00:01,000 --> 00:00:02,000\n{text}\n".encode()
    cases = {
        "a <i>b <B>c</b></I> d": [("a ", 0, 0), ("b ", ITALIC, 0), ("c", ITALIC | BOLD, 0), (" d", 0, 0)],
        "<font color=\"#102030\">a</font>b": [("a", 0, 0xFF102030), ("b", 0, 0)], "<font size=3 color=red>a<u>b": [("a", 0, 0xFFFF0000), ("b", UNDERLINE, 0xFFFF0000)],
        "<font color='#12345'>a": [("a", 0, 0)], "<i>a<b>b</i>c": [("a", ITALIC, 0), ("b", ITALIC | BOLD, 0), ("c", 0, 0)], "<s>a</s><x>b</x>": [("a", STRUCK, 0), ("<x>b</x>", 0, 0)],
        "1 < 2 > 0 <": [("1 < 2 > 0 <", 0, 0)], "{\\an8}a{b}": [("a{b}", 0, 0)], "<italic>a": [("<italic>a", 0, 0)], "&amp;": [("&amp;", 0, 0)], "</b>a": [("a", 0, 0)], "<i>": [], "a\n\n\nb": [("a\nb", 0, 0)]}
    for (text, want), d in zip(cases.items(), read([srt(t) for t in cases])):
        assert [(s["text"], s["style"], s["color"]) for s in d["cues"][0]["spans"]] == want, (text, d["cues"])
    eight, four, two = (read([srt(f"{{\\an{k}}}a")])[0]["cues"][0] for k in (8, 4, 2))
    assert (eight["line"], eight["percent"], eight["align"]) == (0, 0, 1) and (four["line"], four["percent"], four["position"], four["align"]) == (50000000, 1, 0, 3) and two["line"] == NOT_SAID
    # Arabic, Hebrew and English, as one line or more, with marks, numbers and quotations in them
    directions = {"Hello": 0, "\u0645\u0631\u062d\u0628\u0627": 1, "\u05e9\u05dc\u05d5\u05dd, world": 1, "world, \u05e9\u05dc\u05d5\u05dd": 0, "123 \u05e9\u05dc\u05d5\u05dd": 1, "- <i>\u0645\u0631\u062d\u0628\u0627</i> OK": 1, "1984": 0, "": 0,
                  "\u2067\u05e9\u05dc\u05d5\u05dd\u2069 Hi": 0, "\u2068Hi\u2069 \u05e9\u05dc\u05d5\u05dd": 1, "&rlm;123": 1, "\u200f!": 1, "<v \u05d3\u05e0\u05d9>Hi": 0}
    for (text, rtl), d in zip(directions.items(), read([f"WEBVTT\n\n00:01.000 --> 00:02.000\n{t}\n".encode() for t in directions])):
        assert d["cues"][0]["rtl"] == rtl, (text, d)
    mixed = read(["WEBVTT\n\n1\n00:01.000 --> 00:02.500 align:start\n<v.red Dana><b>\u05e9\u05dc\u05d5\u05dd</b> Omar &amp; \u0645\u0631\u062d\u0628\u0627<00:02.000>!\n".encode()])[0]["cues"][0]
    assert (mixed["start"], mixed["end"], mixed["rtl"], mixed["text"]) == (1000000, 2500000, 1, "\u05e9\u05dc\u05d5\u05dd Omar & \u0645\u0631\u062d\u0628\u0627!")
    assert [(s["text"], s["style"], s["color"], s["voice"], s["at"]) for s in mixed["spans"]] == [("\u05e9\u05dc\u05d5\u05dd", BOLD, 0xFFFF0000, "Dana", NOT_SAID), (" Omar & \u0645\u0631\u062d\u0628\u0627", 0, 0xFFFF0000, "Dana", NOT_SAID),
                                                                                                          ("!", 0, 0xFFFF0000, "Dana", 2000000)]
    return f"{len(cases)} texts with marks, and {len(directions)} directions"


def other_bytes() -> str:
    """The same file with other ends of lines, a mark at the beginning, and in UTF-16"""
    ask = random.Random("bytes")
    for k in range(30):
        text = subrip(ask) if k % 2 else "WEBVTT - \U0001f600\n\n" + subrip(ask).replace(",", ".")
        plain, *others = read([text.encode(), text.replace("\n", "\r\n").encode(), text.replace("\n", "\r").encode(), b"\xef\xbb\xbf" + text.encode(), b"\xff\xfe" + text.encode("utf-16-le"), b"\xfe\xff" + text.encode("utf-16-be")])
        assert plain["cues"] and all(o == plain for o in others), text
    # Bytes that aren't UTF-8 become the character that stands for them
    got = read([b"1\n00:00:01,000 --> 00:00:02,000\ncaf\xe9 \xf0\x9f\x98 x\x00y\n"])[0]["cues"][0]["text"]
    assert got == "caf\ufffd \ufffd x\ufffdy", got
    return "ends of lines, marks at the beginning, and UTF-16"


def at_times() -> str:
    """What is seen when: as if one had looked through the whole list"""
    ask = random.Random("times")
    asked = 0
    files = [subrip(ask) for _ in range(60)]
    everything = read([f.encode() for f in files])
    for text, d in zip(files, everything):
        step = ask.choice([1000, 137000, 50000])
        first = ask.choice([-5000, 0, d["cues"][0]["start"] if d["cues"] else 0])
        out = program.batch([], [(1, 400, first, step, text.encode())], both=True)[0][4]
        v, at = struct.unpack(f"<{len(out) // 8}q", out), 0
        for k in range(400):
            t = first + k * step
            change, n = v[at:at + 2]
            seen = list(v[at + 2:at + 2 + n])
            at += 2 + n
            cues = d["cues"]
            assert seen == [i for i, c in enumerate(cues) if c["start"] <= t < c["end"]], (t, seen)
            later = [x for c in cues if c["end"] > c["start"] for x in (c["start"], c["end"]) if x > t] + [c["start"] for c in cues if c["start"] > t]
            assert change == (min(later) if later else NOT_SAID), (t, change, sorted(later)[:3])
            asked += 1
    return f"{asked:,} times"


def hostile(n: int) -> str:
    """Damaged files: everything ends, and the builds agree"""
    ask = random.Random(f"hostile {n}")
    good = [p.read_bytes() for p in assets.assets("wpt") if p.suffix in (".test", ".vtt")]
    files = []
    for _ in range(100):
        b = bytearray(subrip(ask).encode() if ask.random() < 0.4 else unescaped(ask.choice(good).decode()).split("===\n")[-1].encode())
        for _ in range(ask.choice([1, 3, 20])):
            at = ask.randrange(len(b) + 1)
            what = ask.randrange(5)
            if what == 0:
                b[at:at + 1] = bytes([ask.randrange(256)])
            elif what == 1:
                b[at:at] = ask.choice([b"<", b"<c.", b"<ruby><rt>", b"&", b"&#x", b"-->", b"\n\n", b"%", b":", b"99999999999999999999", b"{\\an", b"\xff", b"<font color=", b"REGION\n", b"STYLE\n", b"</ruby>", b"</v>", b"<00:"])
            elif what == 2:
                del b[at:at + ask.choice([1, 5, 1000])]
            elif what == 3:
                b += b[at:at + 300]
            else:
                b[:0] = ask.choice([b"", b"WEBVTT\n\n", b"\xff\xfe", b"\xfe\xff"])
        files.append(bytes(b))
    found = read(files)
    for d in found:
        for c in d["cues"]:
            assert c["text"] == "".join(s["text"] for s in c["spans"])
    return f"{sum(len(d['cues']) for d in found):,} texts in 100 damaged files"


def main() -> None:
    for part in of_browsers, of_browsers_marks, of_ffmpeg, parts, other_bytes, at_times:
        print("   ", suite.apart(part))
    for line in suite.spread(hostile, list(range(suite.count(40))))[:3]:
        print("   ", line)
    print("WP-18 PASS: WebVTT as in browsers, SubRip as in FFmpeg, and the directions of texts")


if __name__ == "__main__":
    main()
