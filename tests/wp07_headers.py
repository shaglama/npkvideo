#!/usr/bin/env python3
"""WP-VID-07, 08, 09 and 31 to 34 (AT-VID-07, 08, 09, 10, 24, 25): what streams of H.264, HEVC, AV1 and VP9 say of their pictures.

- Streams of encoders with many settings, and 140 streams from the conformance suites: every number of every header is the one that FFmpeg reads, up to where the picture itself begins.
- H.264 and HEVC: the pictures that one may refer to are those of FFmpeg's decoder, picture by picture, and so is the order in which they are shown.
- AV1: what follows from the headers of this picture and earlier ones is what dav1d has worked out, also when a picture names only two of the seven that it is built on.
- Pictures that never came: a picture that is built on one of them says so, and only such a picture.
- Headers with wrong bits, and packets that are cut or in another order: everything ends, and the builds agree.
"""

from fractions import Fraction
from pathlib import Path
import random
import re
import struct
import sys

import suite
import films
import streams

program = suite.Program(Path(__file__).with_suffix(".npk"))
STATUS = suite.enum("VideoStatus", "contracts/video_types.npk")
NEW_UNIT, NOT_READ = -4611686018427387904, -4611686018427387903


def split(noted: tuple[int, ...]) -> list[list[int]]:
    """What was noted of each unit"""
    found = []
    for v in noted:
        if v == NEW_UNIT:
            found.append([])
        else:
            found[-1].append(v)
    return found


def compare(name: str, got: list[int], title: str, want: list[tuple[str, int, int]], ends: tuple[str, ...]) -> None:
    """The numbers of a header, and that nothing that matters is left behind them"""
    got, k = iter(got), 0
    for g in got:
        assert k < len(want), f"{name}: {title}: numbers too many"
        if g == NOT_READ:
            until = want[k][2] + next(got)
            while k < len(want) and want[k][2] < until:
                k += 1
            continue
        what, w, _ = want[k]
        assert g == w, f"{name}: {title}: number {k}, {what}, is {g} and should be {w}"
        k += 1
    left = want[k][0] if k < len(want) else "the end"
    assert left in ends, f"{name}: {title}: it stops before {left}"


# --- H.264
X264 = [
    dict(options={"preset": "ultrafast"}),
    dict(options={"bf": "3", "g": "12", "preset": "medium"}),
    dict(options={"bf": "8", "x264-params": "b-pyramid=normal:ref=5:keyint=40"}),
    dict(options={"bf": "4", "x264-params": "b-pyramid=strict:ref=3:keyint=25:min-keyint=5"}),
    dict(options={"x264-params": "ref=16:bframes=5:b-pyramid=normal:weightp=2"}, size=(64, 48)),
    dict(options={"x264-params": "slices=4:ref=4:bframes=2"}),
    dict(options={"x264-params": "intra-refresh=1:keyint=10:bframes=0"}),
    dict(options={"x264-params": "open-gop=1:keyint=10:bframes=3:b-pyramid=normal"}),
    dict(options={"x264-params": "cqm=jvt:transform-8x8-mode=1:cabac=0"}),
    dict(options={"x264-params": "cqm4=16,17,18,19,16,17,18,19,16,17,18,19,16,17,18,19"}),
    dict(options={"x264-params": "constrained-intra=1:weightp=1:weightb=1:keyint=8:chroma-qp-offset=4"}),
    dict(options={"profile": "baseline", "x264-params": "keyint=300"}, frames=300, size=(32, 32)),
    dict(options={"x264-params": "nal-hrd=vbr:vbv-maxrate=500:vbv-bufsize=500:pic-struct=1:colorprim=bt709:transfer=bt709:colormatrix=bt709:range=tv:chromaloc=2:overscan=show"}),
    dict(options={"x264-params": "stitchable=1:aud=1:keyint=5"}, aspect=Fraction(40, 33)),
    dict(options={"x264-params": "sliced-threads=1:threads=4"}, size=(176, 144)),
    dict(options={}, size=(162, 98)),
    dict(options={"x264-params": "bframes=3:b-adapt=0:frame-packing=3"}, rate=Fraction(30000, 1001)),
]
PICTURE = "idr is_ref intra clears sps pps frame_num idr_id top bottom slot incomplete sets".split()


def read_h264(stream, packets=None, level="both"):
    cases = [(1, stream.about), *((0, p) for p in packets or [p for p, _ in stream.packets])]
    for status, noted, slices, size, data in program.batch([], cases, both=level == "both")[1:]:
        v = struct.unpack_from(f"<{noted + 13 + 17 * 6 + slices}q", data)
        refs = [v[noted + 13 + 6 * k:noted + 19 + 6 * k] for k in range(17)]
        yield STATUS[status], split(v[:noted]), dict(zip(PICTURE, v[noted:])), [r for r in refs if r[0]], v[noted + 115:], data[len(data) - size:]


def same_headers(name, stream, got, kinds: dict[int, tuple[str, ...]], type_of) -> int:
    trace, numbers = stream.trace(), 0
    for k, ((status, noted, *_), want) in enumerate(zip(got, trace[1:])):
        want = [(t, u) for t, u in want if type_of(u) in kinds]
        if status != "Ok":
            return numbers
        assert len(noted) == len(want), f"{name}, packet {k}: {len(noted)} units and not {[t for t, _ in want]}"
        for g, (title, w) in zip(noted, want):
            compare(f"{name}, packet {k}", g, title, w, kinds[type_of(w)])
            numbers += len(g)
    return numbers


