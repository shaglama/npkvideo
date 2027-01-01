#!/usr/bin/env python3
"""WP-VID-17 and WP-VID-35 (AT-VID-18, 19, and the table behind AT-VID-22): the order of pictures, the clock of a film, and what becomes of it when the decoder dies. Nothing here knows the time: the test makes it up.

- Pictures that come in the order of decoding are shown in that of their times, each as soon as one more waits than may, for every depth.
- The clock goes with what is heard; without it on its own, without a jump; stands still while it is paused, or waits for its first picture, or for at most half a second for its sound.
- All sequences of six events that can happen to a decoder, and longer ones by chance.
"""

from pathlib import Path
import heapq
import itertools
import random
import struct

import suite

program = suite.Program(Path(__file__).with_suffix(".npk"))
STATES = suite.enum("DecodeState", "play/recovery.npk")
EVENTS = suite.enum("DecodeEvent", "play/recovery.npk")
ACTIONS = suite.enum("DecodeAction", "play/recovery.npk")


def words(*v: int) -> bytes:
    return struct.pack(f"<{len(v)}q", *v)


def numbers(b: bytes) -> tuple[int, ...]:
    return struct.unpack(f"<{len(b) // 8}q", b)


def order() -> None:
    r = random.Random(1)
    cases = [(2, [0, 120, 40, 80])]
    for depth in range(17):
        for _ in range(30):
            # An order of decoding in which no picture waits for more than `depth` later ones
            rest, coded = [40 * k for k in range(r.randrange(1, 120))], []
            while rest:
                passed = sum(t > rest[0] for t in coded)
                coded.append(rest.pop(r.randrange(min(len(rest), depth + 1)) if passed < depth else 0))
            cases.append((depth, coded))
    for depth in 0, 1, 5, 31, 99, -3:
        cases.append((depth, [r.randrange(-50, 50) for _ in range(200)]))      # any times at all, and many that are the same
    answers = program.batch([], [(0, depth, words(*pts)) for depth, pts in cases], both=True)
    exact = 0
    for (depth, pts), (*_, b) in zip(cases, answers):
        depth, heap, want = min(max(depth, 0), 31), [], []
        for i, t in enumerate(pts):
            heapq.heappush(heap, (t, i))
            while len(heap) > depth or (i + 1 == len(pts) and heap):
                want += [heapq.heappop(heap)[1], i + 1]
        assert list(numbers(b)) == want, (depth, pts)
        exact += [pts[k] for k in want[::2]] == sorted(pts)
    assert [cases[0][1][k] for k in numbers(answers[0][4])[::2]] == [0, 40, 80, 120]
    assert exact >= 17 * 30, exact
    print(f"    {len(cases)} sequences of pictures, with room for 0 to 31 that wait: {exact} of them come out sorted, as they should")


def clock() -> None:
    r = random.Random(2)
    cases, wants = [], []
    for _ in range(600):
        now, ops, want = r.randrange(10 ** 12), [], []
        base, playing, state, seen_at, quiet = 0, False, "picture", 0, True         # state: waits for a picture, for its sound, or runs
        since = now
        for _ in range(r.randrange(5, 80)):
            now += r.choice([0, 1, 8333, 16667, 100000, 400000])
            at = base + (now - since if playing and state == "runs" else 0)
            what = r.choice("jump play pause seen turn turn turn heard heard".split())
            if what == "jump":
                base = r.randrange(10 ** 10)
                since, state = now, "picture"
                ops.append((0, base, now, 0, 0, 0))
            elif what in ("play", "pause"):
                base, since, playing = at, now, what == "play"
                ops.append((1, int(playing), now, 0, 0, 0))
            elif what == "seen":
                if state == "picture":
                    state, seen_at = "sound", now
                ops.append((2, 0, now, 0, 0, 0))
            else:
                ahead, sound = r.choice([0, 5000, 16667]), r.random() < 0.5 or what == "heard"
                heard = -1
                if what == "heard":
                    heard = max(0, at + r.randrange(-20000, 20000))
                    if playing and state != "picture":
                        base, since, state = heard, now, "runs"
                elif state == "sound" and playing and (not sound or now - seen_at >= 500000):
                    base, since, state = at, now, "runs"
                ops.append((3, int(sound), now, now + ahead, heard, 0))
                want.append(base + (now - since + ahead if playing and state == "runs" else 0))
        cases.append((1, b"".join(words(*o) for o in ops)))
        wants.append(want)
    times = 0
    for (_, ops), want, (*_, b) in zip(cases, wants, program.batch([], cases, both=True)):
        got = list(numbers(b))
        assert got == want, next((k, a, c) for k, (a, c) in enumerate(zip(got, want)) if a != c)
        times += len(got)
    # Numbers that can't be
    wild = [0, 1, -1, 2 ** 63 - 1, -2 ** 63, 2 ** 62, -2 ** 62, 9 * 10 ** 15, 10 ** 15]
    program.batch([], [(1, b"".join(words(r.randrange(4), *[r.choice(wild) if r.random() < 0.9 else r.randrange(2) for _ in range(5)]) for _ in range(60))) for _ in range(500)], both=True)
    print(f"    {times:,} times of 600 clocks that are started, stopped, moved, and led by a sound that comes and goes")


