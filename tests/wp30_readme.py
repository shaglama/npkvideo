#!/usr/bin/env python3
"""WP-VID-30: the programs of the README compile and do what they say, and every function that it names is in the file that others import."""

from fractions import Fraction
import io
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import time

import suite
import av

import films
from suite import ROOT, SCRIPTS

TEXT = (ROOT / "README.md").read_text()
FAILSAFE = (ROOT / "tests/wp21_live.npk").read_text()
FAILSAFE = FAILSAFE[FAILSAFE.index("func:failsafe"):]
watch, record = re.findall(r"```nitpick\n(.*?)```", TEXT, re.S)
with tempfile.TemporaryDirectory(prefix="npkvideo-readme-") as folder:
    here = os.path.relpath(ROOT.parent, folder)
    # To nobody, for this machine may have loudspeakers; the rest is as it stands there
    quiet = watch.replace("    AudioEngine:e =", "    c.backend = AudioBackend.Silent;\n    AudioEngine:e =")
    assert quiet != watch
    both = quiet + record.replace('use "../../npkvideo/src/api/npkvideo_api.npk".*;\n', "")
    # What is drawn is written out: how large it is, and its first pixel. What is recorded changes each time
    (Path(folder) / "example.npk").write_text(f"""mod:example;
{both.replace('"../../', f'"{here}/')}
use "{here}/npkvideo/tools/files.npk".*;
func:draw = NIL(fixed uint8[]:x, int64:width, int64:height) never fails {{
    uint8[8]:b = [width =>! uint8, (width >> 8i64) =>! uint8, height =>! uint8, (height >> 8i64) =>! uint8, 0u8, 0u8, 0u8, 0u8];
    if (x.len == 4i64 * width * height) {{ b[4i64] = x[0i64]; b[5i64] = x[1i64]; b[6i64] = x[2i64]; b[7i64] = x[3i64]; }}
    discard(raw write_full(STDOUT, b[0i64...8i64]));
    pass NIL;
}};
func:copy_screen = NIL(uint8[]:x, int64:k) never fails {{
    int64:i = 0i64;
    while (i < x.len) decreases (x.len - i) {{ x[i] = ((i + k) & 255i64) =>! uint8; i = i + 1i64; }}
    pass NIL;
}};
async func:main = int32(cstring[]:argv) {{
    if (argv.len < 2i64) {{ exit (is ((raw record(1i64, 8i64, 4i64, 60i64)) == VideoStatus.Ok) : 0i32 : 5i32); }}
    Result<VideoStatus>:r = await watch(0i64, "");
    if (r.is_error) {{ exit 1i32; }}
    exit (r.value =>! int32);
}};
{FAILSAFE}""")
    subprocess.run([SCRIPTS / "build.sh", "-o", folder, f"{folder}/example.npk"], check=True, stdout=subprocess.DEVNULL)
    # No service of this machine is asked for anything
    nobody = {"DBUS_SYSTEM_BUS_ADDRESS": "unix:path=/nowhere", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nowhere"}
    film = Path(folder) / "film.mkv"
    film.write_bytes(films.film("matroska", "mjpeg", "libopus", frames=50, pixels="yuvj420p"))
    for level in "O0", "O2":
        program = f"{folder}/example.{level}"
        with open(film, "rb") as file:
            began = time.time()
            seen = subprocess.run([program, "watch"], stdin=file, stdout=subprocess.PIPE, env=nobody, check=True).stdout
        seen = [struct.unpack_from("<HH4B", seen, at) for at in range(0, len(seen), 8)]
        # Two seconds with 50 pictures. A busy machine leaves some out
        assert 1.9 < time.time() - began < 6 and 25 < len(seen) <= 50 and {s[:2] + s[5:] for s in seen} == {(160, 96, 255)} and len({s[2:] for s in seen}) > 20, (len(seen), time.time() - began, seen[:3])
        with open("/dev/null") as file:
            assert subprocess.run([program, "watch"], stdin=file, stdout=subprocess.PIPE, env=nobody).returncode == suite.enum("VideoStatus", "contracts/video_types.npk").index("NotThis")
        with open(Path(folder) / "screen.mkv", "wb") as file:
            subprocess.run([program], stdout=file, check=True)
        with av.open(f"{folder}/screen.mkv") as file:
            times = [int(p.pts * p.time_base * 1000) for p in file.demux() if p.size]
            assert times == [int(Fraction(k * 33333, 1000)) for k in range(60)], times

api = (ROOT / "src/api/npkvideo_api.npk").read_text()
start = TEXT.index("| Films |")
table = TEXT[start:TEXT.index("\n\n", start)]
named = set(re.findall(r"`([a-z]\w+)`", table))
assert len(named) > 35, len(named)
for name in named:
    modules = [q for q in (ROOT / "src").rglob("*.npk") if re.search(rf"^pub (?:thread )?(?:async )?(?:func|struct|fixed \w+):{name}\b", q.read_text(), re.M)]
    assert any(re.search(rf'{q.stem}\.npk"\.(\*|{{[^}}]*\b{name}\b)', api) for q in modules), f"{name} is not in the API"
print(f"WP-30 PASS: the programs of the README play a film and record a screen, and the {len(named)} names of its table are there")