def lists_of(said: list[str]) -> set[tuple] | None:
    """The references that FFmpeg's decoder says it has at the first slice of a packet: (long, number, order count)"""
    for k, line in enumerate(said):
        if "nal_unit_type: 1(" in line or "nal_unit_type: 5(" in line:
            break
    else:
        return None
    k = max([k, *(i for i, line in enumerate(said) if line.startswith("Frame num gap"))])
    found, long = set(), None
    for line in said[k + 1:]:
        if line.startswith(("short term list", "long term list")):
            if long and line.startswith("short"):
                break
            long = line.startswith("long")
        elif long is not None:
            if not (m := re.match(r"(\d+) fn:(\d+) poc:(-?\d+) ", line)):
                break
            count = int(m[3])
            found.add((int(long), int(m[1 if long else 2]), count - 65536 if count > 32768 else count))        # FFmpeg begins at 65536 where it has nothing to go by
    return found


def refused_h264(trace) -> str | None:
    """What a stream has that no graphics hardware decodes, or that this library leaves out"""
    for _, u in (u for packet in trace for u in packet):
        u = streams.numbers(u)
        if "nal_unit_type" not in u:
            continue
        if u.get("frame_mbs_only_flag") == 0:
            return "fields"
        if u.get("num_slice_groups_minus1", 0):
            return "slice groups"
        if u.get("bit_depth_luma_minus8", 0) or u.get("chroma_format_idc", 1) != 1:
            return "other pixels"
        if u["nal_unit_type"] in (2, 3, 4) or u.get("profile_idc") == 88:
            return "the extended profile"


def one_h264(n: int) -> str:
    if n < len(X264):
        stream = streams.Stream("film", films.film("mp4", **X264[n]))
        name = f"x264 {n}"
    else:
        name, path = streams.conformance("h264-conformance")[n - len(X264)]
        stream = streams.Stream(name, path.read_bytes())
    got = list(read_h264(stream))
    bad = sorted({g[0] for g in got} - {"Ok"})
    if why := refused_h264(stream.trace()):
        assert bad == ["Unsupported"], f"{name}: {bad} with {why}"
        return f"{name}: refused, {why}"
    assert not bad, f"{name}: {bad} at packet {[g[0] != 'Ok' for g in got].index(True)}"
    numbers = same_headers(name, stream, got, {7: ("rbsp_stop_one_bit",), 8: ("rbsp_stop_one_bit",), 1: ("cabac_init_idc", "slice_qp_delta"), 5: ("cabac_init_idc", "slice_qp_delta")}, lambda u: streams.numbers(u).get("nal_unit_type"))
    said, shown = stream.decode({"debug": "mmco", "strict": "1"})
    epoch, order, most, new = 0, [], 0, None
    size = 1 << 4 + next((v for p in stream.trace() for _, u in p for name, v, _ in u if name == "log2_max_pic_order_cnt_lsb_minus4"), 28)
    for k, (_, _, p, refs, places, out) in enumerate(got):
        if not places:
            continue
        want = lists_of(said[k])
        if p["intra"] and not want:
            want = None             # FFmpeg makes no lists for these
        if want and new is not None and (0, 0, new) in want:
            want = want - {(0, 0, new)} | {(0, 0, 0)}           # a picture that made all others be forgotten counts as the first from then on, which FFmpeg doesn't write
        have = {(r[1], r[2], min(r[3], r[4])) for r in refs if not r[5]}
        if want:
            want -= {w for w in want if w[:2] in {(r[1], r[2]) for r in refs if r[5]}}          # the order count of a picture that never was
        if want and new is not None:
            want, have = ({(a, b, c % size) for a, b, c in x} for x in (want, have))           # and goes on with another multiple of what is written
        assert p["idr"] or want is None or want == have, f"{name}, packet {k}: the references are {sorted(have)} and should be {sorted(want)}"
        most = max(most, len(have))
        assert not p["incomplete"], f"{name}, packet {k}: something is missing"
        if p["clears"]:
            epoch, new = epoch + 1, None if p["idr"] else min(p["top"], p["bottom"])
        order.append(((epoch, 0 if p["clears"] else min(p["top"], p["bottom"])), k))
        sizes = [b - a for a, b in zip(places, [*places[1:], len(out)])]
        assert out == b"".join(b"\0\0\1" + x for x in slices_of(stream.packets[k][0], stream.about)) and len(sizes) == len(places), f"{name}, packet {k}: the slices"
    assert [k for _, k in sorted(order)] == shown, f"{name}: shown in another order"
    return f"{name}: {len(got)} packets, {numbers} numbers, {most} references"


