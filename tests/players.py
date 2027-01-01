"""A film without threads, for tests: what the clock says, what is heard, and when a decoder is done, is all written down before (tests/wp19_player.npk)."""

from pathlib import Path
import hashlib
import struct
import subprocess
import tempfile

import suite
import films

HERE = Path(__file__).parent
program = suite.Program(HERE / "wp19_player.npk")
STATUS = suite.enum("VideoStatus", "contracts/video_types.npk")
STATES = suite.enum("DecodeState", "play/recovery.npk")
ACTIONS = suite.enum("DecodeAction", "play/recovery.npk")
SOUND, HARDWARE, PLAYING = 1, 2, 4
NO_TIME = -4611686018427387904
WORK, TICK, PLAY, SEEK, SIZE, CHOOSE, STATE, PUMP, DECODER, JOBS, DONE, STEP, REST, METRICS, KEEPS, TRACK, OPEN, SILENT, TORN = range(19)
THERE, UNFIT, LOST, GONE, MADE, REFUSED = range(6)
FIELDS = {
    TICK: "there fresh pts number at width height sum ended".split(),
    STATE: "known status trouble playing ended moving position duration seekable tracks picture sound decoder broken left_out dropped".split(),
    PUMP: "kind a b c bytes sum".split(),
    JOBS: "number slot pts codec sum width height left top shown_width shown_height depth".split(),
    METRICS: "shown dropped early late last farthest".split(),
    TRACK: "kind status video sound width height rate channels language".split(),
}
T0 = 5_000_000


class Script:
    """Operations for one film, and then what came of them: for each that says something (which operation, a dictionary or numbers)"""

    def __init__(self, film: bytes | None, flags: int = PLAYING, size: tuple[int, int] = (0, 0), cut: int = 0, name: str = ""):
        self.path = on_disk(film, name) if film is not None else None
        self.flags, self.size, self.cut, self.ops, self.now = flags, size, cut, [], T0

    def do(self, *op: int) -> "Script":
        self.ops.append((*op, *[0] * (6 - len(op))))
        return self

    def tick(self, period: int = 16667, heard: int = -1, steps: int = 200, jobs: int = 0, done: int | None = None, ahead: int = 0) -> "Script":
        """Time goes on, the worker works, and the next picture of the screen is made"""
        self.now += period
        if steps:
            self.do(WORK, steps, self.now)
        if jobs:
            self.do(JOBS, jobs).do(DONE, jobs if done is None else done, 1)
        return self.do(TICK, self.now, self.now + ahead, period, heard)

    def case(self) -> tuple:
        name = str(self.path).encode() if self.path else b""
        return len(name), self.flags, *self.size, self.cut, 0, name + b"".join(struct.pack("<6q", *op) for op in self.ops)


def on_disk(film: bytes, name: str = "") -> Path:
    """Where this film is in a file. Who deletes it afterwards gives it a `name` of their own, for others may read the same film"""
    path = films.FOLDER / (f"player-{name}" + hashlib.sha256(film).hexdigest()[:24])
    if not path.is_file():
        films.FOLDER.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=films.FOLDER, delete=False) as part:
            part.write(film)
        Path(part.name).rename(path)
    return path


def understood(b: bytes) -> list[tuple]:
    v, at, found = struct.unpack(f"<{len(b) // 8}q", b), 0, []
    while at < len(v):
        what, n = v[at:at + 2]
        x = v[at + 2:at + 2 + n]
        at += 2 + n
        names = FIELDS.get(what)
        if names:
            d = dict(zip(names, x))
            if what == JOBS:
                d["refs"] = x[len(names):]
            found.append((what, d))
        else:
            found.append((what, x))
    return found


def run(scripts: list[Script], both: bool = False) -> list[list[tuple]]:
    return [understood(b) for *_, b in program.batch([], [s.case() for s in scripts], both=both)]


def run_piped(script: Script, film: bytes) -> list[tuple]:
    """The film comes through the standard input"""
    script.path = None
    with tempfile.NamedTemporaryFile(dir=program.folder) as file:
        *numbers, data = script.case()
        file.write(struct.pack("<7q", len(data), *numbers) + data)
        file.flush()
        r = subprocess.run([f"{program.prefix}.O2", file.name], input=film, capture_output=True, timeout=60)
    assert r.returncode == 0, r.returncode
    return understood(r.stdout[40:])


def of(log: list[tuple], what: int) -> list:
    return [x for w, x in log if w == what]


def fresh(log: list[tuple]) -> list[dict]:
    return [t for t in of(log, TICK) if t["fresh"]]