def window() -> None:
    """ATSC IS-191: a picture may be 45 ms early and 15 ms late"""
    r = random.Random(3)
    triples = [(a + d, a, hz) for a in (0, 100000, 10 ** 9) for d in (-15001, -15000, -14999, 0, 44999, 45000, 45001, 8333, 8334, -99000) for hz in (0, 16667, 8333)] + [(r.randrange(10 ** 6), r.randrange(10 ** 6), 16667) for _ in range(500)]
    got = numbers(program.batch([], [(3, b"".join(words(*t) for t in triples))], both=True)[0][4])
    far = last = early = late = 0
    for k, (pts, at, hz) in enumerate(triples):
        last = max(pts, 0) - at
        state = 1 if last > 45000 else 2 if last < -15000 else 0
        early, late = early + (state == 1), late + (state == 2)
        far = last if abs(last) > abs(far) else far
        assert got[2 * k:2 * k + 2] == (state, int(last <= hz // 2)), (pts, at, hz)
    assert got[2 * len(triples):] == (len(triples), early, late, last, far)
    wild = [0, -1, 2 ** 63 - 1, -2 ** 63, 2 ** 62]
    program.batch([], [(3, b"".join(words(*t) for t in itertools.product(wild, repeat=3)))], both=True)
    print(f"    {len(triples)} pictures in front of their time and behind it")


def decoder() -> None:
    """What has to be true of every sequence, and what some say exactly"""
    names = {e: k for k, e in enumerate(EVENTS)}

    def play(sequences: list[list[str]]) -> list[list[tuple[str, str]]]:
        answers = program.batch([], [(2, bytes(names[e] for e in s)) for s in sequences], both=True)
        return [[(STATES[b[k]], ACTIONS[b[k + 1]]) for k in range(0, len(b), 2)] for *_, b in answers]

    good = ["DecoderThere", "SessionMade", "PictureDecoded", "PictureShown"]
    exact = [
        (good, "Starting MakeSession, Starting Nothing, Starting Nothing, Running Nothing"),
        (good + ["DecoderLost", "DecoderThere", "SessionMade", "PictureDecoded", "PictureShown"], "Suspended Forget, Suspended MakeSession, Suspended GoToClock, Suspended Nothing, Running Nothing"),
        (good + ["DecoderLost", "DecoderThere", "SessionMade", "PictureShown"] + 299 * ["PictureDecoded"] + ["DecoderLost", "DecoderThere", "Jumped"], "Blocked GiveUp, Blocked Nothing, Blocked Nothing"),
        (good + ["DecoderLost", "DecoderThere", "SessionMade", "PictureShown"] + 300 * ["PictureDecoded"] + ["DecoderLost", "DecoderThere"], "Suspended Forget, Suspended MakeSession"),
        (good + ["DecoderGone", "DecoderThere"], "Unavailable GiveUp, Unavailable Nothing"),
        (["DecoderUnfit"], "Unavailable GiveUp"),
        (["Waited"], "Unavailable GiveUp"),
        (["DecoderThere", "Waited"], "Unavailable GiveUp"),
        (good + ["Waited", "AllShown", "Jumped"], "Running Nothing, Ended Nothing, Running Nothing"),
        (["DecoderThere", "SessionRefused"], "Unavailable GiveUp"),
        (good + ["AllShown", "DecoderLost", "DecoderThere", "SessionMade"], "Suspended Forget, Suspended MakeSession, Suspended GoToClock"),
    ]
    for (events, want), got in zip(exact, play([e for e, _ in exact])):
        want = [tuple(x.split()) for x in want.split(", ")]
        assert got[-len(want):] == want, (events[:12], got[-len(want):])
    r = random.Random(4)
    sequences = [list(s) for s in itertools.product(EVENTS, repeat=5)] + [r.choices(EVENTS, weights=[9, 0.2, 4, 0.2, 9, 0.2, 30, 9, 1, 1, 1], k=r.randrange(20, 900)) for _ in range(2000)]
    seen = set()
    for events, got in zip(sequences, play(sequences)):
        session, losses, decoded, had, before = False, 0, 0, False, "Starting"
        for e, (state, action) in zip(events, got):
            over = before in ("Blocked", "Unavailable")
            if over:
                assert (state, action) == (before, "Nothing")
                break
            # The second loss within 300 pictures after a return, and nothing else, ends it for good
            blocked = e == "DecoderLost" and session and losses > 0 and decoded < 300
            assert (state == "Blocked") == blocked, (events, e)
            assert (action == "GiveUp") == (state in ("Blocked", "Unavailable"))
            assert (action == "Forget") == (e == "DecoderLost" and session and not blocked)
            assert (action == "MakeSession") == (e == "DecoderThere" and not session)
            assert (action == "GoToClock") == (e == "SessionMade" and had)
            if state == "Running" and before != "Running":
                assert (e == "PictureShown" and session) or (e == "Jumped" and before == "Ended")
            if e == "SessionMade":
                losses += had
                session, had, decoded = True, True, 0 if had else decoded
            elif e in ("DecoderLost", "DecoderGone", "DecoderUnfit", "SessionRefused"):
                session = False
            elif e == "PictureDecoded":
                decoded += 1
            seen.add((before, e, state, action))
            before = state
    assert {s for s, *_ in seen} == set(STATES) - {"Blocked", "Unavailable"} and {s for _, _, s, _ in seen} == set(STATES)
    print(f"    {len(sequences):,} sequences of events, in which {len(seen)} different things happen")


def main() -> None:
    order()
    clock()
    window()
    decoder()
    program.no_floats()
    print("WP-17 PASS: pictures in their order, a clock that goes with the sound, and a film that outlives its decoder")


if __name__ == "__main__":
    main()
