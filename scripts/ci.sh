#!/usr/bin/env bash
# scripts/ci.sh [--part K/N]
#
# Every gate of npkvideo: the Phase-0 seeds, the proof gate, and one suite for each work package. What a suite checks is
# written at its top. --part 2/4 runs every fourth step, beginning with the second: several machines share the work.
#
# The other libraries have to be checked out next to this repository. NIKOS is needed too: where it is not installed, as on hosted
# runners, NPKVIDEO_ALLOW_NO_NIKOS=1 leaves the proofs out and says so; everything else runs.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

part=1 parts=1
if (( $# > 0 )); then
    [[ $# == 2 && "$1" == --part && "$2" =~ ^([1-9])/([1-9])$ ]] && (( BASH_REMATCH[1] <= BASH_REMATCH[2] )) || {
        echo "usage: scripts/ci.sh [--part K/N]" >&2
        exit 2
    }
    part="${BASH_REMATCH[1]}" parts="${BASH_REMATCH[2]}"
fi

for sibling in alternative-intelligence-cp/nitpick shaglama/npk{audio,bus,compress,img,text-bidi}; do
    [[ -d "../${sibling#*/}" ]] || {
        echo "[ci] FAIL: ../${sibling#*/} is missing: git clone https://github.com/$sibling next to this repository" >&2
        exit 1
    }
done

has_nikos=0
if command -v "${IKOS_PP:-ikos-pp}" >/dev/null 2>&1 && command -v "${IKOS_ANALYZER:-ikos-analyzer}" >/dev/null 2>&1; then
    has_nikos=1
elif [[ "${NPKVIDEO_ALLOW_NO_NIKOS:-0}" != "1" ]]; then
    echo "[ci] FAIL: ikos-pp / ikos-analyzer not found (set NPKVIDEO_ALLOW_NO_NIKOS=1 to do without the proofs)" >&2
    exit 1
fi

count=0 ran=0
step() { # label, command...
    count=$((count + 1))
    (( (count - 1) % parts == part - 1 )) || return 0
    echo "=== [$count] $1 ==="
    shift
    "$@"
    ran=$((ran + 1))
}

if (( has_nikos )); then
    step "Phase-0 seeds (AT-VID-02)" bash scripts/verify_seed.sh --require-nikos
    step "the proof gate finds planted faults" python3 -B tests/nikos_gate.py
else
    step "Phase-0 seeds, without NIKOS" bash scripts/verify_seed.sh
fi
step "WP-07 headers of H.264, HEVC, AV1 and VP9 next to FFmpeg and dav1d (AT-VID-07, 08, 09, 10, 24, 25)" python3 -B tests/wp07_headers.py
step "WP-04 MP4, Matroska and WebM next to FFmpeg (AT-VID-03, 04, 05, 06, 24, 27)" python3 -B tests/wp04_files.py
step "WP-14 colours, sizes, QOI-Stream and recordings (AT-VID-16, 17, 21, 24)" python3 -B tests/wp14_pixels.py
step "WP-19 films next to a model (AT-VID-17, 18, 19, 21, 22, 24, 27)" python3 -B tests/wp19_player.py
step "WP-21 films with all threads, their sound, and nothing left behind (AT-VID-19, 22, 23)" python3 -B tests/wp21_live.py
step "WP-18 subtitles (AT-VID-20, 24)" python3 -B tests/wp18_subtitles.py
step "WP-17 the clock, the order of pictures, and a decoder that dies (AT-VID-18, 19, 22)" python3 -B tests/wp17_clock.py
step "WP-28 proofs, and no floating point (AT-VID-01, 02)" python3 -B tests/wp28_proofs.py
step "WP-27 what pictures cost (AT-VID-16)" python3 -B tests/wp27_bench.py
step "WP-30 the programs of the README" python3 -B tests/wp30_readme.py
step "the blueprint and the code agree" python3 -B tests/check_npkvideo_plan.py

echo "[ci] $ran of $count steps passed (part $part/$parts)$( (( has_nikos )) || echo ', without the proofs')"
