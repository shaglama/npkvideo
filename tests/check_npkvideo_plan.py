#!/usr/bin/env python3
"""The blueprint against itself and against the code: every file is in the file tree and belongs to one work package, each gate belongs to one and has a result, every port has what it offers. Raw pointers are only where threads share
memory and where pixels are written several at once, and nothing works with floating point. Types that lists hold have names that no other repository uses: the compiler takes two of the same name for one."""

from collections import defaultdict
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
PLAN = (ROOT / "research/NPKVIDEO-MASTER-BLUEPRINT.md").read_text()
NOT_YET = {"PORT-VID-07", "PORT-VID-08"}


def rows(prefix: str, count: int) -> dict[str, list[str]]:
    """The cells of a table whose first one is `PREFIXnn`; names of the plan, in brackets, left out"""
    found = {}
    for line in PLAN.splitlines():
        if m := re.match(rf"\| \*\*`({prefix}\d\d)`\*\* \|", line):
            assert m[1] not in found, f"{m[1]} is there twice"
            found[m[1]] = [re.sub(r"\([^)]*\)", "", cell).strip() for cell in line.split(" | ")]
    want = {f"{prefix}{n:02}" for n in range(1, count + 1)}
    assert set(found) == want, f"rows of {prefix}: {sorted(want ^ set(found))}"
    return found


def spelled(name: str) -> list[str]:
    """a.{b,c} is a.b and a.c, as often as there are braces"""
    m = re.fullmatch(r"(.*?)\{([^}]*)\}(.*)", name)
    return [q for part in m[2].split(",") for q in spelled(m[1] + part + m[3])] if m else [name]


# --- Work packages, their files and gates
owner, gated = {}, set()
for wp, cells in rows("WP-VID-", 35).items():
    for name in re.findall(r"`([^`]+)`", cells[2]):
        for path in spelled(name):
            assert path not in owner, f"{path} belongs to {owner[path]} and {wp}"
            owner[path] = wp
    gates = set(re.findall(r"AT-VID-\d\d", cells[-1]))
    assert gates, f"{wp} names no gate"
    gated |= gates
named = set(re.findall(r"^\d+\. \*\*`(AT-VID-\d\d)`", PLAN, re.M))
assert named == gated and len(named) == 27, sorted(named ^ gated)
for port, cells in rows("PORT-VID-", 12).items():
    code = "".join((ROOT / name).read_text() for name in re.findall(r"`(src/[^`]+)`", cells[1]))
    names = re.findall(r"`([A-Za-z_]\w*)`", cells[2])
    gone = [name for name in names if not re.search(rf"^pub (?:thread )?(?:async )?(?:func|struct|enum|trait|error|fixed \w+):{name}\b", code, re.M)]
    assert (names or port in NOT_YET) and not gone, f"{port} doesn't have {gone}"

# --- The file tree
start = PLAN.index("```\nnpkvideo/")
tree, folders = set(), []
for line in PLAN[start:PLAN.index("\n```", start + 5)].splitlines():
    if m := re.match(r"((?:│   |    )*)[├└]── ([\w./-]+)$", line):
        folders[len(m[1]) // 4:] = [m[2].strip("/")]
        if not m[2].endswith("/"):
            tree.add("/".join(folders))
there = {str(p.relative_to(ROOT)) for folder in ("src", "tools", "scripts", "research", "roadmap") for p in (ROOT / folder).rglob("*") if p.is_file() and "__pycache__" not in p.parts}
there |= {"LICENSE", "README.md", "nitpick.toml"}
assert there == tree, f"the file tree is wrong: {sorted(there ^ tree)}"
tests = {str(p.relative_to(ROOT)) for p in (ROOT / "tests").iterdir() if p.is_file()} | {str(p.relative_to(ROOT)) for p in (ROOT / ".github").rglob("*") if p.is_file()}
free = {"LICENSE", "research/NPKVIDEO-MASTER-BLUEPRINT.md", "roadmap/PHASE0-CHECKLIST.md"}
assert set(owner) == (there | tests) - free, sorted(set(owner) ^ ((there | tests) - free))
said = {gate for row in re.findall(r"^\| (`AT-VID.*?) \|", (ROOT / "roadmap/MILESTONES.md").read_text(), re.M) for gate in re.findall(r"AT-VID-\d\d", row)}
assert said == named, sorted(said ^ named)
used = "".join(p.read_text() for p in [ROOT / "scripts/ci.sh", *(ROOT / "tests").glob("*.py")])
spoken = {f"AT-VID-{int(n):02}" for group in re.findall(r"AT-VID-((?:\d\d(?:, )?)+)", used) for n in group.strip(", ").split(", ")}
assert not spoken - named, f"nobody knows {sorted(spoken - named)}"

# --- The code
RAW = {"src/contracts/video_types.npk", *(f"src/play/{name}.npk" for name in ("film", "film_memory", "film_worker")), *(f"src/pixels/{name}.npk" for name in ("yuv", "scale", "qoi_stream"))}
sources = {p: re.sub(r"//.*", "", p.read_text()) for p in (ROOT / "src").rglob("*.npk")}
for path, code in sources.items():
    name = str(path.relative_to(ROOT))
    assert not re.search(r"\b(flt32|flt64|simd)\b", code), f"{name} works with floating point"
    assert name in RAW or not re.search(r"wild_ptr|wild_slice|\bwild\b", code), f"{name} has raw pointers"
held = defaultdict(set)
for root in ROOT, *(ROOT.parent / name for name in ("npkaudio", "npkbus", "npkcompress", "npkimg", "npktext-bidi")):
    for path in (root / "src").rglob("*.npk"):
        for name in re.findall(r"^(?:pub )?struct:(\w+)", path.read_text(), re.M):
            held[name].add(root.name)
lists = {name for code in sources.values() for name in re.findall(r"List<(\w+)>", code)}
twice = [name for name in lists if len(held[name]) > 1]
assert not twice, f"others have types of the same names: {twice}"
print(f"the blueprint agrees with itself and with {len(there | tests)} files, {len(named)} gates and {len(rows('PORT-VID-', 12))} ports")
