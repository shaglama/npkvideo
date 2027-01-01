#!/usr/bin/env python3
"""The streams with which ITU-T, the Alliance for Open Media and the WebM project test decoders, from the test suite of FFmpeg, what it takes to ask dav1d, and the tests with which browsers
try their WebVTT, in ~/.cache/npkvideo/assets.
tests/assets.lock names each, with its SHA-256. Run this script to fetch what is missing. Nothing else uses the network."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import sys
import urllib.request

LOCK = Path(__file__).resolve().with_name("assets.lock")
ASSETS = Path.home() / ".cache/npkvideo/assets"
SOURCE = "https://fate-suite.ffmpeg.org/"
ELSEWHERE = {"dav1d": "https://raw.githubusercontent.com/videolan/dav1d/1.6.0/include/dav1d/",
             "wpt": "https://raw.githubusercontent.com/web-platform-tests/wpt/2f2b4fd619dc87911d6e0610b52a6559516e348e/webvtt/parsing/"}


def lock() -> dict[str, str]:
    """The SHA-256 of each"""
    return {name: digest for digest, name in (line.split() for line in LOCK.read_text().splitlines() if line and line[0] != "#")}


def assets(folder: str) -> list[Path]:
    """The streams of a folder, or an exit that says how to get them"""
    paths = [ASSETS / name for name in lock() if name.startswith(folder + "/")]
    if missing := [p for p in paths if not p.is_file()]:
        sys.exit(f"SKIPPED: {missing[0]} is not there: run python3 tests/assets.py")
    return paths


def fetch(name: str) -> None:
    folder, _, rest = name.partition("/")
    source = ELSEWHERE[folder] + rest if folder in ELSEWHERE else SOURCE + name
    with urllib.request.urlopen(source, timeout=120) as answer:
        data = answer.read()
    found = hashlib.sha256(data).hexdigest()
    assert found == lock()[name], f"{source} has SHA-256 {found}, and assets.lock wants {lock()[name]}"
    path = ASSETS / name
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(data)
    os.replace(part, path)


def main() -> None:
    rows = lock()
    gone = [name for name, digest in rows.items() if not (ASSETS / name).is_file() or hashlib.sha256((ASSETS / name).read_bytes()).hexdigest() != digest]
    with ThreadPoolExecutor(6) as jobs:
        list(jobs.map(fetch, gone))
    print(f"assets: {len(gone)} fetched, {len(rows) - len(gone)} were there already")


if __name__ == "__main__":
    main()