def gaps(n: int) -> str:
    """Pictures that never came, whether the stream says that this may be or not: the others are kept as FFmpeg's decoder keeps them, and those that may need a missing one say so"""
    ask = random.Random(f"gaps {n}")
    stream = streams.Stream("film", films.film("mp4", **X264[ask.choice([1, 2, 4, 5])]))
    trace, allowed = stream.trace(), n % 2
    about = bytearray(stream.about)
    if allowed:
        at = streams.place(stream, "gaps_in_frame_num_allowed_flag")
        about[8 + at // 8] |= 128 >> at % 8
    is_ref = [bool((u := streams.numbers(p[-1][1]))["nal_ref_idc"]) + (u["nal_unit_type"] == 5) for p in trace[1:]]
    # FFmpeg doesn't see that one is missing when a picture that nobody refers to came before it with the same number
    gone = set(ask.sample([k for k in range(1, len(is_ref)) if is_ref[k] == 1 and is_ref[k - 1]], ask.randint(1, 3)))
    gone -= {k for k in gone if k - 1 in gone}
    left = [k for k in range(len(stream.packets)) if k not in gone]
    stream.about, stream.extra = bytes(about), bytes(about)
    got = list(read_h264(stream, [stream.packets[k][0] for k in left]))
    said, _ = stream.decode({"debug": "mmco", "strict": "1"}, [stream.raw[k][0] for k in left])
    some = 0
    for k, (status, _, p, refs, _, _) in zip(left, got):
        assert status == "Ok", (k, status)
        want = lists_of(said[left.index(k)])
        missing = {(r[1], r[2]) for r in refs if r[5]}
        if want and not p["idr"]:
            have = {(r[1], r[2], min(r[3], r[4])) for r in refs}
            assert {h for h in have if h[:2] not in missing} == {w for w in want if w[:2] not in missing} and {h[:2] for h in have} == {w[:2] for w in want}, f"{n}, picture {k}: {sorted(have)} and not {sorted(want)}"
        if not allowed:
            assert p["incomplete"] == bool(missing), (k, p, refs)
        some += bool(missing)
    assert some
    return f"gaps {n}: {len(gone)} pictures gone, {some} have a missing one beside them"


def slices_of(packet: bytes, about: bytes) -> list[bytes]:
    wide, at, found = (about[4] & 3) + 1 if about else 4, 0, []
    while at < len(packet):
        size = int.from_bytes(packet[at:at + wide], "big")
        if packet[at + wide] & 31 in (1, 5):
            found.append(packet[at + wide:at + wide + size])
        at += wide + size
    return found


# --- HEVC
X265 = [
    dict(options={"x265-params": "log-level=none:keyint=10"}),
    dict(options={"x265-params": "log-level=none:keyint=30:bframes=8:b-pyramid=1:ref=5", "preset": "slow"}),
    dict(options={"x265-params": "log-level=none:keyint=10:open-gop=1:bframes=4"}),
    dict(options={"x265-params": "log-level=none:keyint=10:open-gop=0:bframes=0:intra-refresh=1"}),
    dict(options={"x265-params": "log-level=none:repeat-headers=1:aud=1:hrd=1:vbv-bufsize=1000:vbv-maxrate=1000:info=0"}),
    dict(options={"x265-params": "log-level=none:slices=3:wpp=1:bframes=2"}, size=(320, 240)),
    dict(options={"x265-params": "log-level=none:scaling-list=default:weightp=1:weightb=1"}),
    dict(options={"x265-params": "log-level=none:keyint=12:temporal-layers=3:bframes=3"}),
    dict(options={"x265-params": "log-level=none:ctu=16:min-cu-size=8:no-sao=1:no-deblock=1:cbqpoffs=3:crqpoffs=-3:tskip=1"}),
    dict(options={"x265-params": "log-level=none:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:range=limited:hdr10=1:max-cll=1000,400"}, pixels="yuv420p10le"),
    dict(options={"x265-params": "log-level=none:display-window=2,2,2,2:videoformat=pal:chromaloc=1"}, size=(162, 98)),
    dict(options={"x265-params": "log-level=none:constrained-intra=1:lossless=1:rect=1:amp=1"}, aspect=Fraction(40, 33)),
    dict(options={"x265-params": "log-level=none:bframes=3"}, pixels="yuv444p"),
    dict(options={"x265-params": "log-level=none:ref=8:bframes=0"}, size=(64, 64), frames=40),
]
HEVC_PICTURE = "irap idr is_ref clears hidden incomplete type vps sps pps poc slot set set_bits set_from before after long sets none".split()
HEVC_HEADS = {32: ("vps_num_hrd_parameters", "vps_extension_flag"), 33: ("rbsp_stop_one_bit", "extension_data", "inter_view_mv_vert_constraint_flag"), 34: ("rbsp_stop_one_bit", "extension_data", "poc_reset_info_present_flag")}
HEVC_HEADS |= {k: ("slice_temporal_mvp_enabled_flag", "slice_sao_luma_flag", "num_ref_idx_active_override_flag", "slice_qp_delta", "slice_deblocking_filter_disabled_flag") for k in (*range(10), *range(16, 22))}


def read_hevc(stream, packets=None):
    for status, noted, slices, size, data in program.batch([], [(1, 1, stream.about), *((0, p) for p in packets or [p for p, _ in stream.packets])], both=True)[1:]:
        v = struct.unpack_from(f"<{noted + 20 + 17 * 3 + 24 + slices}q", data)
        at = noted + 20
        refs = {k: (v[at + 3 * k + 1], v[at + 3 * k + 2]) for k in range(17) if v[at + 3 * k]}
        at += 51
        p = dict(zip(HEVC_PICTURE, v[noted:]))
        lists = [v[at:at + p["before"]], v[at + 8:at + 8 + p["after"]], v[at + 16:at + 16 + p["long"]]]
        yield STATUS[status], split(v[:noted]), p, refs, lists, v[at + 24:], data[len(data) - size:]


def refused_hevc(trace) -> str | None:
    for _, u in (u for packet in trace for u in packet):
        u = streams.numbers(u)
        if u.get("nuh_layer_id", 1) or u["nal_unit_type"] not in (33, 34):
            continue
        if u["nal_unit_type"] == 33 and (u["chroma_format_idc"] != 1 or u["bit_depth_luma_minus8"] != u["bit_depth_chroma_minus8"] or u["bit_depth_luma_minus8"] not in (0, 2)):
            return "other pixels"
        if any(u.get(f"{x}_{n}_flag", 0) for x in ("sps", "pps") for n in ("range_extension", "scc_extension")):
            return "extensions"


def one_hevc(n: int) -> str:
    if n < len(X265):
        name, stream = f"x265 {n}", streams.Stream("film", films.film("mp4", video="libx265", **X265[n]))
    else:
        name, path = streams.conformance("hevc-conformance")[n - len(X265)]
        stream = streams.Stream(name, path.read_bytes())
    got, trace = list(read_hevc(stream)), stream.trace()
    bad = sorted({g[0] for g in got} - {"Ok"})
    if why := refused_hevc(trace):
        assert bad == ["Unsupported"], f"{name}: {bad} with {why}"
        return f"{name}: refused, {why}"
    assert not bad, f"{name}: {bad} at packet {[g[0] != 'Ok' for g in got].index(True)}"
    read, most, order, epoch, skipped = 0, 0, [], 0, 0
    _, shown = stream.decode({"strict": "1"})
    for k, ((_, noted, p, refs, lists, places, out), units) in enumerate(zip(got, trace[1:])):
        want = [(t, u) for t, u in units if (d := streams.numbers(u)).get("nuh_layer_id") == 0 and d["nal_unit_type"] in HEVC_HEADS and d.get("first_slice_segment_in_pic_flag", 1)]
        assert len(noted) == len(want), f"{name}, packet {k}: {len(noted)} units and not {[t for t, _ in want]}"
        for g, (title, w) in zip(noted, want):
            compare(f"{name}, packet {k}", g, title, w, HEVC_HEADS[streams.numbers(w)["nal_unit_type"]])
            read += len(g)
        if not places:
            skipped += 1
            continue
        assert not p["incomplete"] and all(s in refs for l in lists for s in l) and p["slot"] not in refs, f"{name}, packet {k}: {p} {refs} {lists}"
        assert all(refs[s][1] < p["poc"] for s in lists[0]) and all(refs[s][1] > p["poc"] for s in lists[1]) and all(refs[s][0] for s in lists[2]), f"{name}, packet {k}: {p} {refs} {lists}"
        most = max(most, len(refs))
        epoch += p["clears"]
        order.append(((epoch, p["poc"]), k, p["hidden"]))
    assert len({o[0] for o in order}) == len(order), f"{name}: two pictures with one order count"
    # FFmpeg throws away what it hasn't shown when a stream begins anew, for streams may ask for that. A player shows everything when its time comes
    gone = {k for _, k, _ in order} - set(shown)
    assert [k for _, k, unshown in sorted(order) if not unshown and k not in gone] == shown, f"{name}: shown in another order"
    assert all(unshown or at[0] < epoch for at, k, unshown in order if k in gone), f"{name}: {gone} should be shown"
    return f"{name}: {len(got)} packets, {read} numbers, {most} references, {skipped} left out"


# --- AV1
SVT = [
    dict(options={"preset": "8", "g": "20"}),
    dict(options={"preset": "4", "svtav1-params": "film-grain=20"}),
    dict(options={"preset": "10", "svtav1-params": "tile-rows=1:tile-columns=1"}, size=(256, 192)),
    dict(options={"preset": "10", "svtav1-params": "tile-rows=2:tile-columns=3"}, size=(640, 512), frames=8),
    dict(options={"preset": "6", "svtav1-params": "superres-mode=1:superres-denom=12:superres-kf-denom=10"}, size=(320, 240)),
    dict(options={"preset": "8", "svtav1-params": "pred-struct=1:rc=2:tbr=200"}, size=(320, 240)),
    dict(options={"preset": "8", "svtav1-params": "enable-overlays=1:keyint=30"}),
    dict(options={"preset": "8", "svtav1-params": "enable-qm=1:qm-min=0:qm-max=8:enable-variance-boost=1"}),
    dict(options={"preset": "8", "svtav1-params": "scm=1:irefresh-type=1:keyint=8"}),
    dict(options={"preset": "8", "svtav1-params": "resize-mode=2:resize-denom=12:resize-kf-denom=12"}, size=(320, 240)),
    dict(options={"preset": "8", "svtav1-params": "aq-mode=1:lossless=0"}, pixels="yuv420p10le"),
    dict(options={"preset": "8", "svtav1-params": "lossless=1"}, size=(128, 128)),
    dict(options={"preset": "8", "svtav1-params": "hierarchical-levels=5:lookahead=40"}, frames=70),
    dict(options={"preset": "3", "svtav1-params": "enable-dlf=2:enable-cdef=1:enable-restoration=1"}, size=(320, 240), frames=20),
]
AV1_PICTURE = [(n, int(c or 1)) for n, _, c in (x.partition("*") for x in """type width upscaled height hint showable resilient no_cdf_update no_cdf_end screen_tools integer_mv own_size primary refresh render_width render_height denom superres intrabc
short_refs fine_mv filter motion_modes ref_mvs ref*7 uniform size_bytes columns_log2 rows_log2 columns rows context_tile none column*65 row*65 q q_y_dc q_u_dc q_u_ac q_v_dc q_v_ac matrices qm_y qm_u qm_v segments segment_map segment_temporal segment_data feature*8 value*64
delta_q delta_q_res delta_lf delta_lf_res delta_lf_multi all_lossless level*4 sharpness lf_deltas lf_update ref_delta*8 mode_delta*2 damping cdef_bits cdef*32 lr_type*3 lr_size*3 tx_mode compound skip_mode skip_a skip_b warped reduced_tx motion_type*8 motion*48 grain
grain_update grain_seed points_y points_cb points_cr grain_from_luma grain_scaling grain_lag grain_shift grain_scale_shift grain_overlap grain_clip grain_from curve_y*28 curve_cb*20 curve_cr*20 around_y*24 around_cb*25 around_cr*25 cb*3 cr*3""".split())]


def read_av1(stream, packets=None):
    """For each packet its pictures: (status, noted, what it is, the picture, slots of the eight, tiles, bytes)"""
    pictures = []
    for status, noted, tiles, size, data in program.batch([], [(1, 2, stream.about), *((0, p) for p in packets or [p for p, _ in stream.packets])], both=True, many=True)[1:]:
        if tiles == -1:
            yield pictures
            pictures = []
            continue
        v = struct.unpack_from(f"<{(len(data) - size) // 8}q", data)
        what, at = dict(zip("shows incomplete slot shown bias lossless header_at sets".split(), v[noted:])), noted + 8
        p = {}
        for name, count in AV1_PICTURE:
            p[name] = list(v[at:at + count])
            at += count
        pictures.append((STATUS[status], split(v[:noted]), what, p, v[at:at + 8], v[at + 8:at + 8 + tiles], data[len(data) - size:]))


def as_dav1d(p: dict) -> dict:
    """A picture in the way in which dav1d describes it"""
    shift = 5 if p["column"][1] % 32 == 0 and p["columns"][0] > 1 else 4
    d = {n: p[n] for n in """type width upscaled height hint showable resilient no_cdf_update no_cdf_end screen_tools own_size primary refresh render_width render_height denom superres intrabc uniform columns_log2 rows_log2 columns rows
        context_tile q q_y_dc q_u_dc q_u_ac q_v_dc q_v_ac matrices segments delta_q delta_q_res delta_lf delta_lf_res delta_lf_multi all_lossless level sharpness lf_deltas ref_delta mode_delta tx_mode compound skip_mode warped reduced_tx grain""".split()}
    if p["type"][0] in (1, 3):
        d |= {n: p[n] for n in "integer_mv short_refs ref fine_mv filter motion_modes ref_mvs".split()}
        d |= {"motion_type": p["motion_type"][1:], "motion": p["motion"][6:]}
        if p["skip_a"][0]:
            d["may_skip"], d["skip_refs"] = [1], [p["skip_a"][0] - 1, p["skip_b"][0] - 1]
    if p["segments"][0]:
        d |= {n: p[n] for n in ("segment_map", "segment_temporal", "segment_data")}
        for s in range(8):
            has, v = p["feature"][s], p["value"][8 * s:8 * s + 8]
            d[f"segment{s}"] = [*v[:5], v[5] if has & 32 else -1, has >> 6 & 1, has >> 7 & 1]
    if p["matrices"][0]:
        d |= {n: p[n] for n in ("qm_y", "qm_u", "qm_v")}
    if p["columns_log2"][0] + p["rows_log2"][0]:
        d["size_bytes"] = p["size_bytes"]
    count = 1 << p["cdef_bits"][0]
    if not (p["all_lossless"][0] or p["intrabc"][0]):
        d["damping"] = p["damping"]
    d |= {"cdef_bits": p["cdef_bits"], "cdef_y": [p["cdef"][4 * i] << 2 | p["cdef"][4 * i + 1] for i in range(count)], "cdef_uv": [p["cdef"][4 * i + 2] << 2 | p["cdef"][4 * i + 3] for i in range(count)]}
    d["lr_type"] = [[0, 2, 3, 1][t] for t in p["lr_type"]]
    if any(p["lr_type"]):
        d["lr_size"] = p["lr_size"][:2]
    if p["grain"][0]:
        d |= {n: p[n] for n in "grain_update grain_seed grain_from_luma grain_scaling grain_lag grain_shift grain_scale_shift grain_overlap grain_clip".split()}
        d |= {f"grain_{c}": p[f"curve_{c}"][:2 * p[f"points_{c}"][0]] for c in ("y", "cb", "cr")}
        n = 2 * p["grain_lag"][0] * (p["grain_lag"][0] + 1)
        if p["points_y"][0]:
            d["grain_around_y"] = [v - 128 for v in p["around_y"][:n]]
        for c in "cb", "cr":
            if p["grain_from_luma"][0] or p[f"points_{c}"][0]:
                d[f"grain_around_{c}"] = [v - 128 for v in p[f"around_{c}"][:n + bool(p["points_y"][0])]]
            if p[f"points_{c}"][0]:
                d[f"grain_{c}_mult"] = [p[c][0] - 128, p[c][1] - 128, p[c][2] - 256]
    return d


def one_av1(n: int) -> str:
    if n < len(SVT):
        name, stream = f"svt {n}", streams.Stream("film", films.film("mp4", video="libsvtav1", **SVT[n]))
    else:
        name, path = streams.conformance("av1-test-vectors")[n - len(SVT)]
        stream = streams.Stream(name, path.read_bytes())
    got, trace, other = list(read_av1(stream)), stream.trace(), streams.dav1d([p for p, _ in stream.packets])
    read, decoded, again, other, features = 0, 0, 0, iter(other), set()
    for k, (pictures, want) in enumerate(zip(got, trace[1:], strict=True)):
        where = f"{name}, packet {k}"
        noted = [u for p in pictures for u in p[1]]
        assert len(noted) == len(want), f"{where}: {len(noted)} units and not {len(want)}"
        for g, (title, w) in zip(noted, want):
            whole = streams.numbers(w)["obu_type"] in (1, 3, 4, 6)
            compare(where, g, title, w if whole else w[:len(g)], ("the end", "trailing_one_bit"))
            read += len(g)
        for status, _, what, p, kept, tiles, data in pictures:
            assert status == "Ok" and not what["incomplete"], (where, status, what)
            if not what["shows"]:
                continue
            at, d = next(other)
            assert at == k, f"{where}: dav1d is at packet {at}"
            if what["shows"] == 1:
                decoded += 1
                assert len(tiles) == 2 * p["columns"][0] * p["rows"][0] and sum(tiles[1::2]) <= len(data) and tiles[-2] + tiles[-1] == len(data), (where, tiles, len(data))
                assert what["slot"] in kept or not p["refresh"][0], (where, what, kept)
                columns = [c // (c0 := p["column"][1] // d["column"][1]) for c in p["column"][1:p["columns"][0]]] if p["columns"][0] > 1 else []
                rows = [c // (p["row"][1] // d["row"][1]) for c in p["row"][1:p["rows"][0]]] if p["rows"][0] > 1 else []
                assert columns == d["column"][1:] and rows == d["row"][1:], (where, p["column"], d["column"])
            else:
                again += 1
                p = p | {"refresh": d["refresh"]}
            for what_it_is, w in as_dav1d(p).items():
                assert d[what_it_is] == w, f"{where}: {what_it_is} is {w} and dav1d has {d[what_it_is]}"
            features |= {n for n in "superres intrabc short_refs segments delta_lf all_lossless lf_update skip_mode warped matrices grain own_size".split() if p[n][0]} | ({"restoration"} if any(p["lr_type"]) else set()) | ({"motion"} if any(p["motion_type"]) else set())
    assert next(other, None) is None, name
    return f"{name}: {len(got)} packets, {read} numbers, {decoded} pictures, {again} shown again, {' '.join(sorted(features))}"


# --- VP9
VPX = [
    dict(options={"cpu-used": "5", "g": "12"}),
    dict(options={"cpu-used": "2", "auto-alt-ref": "1", "lag-in-frames": "25", "b": "200k"}, frames=70),
    dict(options={"cpu-used": "5", "aq-mode": "2", "b": "100k"}, size=(320, 240)),
    dict(options={"cpu-used": "5", "aq-mode": "3", "b": "60k", "deadline": "realtime", "error-resilient": "default"}, size=(320, 240)),
    dict(options={"cpu-used": "8", "tile-columns": "2", "tile-rows": "2", "frame-parallel": "1"}, size=(1152, 64), frames=10),
    dict(options={"cpu-used": "5", "lossless": "1"}),
    dict(options={"cpu-used": "5", "color_range": "pc", "colorspace": "bt709"}),
    dict(options={"cpu-used": "5", "ts-parameters": "ts_number_layers=3:ts_target_bitrate=20,40,80:ts_rate_decimator=4,2,1:ts_periodicity=4:ts_layer_id=0,2,1,2", "error-resilient": "default", "b": "80k"}),
    dict(options={"cpu-used": "5"}, pixels="yuv444p"),
]
VP9_PICTURE = """shows incomplete at size slot type shown intra refresh width height render_width render_height depth ref0 ref1 ref2 bias filter context last_mvs delta0 delta1 delta2 delta3 mode0 mode1 columns_log2 rows_log2 header_bytes compressed_bytes lossless
segments absolute""".split()


def read_vp9(stream, packets=None):
    pictures = []
    for status, noted, last, _, data in program.batch([], [(1, 3, b""), *((0, p) for p in packets or [p for p, _ in stream.packets])], both=True, many=True)[1:]:
        if last == -1:
            yield pictures
            pictures = []
            continue
        v = struct.unpack_from(f"<{len(data) // 8}q", data)
        pictures.append((STATUS[status], split(v[:noted]), dict(zip(VP9_PICTURE, v[noted:])), v[noted + 40:noted + 80], v[noted + 80:]))


def one_vp9(n: int) -> str:
    if n < len(VPX):
        name, stream = f"vpx {n}", streams.Stream("film", films.film("webm", video="libvpx-vp9", **VPX[n]))
    else:
        name, path = streams.conformance("vp9-test-vectors")[n - len(VPX)]
        stream = streams.Stream(name, path.read_bytes())
    got, trace = list(read_vp9(stream)), stream.trace()
    bad = {p[0] for pictures in got for p in pictures} - {"Ok"}
    first = streams.numbers(next(u for p in trace for t, u in p if t == "Frame"))
    if first["profile_low_bit"] or first.get("ten_or_twelve_bit", 0):
        assert bad == {"Unsupported"}, (name, bad)
        return f"{name}: refused"
    assert not bad, (name, bad)
    shown, sizes, read, decoded, again, last, state = [], [], 0, 0, 0, None, [(1, 0, -1, -1), (0, 0)]
    for k, (pictures, want) in enumerate(zip(got, trace[1:], strict=True)):
        want = [(t, u) for t, u in want if t == "Frame"]
        packet, at = stream.packets[k][0], 0
        pictures = [p for p in pictures if p[1]]
        assert len(pictures) == len(want), f"{name}, packet {k}: {len(pictures)} pictures and not {len(want)}"
        for (_, noted, p, rules, kept), (title, w) in zip(pictures, want):
            where, w = f"{name}, packet {k}", [(a.replace(".delta_coded", ""), b, c) for a, b, c in w]
            compare(where, noted[0], title, w, ("the end",))
            read += len(noted[0])
            u = streams.numbers(w)
            assert not p["incomplete"] and p["at"] >= at, (where, p)
            at = p["at"] + p["size"]
            if p["shows"] == 2:
                again += 1
                shown.append(k)
                sizes.append(None)
                continue
            decoded += 1
            assert p["header_bytes"] * 8 - 8 < w[-1][2] + 16 <= p["header_bytes"] * 8, where
            assert packet[p["at"]] >> 6 == 2 and p["slot"] not in [s for i, s in enumerate(kept) if not p["refresh"] >> i & 1] and all(kept[i] == p["slot"] for i in range(8) if p["refresh"] >> i & 1), (where, p, kept)
            if u["error_resilient_mode"] or p["intra"]:
                state = [(1, 0, -1, -1), (0, 0)]
            state = [tuple(u.get(f"loop_filter_{x}_deltas[{i}]", v) for i, v in enumerate(s)) for x, s in zip(("ref", "mode"), state)]
            assert [tuple(p[f"delta{i}"] for i in range(4)), (p["mode0"], p["mode1"])] == state, (where, state)
            mvs = last is not None and not u["error_resilient_mode"] and last == (p["width"], p["height"], 1, 0)
            assert p["last_mvs"] == mvs, (where, last, p)
            last = p["width"], p["height"], p["shown"], u.get("intra_only", 0)
            if p["shown"]:
                shown.append(k)
                sizes.append((p["width"], p["height"]))
    found = stream.sizes()
    assert [k for k, _ in found] == shown, f"{name}: FFmpeg shows {len(found)} pictures, and here are {len(shown)}"
    assert all(s is None or s == size for s, (_, size) in zip(sizes, found)), f"{name}: sizes"
    return f"{name}: {len(got)} packets, {read} numbers, {decoded} pictures, {again} shown again, {len(set(sizes))} sizes"


# --- Streams that aren't whole
def lost(n: int) -> str:
    """HEVC without some of its pictures: the places that stay empty are those of the pictures that were taken out, and FFmpeg's decoder misses the same"""
    ask = random.Random(f"lost {n}")
    stream = streams.Stream("film", films.film("mp4", video="libx265", **X265[ask.choice([0, 1, 2, 5, 7])]))
    gone = set(ask.sample(range(1, len(stream.packets)), ask.randint(1, 6)))
    left = [k for k in range(len(stream.packets)) if k not in gone]
    said, _ = stream.decode({"strict": "1"}, [stream.raw[k][0] for k in left])
    whole, packet_of, pocs = [], {}, []                         # For each picture of the whole stream its lists, as (order count, packet)
    for k, (_, _, p, refs, lists, _, _) in enumerate(read_hevc(stream)):
        if p["clears"]:
            packet_of = {}
        whole.append([[(refs[s][1], packet_of[refs[s][1]]) for s in l] for l in lists])
        packet_of[p["poc"]] = k
        pocs.append(p["poc"])
    missing, refused, anew, taken = 0, False, 0, len(gone)
    for k, (status, _, p, refs, lists, places, _) in zip(left, read_hevc(stream, [stream.packets[k][0] for k in left]), strict=True):
        assert status == "Ok", (k, status)
        anew = p["clears"] if p["irap"] else anew
        got = [[refs[s][1] if s >= 0 else None for s in l] for l in lists]
        want = [[None if at in gone else poc for poc, at in l] for l in whole[k]]
        holes = {poc for l in whole[k] for poc, at in l if at in gone}
        assert got == want and p["incomplete"] == bool(holes), f"{n}, picture {k}: {got} and not {want}"
        named = {int(m[1]) for line in said[left.index(k)] if (m := re.search(r"Could not find ref with POC (-?\d+)", line))}
        # It names one, perhaps one that is only kept for later pictures. After that it has thrown away more than what is missing
        if not refused:
            assert named <= {pocs[at] for at in gone} and (named or not holes or not places), f"{n}, picture {k}: FFmpeg misses {named}, and we {holes}"
        refused = refused or bool(named)
        # Pictures ahead of an open beginning that is gone are taken for those of the beginning before it, and aren't decoded
        gone |= {k} if anew and p["type"] in (8, 9) else set()
        missing += len(holes)
    return f"lost {n}: {taken} pictures gone, {missing} times one is missing"


def with_two(data: bytes, units, ask) -> bytes | None:
    """A packet whose last picture writes only two of the seven pictures that it is built on, if it can be written so"""
    out, at, changed = b"", 0, False
    for _, w in units:
        u = streams.numbers(w)
        head = 1 + (len(streams.leb128(u["obu_size"])) if u["obu_has_size_field"] else 0)
        unit = data[at:at + head + u["obu_size"]]
        at += len(unit)
        place = next((b for a, _, b in w if a == "frame_refs_short_signaling"), None)
        if place and u["obu_type"] == 6 and w[-1][0] in ("is_global[7]", "reduced_tx_set"):
            last, gold = u["ref_frame_idx[0]"], ask.randrange(8)
            if last != gold:
                # A 1, two pictures, and the seven that were written are left out. What comes behind the header begins at a whole byte again
                bits = "".join(f"{b:08b}" for b in unit)
                stop = w[-1][2] + 1
                new = bits[8 * head:place] + "1" + f"{last:03b}{gold:03b}" + bits[place + 22:stop]
                new += "0" * (-len(new) % 8)
                body = bytes(int(new[i:i + 8], 2) for i in range(0, len(new), 8)) + unit[(stop + 7) // 8:]
                unit, changed = unit[:1] + streams.leb128(len(body)) + body, True
        out += unit
    return out if changed else None


def short(n: int) -> str:
    """AV1 that writes only two of the seven pictures that one is built on: the others are those that dav1d finds"""
    ask = random.Random(f"short {n}")
    stream = streams.Stream("film", films.film("mp4", video="libsvtav1", **SVT[ask.choice([0, 1, 5, 12])]))
    said = stream.trace()[1:]
    same, tried = 0, 0
    for k in ask.sample(range(1, len(stream.packets)), 12):
        # One picture of a stream is changed, and the stream ends with it: what follows would be built on a picture that is wrong
        new = with_two(stream.packets[k][0], said[k], ask)
        if new is None:
            continue
        tried += 1
        packets = [d for d, _ in stream.packets[:k]] + [new]
        other = [d for at, d in streams.dav1d(packets) if at == k and "error" not in d]
        got = [p[3] for p in list(read_av1(stream, packets))[k] if p[2]["shows"]]
        if len(other) != len(got):
            continue                                            # With other pictures the header may have a bit more or less (skip_mode_present), and then the tiles are at the wrong place
        for p, d in zip(got, other):
            if p["type"][0] == 1:
                assert p["ref"] == d["ref"] and d["short_refs"] == p["short_refs"] and p["hint"] == d["hint"], f"short {n}, picture {k}: {p['ref']} and not {d['ref']}"
                same += d["short_refs"][0]
    return f"short {n}: {same} pictures of {tried} that were changed"


def many_tiles() -> str:
    """A picture of 4096 x 1024 that says to have 64 columns of tiles and up to 16 rows, each of a byte: 512 may be, and no more"""
    stream = streams.Stream("film", films.film("mp4", video="libsvtav1", frames=1, size=(4096, 1024), options={"preset": "12"}))
    [(data, _)] = stream.packets
    at, seen = 0, {}
    for _, w in stream.trace()[1]:
        u = streams.numbers(w)
        head = 1 + (len(streams.leb128(u["obu_size"])) if u["obu_has_size_field"] else 0)
        if u["obu_type"] == 6:
            break
        at += head + u["obu_size"]
    bits = "".join(f"{b:08b}" for b in data[at:])
    names = [a for a, _, _ in w]
    first = names.index("uniform_tile_spacing_flag")
    behind = next(b for a, _, b in w[first:] if a == "base_q_idx")
    begins, stop = w[first][2], w[-1][2] + 1
    for rows_log2 in range(5):
        # As many ones as there are steps, and a zero unless these are all
        new = bits[8 * head:begins] + "1" + "1" * 6 + "1" * rows_log2 + "0" * (rows_log2 < 4) + "0" * (6 + rows_log2) + "00" + bits[behind:stop]
        new += "0" * (-len(new) % 8)
        # No part of them alone, and for each but the last how long it is, less 1
        tiles = b"\0" + b"\0\x80" * (64 * 2 ** rows_log2 - 1) + b"\x80"
        body = bytes(int(new[i:i + 8], 2) for i in range(0, len(new), 8)) + tiles
        [pictures] = [list(p) for p in read_av1(stream, [data[:at] + data[at:at + 1] + streams.leb128(len(body)) + body])]
        seen[64 * 2 ** rows_log2] = (pictures[-1][0], len(pictures[-1][5]) // 2)
    assert seen == {n: ("Ok", n) if n <= 512 else ("Damaged", 0) for n in (64, 128, 256, 512, 1024)}, seen
    return "up to 512 tiles in a picture of AV1, and not 1,024"


def hostile(n: int) -> str:
    """Headers with bits that are wrong, packets that are cut, and pictures in another order: everything ends, and the builds agree"""
    ask = random.Random(f"hostile {n}")
    codec = n % 4
    made = [("mp4", "libx264", X264), ("mp4", "libx265", X265), ("mp4", "libsvtav1", SVT), ("webm", "libvpx-vp9", VPX)][codec]
    stream = streams.Stream("film", films.film(made[0], video=made[1], **made[2][ask.randrange(6)]))
    packets, about = [p for p, _ in stream.packets], stream.about

    def spoil(data: bytes, near: int) -> bytes:
        b = bytearray(data)
        for _ in range(ask.choice([0, 1, 1, 2, 3, 8])):
            if b:
                at = ask.randrange(min(len(b), near))
                b[at] = ask.choice([b[at] ^ 1 << ask.randrange(8), ask.randrange(256), 0, 255])
        return bytes(b[:ask.randrange(len(b) + 1)] if ask.random() < 0.1 else b)
    cases = []
    for _ in range(12):
        some = [spoil(p, ask.choice([8, 30, 100, 4000])) for p in packets[:ask.randint(2, 20)]]
        if ask.random() < 0.2:
            ask.shuffle(some)
        cases += [(1, codec, spoil(about, 4000) if ask.random() < 0.6 else about), *((0, p) for p in some)]
    found = program.batch([], cases, both=True, many=True)
    return f"hostile {n}: {len(found)} answers, {sum(a[0] == 0 for a in found)} of them fine"


PARTS = {"hostile": (hostile, lambda: suite.count(1000)), "lost": (lost, lambda: suite.count(40)), "short": (short, lambda: suite.count(24)),
         "one_vp9": (one_vp9, lambda: len(VPX) + len(streams.conformance("vp9-test-vectors"))),
         "one_av1": (one_av1, lambda: len(SVT) + len(streams.conformance("av1-test-vectors"))),
         "one_hevc": (one_hevc, lambda: len(X265) + len(streams.conformance("hevc-conformance"))),
         "one_h264": (one_h264, lambda: len(X264) + len(streams.conformance("h264-conformance"))),
         "gaps": (gaps, lambda: 60)}


def tables() -> str:
    """The lists for scaling that count when a stream has none are those of FFmpeg, which has them row by row"""
    source, library = (suite.ROOT / "src/bitstream/hevc.npk").read_text(), streams.library_bytes("libavcodec")
    for name in "intra_list", "inter_list":
        values = [int(v) for v in re.findall(r"(\d+)u8", re.search(rf"func:{name} = .*?;\n", source, re.S)[0])]
        rows = bytearray(64)
        for at, v in zip(streams.diagonal(8), values, strict=True):
            rows[at] = v
        assert bytes(rows) in library, name
    return "the usual lists for scaling are those of FFmpeg"


def main() -> None:
    print("   ", suite.apart(tables))
    print("   ", suite.apart(many_tiles))
    for name, (part, many) in PARTS.items():
        for line in suite.spread(part, list(range(many()))):
            print("   ", line)
    print("WP-07 PASS: the headers of four codecs say what FFmpeg and dav1d read in them, and pictures that are missing are noticed")


if __name__ == "__main__":
    main()
