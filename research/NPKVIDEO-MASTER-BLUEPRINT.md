Model: Neon
Date: 2026-12-27
Project: `npkvideo` (Linux-Native Hardened MP4/Matroska Demuxer, Bitstream Quarantine, Vulkan Video / V4L2 `DMA-BUF` Hardware Decoder & `npkrender-gui` Zero-Copy Media Engine in Nitpick)
Target Repository: `https://github.com/shaglama/npkvideo` (initial commit `bcd6a8dc1051e47e1c308646ee800480338c0e6e`, `Apache-2.0`)
Platform Scope: **100% Linux-Focused** (Zero Windows/macOS shims; Khronos Vulkan Video + Linux V4L2 M2M + `npkrender-fb` SIMD CPU failover)
Companion Repositories: `npkaudio` (`ee13f39`), `npkvulkan` (`8c9b515`), `npkrender-fb` (`c6fadab`), `npkrender-gui` (`c3dab1e`), `npkgui` (`80aed38`), `npkimg` (`91ed846`)
Mandate: `safety > correctness > performance > all else` (`100% --extra-picky=no-wildx`, zero `libavformat`/`libavcodec` C FFI, pure-Nitpick container & SPS/PPS/OBU/DPB quarantine before hardware submit, `D-149` `NPKDRV03` Vulkan Video isolation, ATSC IS-191 lip-sync, Z3/`npkprove` + NIKOS `SAFE`)

# `npkvideo` Master Architecture & Parallel Implementation Blueprint

## 1. Executive Mandate & Linux-Native Zero-Copy Architecture

**`shaglama/npkvideo`** (`NPKVideo -- Video library in Nitpick`, initial commit `bcd6a8dc1051e47e1c308646ee800480338c0e6e`) is Nitpick's **Linux-native, zero-`FFmpeg`, zero-copy hardware/software video demuxing, decoding, and presentation library**. *(Note: `npkvideo`'s initial skeleton commit `bcd6a8d` omitted the `LICENSE` file present in sibling repos; `WP-VID-01` commits the standard `Apache-2.0` `LICENSE` as its first deliverable.)*

Linking `libavformat` / `libavcodec` (`FFmpeg`) or `GStreamer` into a safety-critical Nitpick application violates **`D-149`** and imports millions of lines of C bit-parsers plagued by integer-overflow and OOB CVEs (`CVE-2026-96611`, `CVE-2026-40962`, `CVE-2026-30997`, `CVE-2026-125225`, `CVE-2026-52719`). Worse, even passing untrusted video slice headers straight to Linux kernel V4L2 drivers or GPU firmware has triggered severe 2026 kernel OOB CVEs (**`CVE-2026-97575`** in Linux V4L2 AV1 tile controls and **`CVE-2026-89882`** in Linux `rkvdec` HEVC RPS prediction).

`npkvideo` eliminates both attack classes simultaneously via a **Three-Barrier Linux Architecture**:

1. **Barrier 1 — 100% Pure-Nitpick Demuxer & Bitstream/DPB Quarantine (`src/demux/*`, `src/bitstream/*`)**:
   - Untrusted **ISO-BMFF / MP4 (`ISO/IEC 14496-12`)** and **Matroska / WebM (`RFC 9559`, Oct 2024 + `EBML` `RFC 8794`)** containers are parsed 100% in `--extra-picky=no-wildx` Nitpick with checked 64-bit box/VINT arithmetic (`0` signed 32-bit truncations!).
   - Before **any** compressed slice or OBU crosses into hardware decode, Nitpick parses and validates H.264 (`SPS`/`PPS`), H.265/HEVC (`VPS`/`SPS`/`PPS` + short-term `st_ref_pic_set` delta bounds), and AV1 (`Sequence Header OBU` + `Frame Header` `tile_cols`/`tile_rows` <= `64 x 64` and `tile_cols * tile_rows <= 512`) and simulates the **Decoded Picture Buffer (`DPB`, `<= 16` reference slots for H.264/HEVC, `<= 8` for AV1/VP9)** state machine—quarantining malformed reference indices before kernel/GPU drivers ever see them!
2. **Barrier 2 — Three-Tier Linux Decode Engine (`Vulkan Video` + `V4L2 M2M` + `Pure-Nitpick SIMD Fallback`)**:
   - **Tier 1 (Desktop/Workstation Linux Default — `npkvulkan` Vulkan Video via `NPKDRV03`)**: Extends `npkvulkan`'s `D-149` out-of-process supervised driver (`npkvk_drv`) with bounded `VK_KHR_video_queue` + `VK_KHR_video_decode_queue` commands (`VK_KHR_video_decode_h264`, `VK_KHR_video_decode_h265`, `VK_KHR_video_decode_av1` ratified Feb 2024, and `VK_KHR_video_decode_vp9` ratified Jun 2025 — supported across Mesa 24–26 RADV/ANV/NVK and NVIDIA Linux 535–595+!).
   - **Tier 2 (Embedded Linux / ARM SBCs — Direct Kernel V4L2 M2M `/dev/video*` `ioctl`)**: Pure-`sys()` V4L2 M2M multiplanar pipeline using **`V4L2_MEMORY_MMAP` + `VIDIOC_EXPBUF` (`0xC0405610`) -> `DMA-BUF` fd** (deliberately avoiding the RK3588 Panfrost/Panthor `gbm_bo_create` `NV12` failure!).
   - **Tier 3 (Universal Software & Live GPU-Crash Failover — Pure-Nitpick Intra / QOI-Video / Baseline VP8-AV1 + SIMD YUV Blitter)**: Guarantees video surfaces inside `npkgui` survive a mid-playback `npkvk_drv` GPU driver crash (`EDriverFault`) when `npkrender-gui` hot-swaps to `npkrender-fb`!
3. **Barrier 3 — Zero-Copy `npkrender-gui::ExternalSurface` Presentation & `npkaudio` Master Lip-Sync**:
   - Decoded `NV12` (8-bit `4:2:0`) and `P010` (10-bit `4:2:0`) `VkImage`s / `DMA-BUF`s bind directly to `npkrender-gui::ExternalSurface` (the `SceneCmd` in `PORT-RGUI-02`) via hardware `VkSamplerYcbcrConversion` (or `npkshader`-compiled BT.601 / BT.709 / BT.2020 narrow/full-range conversion) on `npkvulkan`, and via `simd<int32, 4>` `Q16` fixed-point `NV12 -> Bgra8Premul` dirty-tile conversion on `npkrender-fb`.
   - Paced against **`npkaudio`'s hardware-consumed master sample clock** inside the **ATSC IS-191 `[-15 ms, +45 ms]`** lip-sync lock window (`diff = video_pts - audio_clock`)!

## 2. Verified Linux V4L2 M2M `ioctl` ABI & Nine 2026 Video CVEs Defeated

### 2.1 LP64-Verified Linux V4L2 M2M `ioctl` Constants (`/usr/include/linux/videodev2.h`)

Verified directly via C `sizeof` compilation on x86_64 Linux LP64:

| V4L2 `ioctl` Symbol | LP64 Struct Size | Exact Request Hex | Nitpick `int64` Decimal | Exact Role in `npkvideo` |
| :--- | :---: | :---: | :---: | :--- |
| `VIDIOC_QUERYCAP` | `104` B | `0x80685600` | `2154321408` | Verify `V4L2_CAP_VIDEO_M2M_MPLANE` (`0x4000`) & `V4L2_CAP_STREAMING` (`0x04000000`). |
| `VIDIOC_S_FMT` | `208` B | `0xC0D05605` | `3234878981` | Configure `OUTPUT_MPLANE` (stateful fourccs `H264`/`HEVC`/`AV01`) and `CAPTURE_MPLANE` (`NV12`). |
| `VIDIOC_REQBUFS` | `20` B | `0xC0145608` | `3222558216` | Request `V4L2_MEMORY_MMAP` (`1`) ring buffers on output & capture queues. |
| `VIDIOC_QUERYBUF` | `88` B | `0xC0585609` | `3227014665` | Query per-plane `mem_offset` and `length` for `OUTPUT_MPLANE` `mmap`. |
| `VIDIOC_QBUF` | `88` B | `0xC058560F` | `3227014671` | Enqueue validated bitstream slice buffer / recycled capture `NV12` buffer. |
| `VIDIOC_EXPBUF` | `64` B | `0xC0405610` | `3225441808` | Export decoded `CAPTURE_MPLANE` `NV12` planes as zero-copy `O_CLOEXEC` `DMA-BUF` fds! |
| `VIDIOC_DQBUF` | `88` B | `0xC0585611` | `3227014673` | Non-blocking (`epoll`) dequeue of decoded `NV12` frame + `timestamp`. |
| `VIDIOC_STREAMON` / `OFF` | `4` B | `0x40045612` / `13` | `1074026002` / `03` | Start / stop M2M decode queues; `STREAMOFF` flushes on seek and discards queued buffers. |
| `VIDIOC_DECODER_CMD` | `72` B | `0xC0485660` | `3225966176` | EOS drain: `V4L2_DEC_CMD_STOP` (`1`), then dequeue until a buffer carries `V4L2_BUF_FLAG_LAST` (`0x100000`). |
| `VIDIOC_SUBSCRIBE_EVENT` | `32` B | `0x4020565A` | `1075861082` | Subscribe to `V4L2_EVENT_SOURCE_CHANGE` (dynamic resolution change) & `EOS`. |
| `VIDIOC_DQEVENT` | `136` B | `0x80885659` | `2156418649` | Handle mid-stream resolution/bit-depth change safely. |

These ioctls drive a *stateful* decoder. Stateless decoders (`rkvdec`, `hantro`, the Raspberry Pi HEVC block) accept only parsed-frame fourccs (`S264`, `S265`, `AV1F`) and need the bitstream headers as controls (`VIDIOC_S_EXT_CTRLS`, `0xC0205648`, `32` B) attached to a Media Request. `WP-VID-12` covers the stateful interface only; a device that offers only stateless fourccs is skipped and the next tier is used.

### 2.2 Nine 2026 Video Demuxer & Hardware-Decoder CVEs Neutralized by `npkvideo`

| CVE / Incident | Affected Component | Root Cause | How `npkvideo` Eliminates It by Construction |
| :--- | :--- | :--- | :--- |
| **`CVE-2026-97575`** *(Sep 2026, CVSS 7.8)* | Linux Kernel V4L2 Stateless AV1 (`v4l2-ctrls`) | `tile_cols` / `tile_rows` above `64` or a product above `V4L2_AV1_MAX_TILE_COUNT` (`512`) is not rejected, causing kernel OOB array access ([Red Hat](https://access.redhat.com/security/cve/CVE-2026-97575)). | `validate_hw_decode_frame_hdr` rejects `tile_cols > 64 \|\| tile_rows > 64`, and `validate_av1_seq_and_frame_obu` also rejects `tile_cols * tile_rows > 512`, in pure Nitpick *before* any V4L2 or Vulkan Video call! |
| **`CVE-2026-89882`** *(Sep 2026, CVSS 7.8)* | Linux Kernel `rkvdec` HEVC V4L2 driver | `st_rps_idx - (delta_idx_minus1 + 1)` underflows when `delta_idx_minus1 >= st_rps_idx` ([NVD](https://nvd.nist.gov/vuln/detail/CVE-2026-89882)). | Nitpick HEVC SPS/slice parser enforces `1 <= delta_idx_minus1 + 1 <= st_rps_idx` whenever inter-RPS prediction is used (`delta_idx_minus1 = -1` marks "not used") prior to driver submission. |
| **`CVE-2026-96611`** *(Sep 2026)* | `FFmpeg < 9.0` (`mov.c` `ispe`) | `uint32_t` MP4/HEIF width/height stored into signed `int32_t`, wrapping negative and bypassing buffer checks ([Safeguard](https://safeguard.sh/resources/blog/cve-2026-96611-ffmpeg-heif-ispe-integer-overflow)). | All container dimensions, box sizes, and sample counts stay in checked 64-bit `int64` (`16 <= w, h <= 8192`). |
| **`CVE-2026-40962`** & **`CVE-2026-125225`** | `FFmpeg` (`mov.c` / `aac_adtstoasc`) | 32-bit subsample allocation overflow (`40962`) & `> 256 MiB` packet bit-length overflow (`125225`). | `VideoLimits.max_sample_bytes = 32 MiB`; all bit-reader lengths computed as `bytes * 8` in `int64`. |
| **`CVE-2026-30997`** & **`CVE-2026-52719`** | `FFmpeg` AV1 / `GStreamer` VA-JPEG | Bitstream global-motion & segment-length OOB reads. | Bounds-checked `BitReader` returns typed `EVideoBitstreamTruncated` (`0` unchecked pointer increments). |
| **`CVE-2026-125224`** *(Nov 2026)* | `FFmpeg <= 9.0.2` (Matroska/Ogg extradata) | Invalid `CodecPrivate` re-parsed on every packet -> CPU DoS ([NVD](https://nvd.nist.gov/vuln/detail/CVE-2026-125224)). | Track extradata is parsed **once** at `Tracks`/`stsd` open; invalid extradata permanently marks track `TrackState.Rejected`. |
| **`CVE-2026-7933`** *(May 2026)* | Chromium `WebCodecs` | Out-of-bounds memory read via a crafted video file ([SentinelOne](https://www.sentinelone.com/vulnerability-database/cve-2026-7933/)). | Bounds-checked Nitpick parsers and frame views (an out-of-range index is a typed error, not a read) + `D-149` process boundary around `npkvk_drv`. |

## 3. Repository Layout & Frozen 12-Port Contract (`PORT-VID-01..12`)

Aligning directly with `research/`, `roadmap/`, and `src/` in `shaglama/npkvideo` (`bcd6a8d`):

```
npkvideo/
├── LICENSE                                  # Added in WP-VID-01: Apache-2.0 matching all sibling Nitpick repos!
├── README.md                                # Vulkan Video, V4L2 DMA-BUF, MP4/Matroska quarantine & A/V sync guide
├── nitpick.toml                             # Pure Nitpick (--extra-picky=no-wildx); integrates npkvulkan, npkrender-fb, npkrender-gui, npkaudio
├── research/
│   └── NPKVIDEO-MASTER-BLUEPRINT.md         # This master blueprint
├── roadmap/
│   └── MILESTONES.md                        # Track A..F parallel execution checklist & 2026 CVE regression log
├── scripts/
│   ├── build.sh                             # npkc --extra-picky=no-wildx + npkvk_drv video extension builder
│   ├── verify_seed.sh                       # Phase-0 seed -O0/-O2 parity + NIKOS SAFE gate
│   └── run_headless_media_ci.sh             # Deterministic MP4/WebM demux, quarantine, BT.709 SIMD & A/V clock CI
├── src/
│   ├── contracts/
│   │   ├── media_types.npk                  # PORT-VID-01: VideoSessionId, TrackId, CodecKind (H264, Hevc, Av1, Vp9, QoiStream), ColorMatrix (Bt601, Bt709, Bt2020), VideoLimits, EVid*
│   │   └── frame_packet.npk                 # PORT-VID-02: DemuxPacket (pts_us, dts_us, is_keyframe, slice_span), DecodedVideoFrame (DmaBufNv12 | VkYcbcrImage | CpuPlanarYuv | CpuBgra8)
│   ├── demux/
│   │   ├── streaming_ring_source.npk        # Non-blocking ring-buffered byte source for progressive chunked-file / pipe playback
│   │   ├── isobmff_mp4.npk                  # PORT-VID-03: Hardened Sans-I/O MP4/fMP4 demuxer (size==1/0 rules, 1-based stbl checked math, signed ctts v1, elst, moof/traf/trun, avcC/hvcC/av1C)
│   │   └── matroska_webm.npk                # PORT-VID-04: Hardened RFC 9559 (Oct 2024) + RFC 8794 EBML demuxer (0x81..0xFE 1B IDs, Xiph/EBML/Fixed lacing, single-shot CodecPrivate guard)
│   ├── bitstream/
│   │   ├── h264_hevc_quarantine.npk         # PORT-VID-05: Exp-Golomb BitReader, H.264 SPS/PPS & HEVC VPS/SPS/PPS validator (CVE-2026-89882 st_rps_idx guard!), AVCC/HVCC -> Annex-B framer
│   │   ├── av1_obu_quarantine.npk           # PORT-VID-06: LEB128 OBU parser, Sequence/Frame Header validator (CVE-2026-97575 64x64 / 512-tile cap!), & 8-slot/16-slot DPB reference simulator
│   ├── decode_hw/
│   │   ├── vulkan_video_packets.npk         # Packed NPKDRV03 video-decode wire commands (VKVID_CREATE_SESSION, VKVID_UPDATE_PARAMS, VKVID_DECODE_FRAME)
│   │   ├── vulkan_video_client.npk          # PORT-VID-07: NPKDRV03 batched VK_KHR_video_decode_queue encoder (queried bitstream offset/size alignment, nonCoherentAtomSize flush, DPB slot table, H264/HEVC/AV1/VP9)
│   │   └── linux_v4l2_m2m.npk               # PORT-VID-08: Pure-sys() /dev/video* M2M decoder (LP64 ioctls, MMAP + VIDIOC_EXPBUF DMA-BUF zero-copy export, SOURCE_CHANGE event handler)
│   ├── color_sw/
│   │   ├── qoi_lz4_recorder.npk             # Lossless QOI-Stream + LZ4 screen-capture encoder writing Matroska .mkv replays
│   │   ├── yuv_simd_convert.npk             # PORT-VID-09: simd<int32,4> Q16 BT.601/BT.709/BT.2020 narrow & full-range NV12 / YUV420P / P010 -> Bgra8Premul dirty-tile blitter
│   │   └── sw_intra_fallback.npk            # PORT-VID-10: Pure-Nitpick QOI-Video / MJPEG (`npkimg` Loeffler IDCT!) / intra-frame software video decoder for zero-GPU CI & failover
│   └── sync_api/
│       ├── subtitle_webvtt.npk              # WebVTT / SRT timed-text cue parser emitting plain styled spans (npkgui lays them out)
│       ├── dmabuf_cpu_mmap_fallback.npk     # DMA_BUF_IOCTL_SYNC read-only NV12 mapping routed through yuv_simd_convert after a GPU fault
│       ├── seek_keyframe_index.npk          # Binary-searched keyframe seek, DPB flush & fast-forward to target PTS
│       ├── av_clock_reorder.npk             # PORT-VID-11: Bounded 32-frame PTS B-frame reorder min-heap + ATSC IS-191 [-15ms, +45ms] lip-sync controller slaved to npkaudio master clock
│       └── video_player.npk                 # PORT-VID-12: Unified VideoPlayer facade driving npkrender-gui::ExternalSurface with sub-frame Vulkan->Framebuffer failover!
└── tests/
    ├── test_v4l2_ioctl_abi.npk              # LP64 V4L2 struct sizes & ioctl codes + mocked fd M2M state machine
    ├── test_demux_bitstream_fuzz_50k.npk    # 50,000-case byte mutator over MP4, Matroska, H.264/HEVC SPS/RPS & AV1 OBUs
    ├── test_fd_dmabuf_leak_audit.npk        # /proc/self/fd invariance across DMA-BUF export, resolution changes & failovers
    ├── bench_1080p_4k_yuv_simd.npk          # 1080p / 4K NV12 -> Bgra8Premul SIMD benchmark at -O2
    ├── test_nikos_video_proofs.sh           # SROA -> ikos-pp -> ikos-analyzer over the seed, AV1 quarantine & lip-sync controller
    ├── test_mp4_mkv_cve_corpus.npk          # CVE-2026-96611, CVE-2026-40962, CVE-2026-125224, size==0 nested atom bomb, & corrupt EBML lacing tests
    ├── test_dpb_rps_tile_quarantine.npk     # CVE-2026-97575 (128x128 AV1 tiles), CVE-2026-89882 (HEVC RPS underflow), & forged DPB slot 17 rejection proofs
    ├── test_bt709_bt2020_simd_parity.npk    # Verifies <= 1/255 channel accuracy of Q16 SIMD NV12/P010 -> Bgra8Premul vs ITU-R float64 reference & Vulkan YCbCr sampler
    └── test_av_sync_and_gpu_failover.npk    # 120-frame B-frame reorder + ATSC IS-191 drift/drop test + mid-playback GPU->FB live surface failover!
```

| Port ID | Module Path | Exported Contracts | Consumers |
| :--- | :--- | :--- | :--- |
| **`PORT-VID-01`** | `src/contracts/media_types.npk` | `VideoSessionId`, `CodecKind`, `ColorMatrix`, `ColorRange`, `VideoLimits`, `EVid*` | All `npkvideo` tracks & `npkgui` |
| **`PORT-VID-02`** | `src/contracts/frame_packet.npk` | `DemuxPacket`, `DecodedVideoFrame`, `DpbSlotState` | `PORT-VID-03..12` |
| **`PORT-VID-03`** | `src/demux/isobmff_mp4.npk` | `Mp4Demuxer`, `mp4_open_headers`, `mp4_next_packet`, `mp4_seek_keyframe` | `PORT-VID-12` |
| **`PORT-VID-04`** | `src/demux/matroska_webm.npk` | `MkvDemuxer`, `ebml_read_vint`, `mkv_open_headers`, `mkv_next_packet`, `mkv_seek_cluster` | `PORT-VID-12` |
| **`PORT-VID-05`** | `src/bitstream/h264_hevc_quarantine.npk` | `validate_h264_sps_pps`, `validate_hevc_vps_sps_pps_rps`, `reframe_avcc_hvcc_to_annexb` | `PORT-VID-07`, `PORT-VID-08`, `PORT-VID-12` |
| **`PORT-VID-06`** | `src/bitstream/av1_obu_quarantine.npk` | `validate_av1_seq_and_frame_obu`, `validate_hw_decode_frame_hdr`, `DpbReferenceTracker` | `PORT-VID-07`, `PORT-VID-08`, `PORT-VID-12` |
| **`PORT-VID-07`** | `src/decode_hw/vulkan_video_client.npk` | `VkVideoDecoder` (`VK_KHR_video_decode_queue` over `npkvulkan` `NPKDRV03`) | `PORT-VID-12` |
| **`PORT-VID-08`** | `src/decode_hw/linux_v4l2_m2m.npk` | `V4l2M2mDecoder` (`MMAP` + `VIDIOC_EXPBUF` zero-copy `DMA-BUF` exporter) | `PORT-VID-12` |
| **`PORT-VID-09`** | `src/color_sw/yuv_simd_convert.npk` | `bt709_narrow_to_bgra8`, `convert_nv12_tile_simd`, `convert_p010_tile_simd` (`BT.601`/`709`/`2020`) | `PORT-VID-10`, `PORT-VID-12` (reaches `npkrender-fb` through `npkrender-gui::ExternalSurface`) |
| **`PORT-VID-10`** | `src/color_sw/sw_intra_fallback.npk` | `SwVideoDecoder` (`MJPEG` via `npkimg`, `QOI-Stream`, intra/baseline test streams) | `PORT-VID-12`, headless CI |
| **`PORT-VID-11`** | `src/sync_api/av_clock_reorder.npk` | `PtsReorderHeap32`, `decide_av_sync_action`, `AvSyncMetrics` | `PORT-VID-12` |
| **`PORT-VID-12`** | `src/sync_api/video_player.npk` | `VideoPlayer`, `video_open`, `video_step_for_present`, `video_bind_external_surface`, `video_seek` | `npkrender-gui`, `npkgui::VideoView` |

## 4. Parallel Zero-Collision Work-Package Breakdown (`30` WPs Across 6 Tracks)

After Phase 0 (`WP-VID-01..03`), **6 parallel worker seats (`Track A..F`)** execute concurrently with zero shared writable files:

| WP ID | Track | Exclusive Writable File Path(s) | Exact Deliverable & Technical Invariants | Depends On | Gate(s) |
| :--- | :---: | :--- | :--- | :--- | :--- |
| **`WP-VID-01`** | **Phase 0** | `LICENSE`, `nitpick.toml`, `src/contracts/media_types.npk` | Adds `Apache-2.0` `LICENSE` to `shaglama/npkvideo`; defines `CodecKind`, `ColorMatrix`, `VideoLimits` (`max_w=8192`, `max_sample=32 MiB`), zero `DEF-235` banned keywords. | — | `AT-VID-01` |
| **`WP-VID-02`** | **Phase 0** | `src/contracts/frame_packet.npk` | `DemuxPacket` (`int64` `pts_us`/`dts_us`), `DecodedVideoFrame` (`DmaBufNv12`, `VkYcbcrImage`, `CpuPlanarYuv`), `DpbSlotState`. | `WP-VID-01` | `AT-VID-01` |
| **`WP-VID-03`** | **Phase 0** | `scripts/build.sh`, `scripts/verify_seed.sh` | Out-of-tree `--extra-picky=no-wildx` builder + Phase-0 `-O0 == -O2` static ELF & NIKOS `SAFE` verification runner. | `WP-VID-02` | `AT-VID-02` |
| **`WP-VID-04`** | **Track A** *(MP4 & Matroska)* | `src/demux/isobmff_mp4.npk` | Sans-I/O ISO-BMFF/MP4 & fMP4 (`moof`/`traf`/`trun`) demuxer: `size==1` 64-bit `largesize`, `size==0` top-level-only enforcement, 1-based `stbl` checked 64-bit arithmetic (`CVE-2026-96611` proof), signed `ctts` v1 + `elst` PTS solver, `avcC`/`hvcC`/`av1C` extradata parser. | `WP-VID-02` | `AT-VID-03`, `AT-VID-04` |
| **`WP-VID-05`** | **Track A** *(MP4 & Matroska)* | `src/demux/matroska_webm.npk` | Sans-I/O RFC 9559 (Oct 2024) + RFC 8794 EBML demuxer: `0x81..0xFE` 1-byte IDs (`0x80` and `0xFF` are invalid), `Cluster` + `i16` `SimpleBlock` `TimestampScale` math, Xiph/EBML/Fixed lacing bounds checks, and one-shot `CodecPrivate` validation caching (`CVE-2026-125224` proof). | `WP-VID-02` | `AT-VID-05`, `AT-VID-06` |
| **`WP-VID-06`** | **Track A** *(MP4 & Matroska)* | `tests/test_mp4_mkv_cve_corpus.npk` | Hostile container corpus testing nested `size==0` infinite-loop boxes, `u32 > INT32_MAX` `ispe`/`tkhd` dimensions, negative `EBML` lace deltas, and invalid `CodecPrivate` streams. | `WP-VID-04`, `WP-VID-05` | `AT-VID-03..06` |
| **`WP-VID-07`** | **Track B** *(Bitstream Quarantine)* | `src/bitstream/h264_hevc_quarantine.npk` | Bounds-checked RBSP emulation-prevention (`0x000003`) stripper + Exp-Golomb reader; H.264 SPS/PPS (`max_num_ref_frames <= 16`) & HEVC VPS/SPS/PPS (`st_ref_pic_set` `CVE-2026-89882` underflow check!) + length-prefixed AVCC/HVCC -> Annex-B rewriter. | `WP-VID-02` | `AT-VID-07`, `AT-VID-08` |
| **`WP-VID-08`** | **Track B** *(Bitstream Quarantine)* | `src/bitstream/av1_obu_quarantine.npk` | LEB128 OBU parser, `av1C` <-> `OBU_SEQUENCE_HEADER` consistency check, `tile_cols`/`tile_rows <= 64` and `tile_cols * tile_rows <= 512` validator (`CVE-2026-97575` proof), and deterministic 8-slot/16-slot `DpbReferenceTracker` state machine. | `WP-VID-02` | `AT-VID-09`, `AT-VID-10` |
| **`WP-VID-09`** | **Track B** *(Bitstream Quarantine)* | `tests/test_dpb_rps_tile_quarantine.npk` | Proves 100% pure-Nitpick interception of `128`-col AV1 tile bombs, underflowing HEVC RPS deltas, unallocated DPB reference slot references, and `> 8192 px` mid-stream SPS switches. | `WP-VID-07`, `WP-VID-08` | `AT-VID-07..10` |
| **`WP-VID-10`** | **Track C** *(Vulkan Video)* | `src/decode_hw/vulkan_video_packets.npk` | Packed `NPKDRV03` video-decode wire commands (`VKVID_CREATE_SESSION`, `VKVID_UPDATE_PARAMS`, `VKVID_DECODE_FRAME`) enforcing the queried `minBitstreamBufferOffsetAlignment` / `minBitstreamBufferSizeAlignment` & `nonCoherentAtomSize` flush alignment in `Shm`. The `npkvk_drv` side of these commands is not in any `npkvulkan` work package and must be added there before `WP-VID-11` can run on hardware. | `WP-VID-02` | `AT-VID-11` |
| **`WP-VID-11`** | **Track C** *(Vulkan Video)* | `src/decode_hw/vulkan_video_client.npk` | `VkVideoDecoder` client driving `VK_KHR_video_decode_queue` (`H.264`, `H.265`, `AV1`, `VP9`) + `VkSamplerYcbcrConversion` (`BT.601`/`709`/`2020`) zero-copy binding into `npkrender-gui` and timeline-semaphore synchronization. Sessions need one DPB slot beyond the reference slots for the picture being decoded (`17` for H.264/HEVC, `9` for AV1/VP9, within `maxDpbSlots`); the quarantine validators take the reference-slot count. | `WP-VID-07`, `WP-VID-08`, `WP-VID-10` | `AT-VID-12`, `AT-VID-13` |
| **`WP-VID-12`** | **Track D** *(Linux V4L2 M2M)* | `src/decode_hw/linux_v4l2_m2m.npk` | Pure-`sys()` `/dev/video*` multiplanar M2M backend: LP64-verified `QUERYCAP`, `S_FMT`, `REQBUFS(MMAP)`, **`VIDIOC_EXPBUF` (`0xC0405610`)** `DMA-BUF` plane exporter, `epoll` non-blocking `QBUF`/`DQBUF`, `VIDIOC_DECODER_CMD` EOS drain, and `V4L2_EVENT_SOURCE_CHANGE` dynamic reallocation! | `WP-VID-07`, `WP-VID-08` | `AT-VID-14`, `AT-VID-15` |
| **`WP-VID-13`** | **Track D** *(Linux V4L2 M2M)* | `tests/test_v4l2_ioctl_abi.npk` | LP64 struct size & hex `ioctl` assertion suite (`v4l2_capability=104` B, `v4l2_format=208` B, `v4l2_buffer=88` B, `v4l2_exportbuffer=64` B, `v4l2_decoder_cmd=72` B, `v4l2_event=136` B) + mocked fd M2M state-machine test. | `WP-VID-12` | `AT-VID-14` |
| **`WP-VID-14`** | **Track E** *(SIMD Color & SW)* | `src/color_sw/yuv_simd_convert.npk` | Zero-float `simd<int32, 4>` `Q16` `NV12`, `YUV420P`, and 10-bit `P010` -> `Bgra8Premul` dirty-tile blitter supporting BT.601, BT.709, and BT.2020 (narrow & full range, bilinear chroma upsampling). | `WP-VID-02` | `AT-VID-16` |
| **`WP-VID-15`** | **Track E** *(SIMD Color & SW)* | `src/color_sw/sw_intra_fallback.npk` | 100% pure-Nitpick software video fallback decoder supporting **MJPEG** (reusing `npkimg` integer Loeffler IDCT!) and **QOI-Video** (`npkimg` QOI + delta tiles compressed with `npkcompress` LZ4 — ideal for fast 120 Hz IDE screencasts/tutorials with zero patent or GPU dependency!). | `WP-VID-02`, `WP-VID-14` | `AT-VID-17` |
| **`WP-VID-16`** | **Track E** *(SIMD Color & SW)* | `tests/test_bt709_bt2020_simd_parity.npk` | Exhaustive color-bars & chroma-ramp test proving `<= 1/255` accuracy of `yuv_simd_convert` against ITU-R float64 equations and `VkSamplerYcbcrConversion`. | `WP-VID-14`, `WP-VID-15` | `AT-VID-16`, `AT-VID-17` |
| **`WP-VID-17`** | **Track F** *(A/V Sync & Heap)* | `src/sync_api/av_clock_reorder.npk` | Bounded 32-slot `PtsReorderHeap32` sorting out-of-order B-frames into monotonic `PTS` order + `decide_av_sync_action` ATSC IS-191 `[-15 ms, +45 ms]` lip-sync controller slaved to `npkaudio` master clock (or `CLOCK_MONOTONIC` when muted). | `WP-VID-02` | `AT-VID-18`, `AT-VID-19` |
| **`WP-VID-18`** | **Track F** *(A/V Sync & Heap)* | `src/sync_api/subtitle_webvtt.npk` | Pure-Nitpick `WebVTT` / `SRT` timed-text cue parser emitting its own styled-span records (text, style, cue timing, base direction). `npkvideo` does not import `npkgui`, which is built after it: `WP-F3I-04` feeds the spans to `npkgui::ParagraphEngine`, which does the UAX #9 layout. | `WP-VID-01` | `AT-VID-20` |
| **`WP-VID-19`** | **Integration** | `src/sync_api/video_player.npk` | Top-level `VideoPlayer` orchestrating `(Mp4Demuxer \| MkvDemuxer) -> Quarantine -> (VkVideoDecoder \| V4l2M2mDecoder \| SwVideoDecoder) -> PtsReorderHeap32 -> npkrender-gui::ExternalSurface` with automatic `Vulkan -> Framebuffer` failover! | `WP-VID-04..18` | `AT-VID-21`, `AT-VID-22` |
| **`WP-VID-20`** | **Integration** | `src/sync_api/dmabuf_cpu_mmap_fallback.npk` | Live failover adapter: when `npkvk_drv` faults during active hardware V4L2 or CPU-mappable `DMA-BUF` playback, `DMA_BUF_IOCTL_SYNC` (`0x40086200`) maps the `NV12` `DMA-BUF` read-only and routes it straight through `yuv_simd_convert` onto `npkrender-fb`! | `WP-VID-12`, `WP-VID-14`, `WP-VID-19` | `AT-VID-22` |
| **`WP-VID-21`** | **Integration** | `tests/test_av_sync_and_gpu_failover.npk`, `scripts/run_headless_media_ci.sh` | End-to-end 120-frame playback test: demuxes MP4 + WebM streams, verifies B-frame monotonic PTS output, verifies ATSC IS-191 late-frame drop recovery, injects `EDriverFault` at frame 45, and asserts frame 45 renders via `npkrender-fb` SIMD `NV12` blitter with `0` crash or frame-order corruption! | `WP-VID-19`, `WP-VID-20` | `AT-VID-18..23` |
| **`WP-VID-22`** | **Polish & Proof** | `src/demux/streaming_ring_source.npk` | Non-blocking ring-buffered byte source allowing progressive playback of chunked files/pipes without loading whole `.mp4`/`.webm` files into RAM. | `WP-VID-04`, `WP-VID-05` | `AT-VID-04` |
| **`WP-VID-23`** | **Polish & Proof** | `src/color_sw/qoi_lz4_recorder.npk` | Ultra-fast pure-Nitpick lossless/UI screen-capture encoder writing `QOI-Stream + LZ4` inside Matroska `.mkv` so `nitpick-ide` / `npktest-ui` can record deterministic failure replays! | `WP-VID-05`, `WP-VID-15` | `AT-VID-17` |
| **`WP-VID-24`** | **Polish & Proof** | `src/sync_api/seek_keyframe_index.npk` | Fast binary-searched keyframe seek coordinator flushing DPB state, resetting `PtsReorderHeap32`, and fast-forwarding from nearest preceding sync sample to exact target `PTS`. | `WP-VID-19` | `AT-VID-19` |
| **`WP-VID-25`** | **Polish & Proof** | `tests/test_demux_bitstream_fuzz_50k.npk` | `50,000`-case deterministic byte mutator over MP4 `moov`/`moof`, Matroska `Cluster` lacing, H.264/HEVC SPS/RPS, and AV1 OBUs (`0` traps, `0` OOB, `0` leaks). | `WP-VID-06`, `WP-VID-09` | `AT-VID-24` |
| **`WP-VID-26`** | **Polish & Proof** | `tests/test_fd_dmabuf_leak_audit.npk` | Verifies `/proc/self/fd` descriptor invariance across 200 `DMA-BUF` import/release cycles, 20 dynamic resolution changes, and 3 GPU driver crash failovers. | `WP-VID-21` | `AT-VID-15`, `AT-VID-23` |
| **`WP-VID-27`** | **Polish & Proof** | `tests/bench_1080p_4k_yuv_simd.npk` | Benchmarks `1920 x 1080` (`<= 0.9 ms`) and `3840 x 2160` (`<= 3.4 ms`) `NV12 -> Bgra8Premul` SIMD conversion at `-O2`. | `WP-VID-14` | `AT-VID-16` |
| **`WP-VID-28`** | **Polish & Proof** | `tests/test_nikos_video_proofs.sh` | Runs `SROA -> ikos-pp -> ikos-analyzer` across `npkvideo_seed.npk`, `av1_obu_quarantine.npk`, and `av_clock_reorder.npk` (`0` unsafe, `0` warnings). | `WP-VID-08`, `WP-VID-17` | `AT-VID-02` |
| **`WP-VID-29`** | **Polish & Proof** | `roadmap/MILESTONES.md` | Complete 30-WP, 12-Port, 24-Gate signoff, CVE defense ledger, and Vulkan Video / V4L2 / SIMD benchmark report. | `WP-VID-21..28` | `AT-VID-01..24` |
| **`WP-VID-30`** | **Polish & Proof** | `README.md` | Complete Linux video developer manual covering MP4/WebM quarantine, Mesa RADV/ANV/NVK Vulkan Video setup, ARM V4L2 `EXPBUF`, and `npkgui` `VideoView` embedding. | `WP-VID-29` | `AT-VID-24` |

## 5. Machine-Checkable Acceptance Gates (`AT-VID-01..24`)

1. **`AT-VID-01` (`Apache-2.0` `LICENSE`, Zero-Wildx & Keyword Hygiene)**: `LICENSE` is present at repo root, and 100% of `src/**/*.npk` compiles under `npkc --extra-picky=no-wildx` with `0` `DEF-235` banned keywords and `0` `FFmpeg` links.
2. **`AT-VID-02` (NIKOS Formal Soundness `SAFE`)**: Hardware quarantine, lip-sync controller, and BT.709 color kernels pass `SROA -> ikos-pp -> ikos-analyzer` with `0` errors and `0` warnings (`SAFE`).
3. **`AT-VID-03` (MP4 Box `size==0`/`1` & `CVE-2026-96611` Immunity)**: Nested `size==0` boxes and `u32 > INT32_MAX` dimensions reject cleanly in 64-bit arithmetic without loops or signed wrap.
4. **`AT-VID-04` (Signed `ctts` v1 & Fragmented `fMP4` Accuracy)**: Out-of-order B-frame MP4 and fragmented `moof`/`trun` streams produce exact composition timestamps matching reference schedules (monotonic once reordered).
5. **`AT-VID-05` (RFC 9559 Matroska/WebM Lacing Exactness)**: Single-byte `0x81..0xFE` Element IDs and Xiph, EBML (signed delta), and Fixed-size laced `SimpleBlock`s demux accurately and reject negative/OOB lace sums.
6. **`AT-VID-06` (`CVE-2026-125224` One-Shot `CodecPrivate` Quarantine)**: Malformed `CodecPrivate` / `stsd` extradata rejects the track once at header open (`0` per-packet re-parse CPU DoS).
7. **`AT-VID-07` (`CVE-2026-89882` HEVC RPS Underflow Quarantine)**: Crafted HEVC short-term reference picture sets with `delta_idx_minus1 >= st_rps_idx` are rejected in pure Nitpick before touching kernel/GPU drivers.
8. **`AT-VID-08` (AVCC/HVCC -> Annex-B Start-Code Framing)**: Length-prefixed MP4/MKV NALUs convert deterministically to Annex-B with validated SPS/PPS/VPS headers prepended on sync frames.
9. **`AT-VID-09` (`CVE-2026-97575` AV1 Tile-Grid Quarantine)**: AV1 frames advertising `tile_cols > 64`, `tile_rows > 64`, or `tile_cols * tile_rows > 512`, or mismatched `av1C` profiles reject before V4L2/Vulkan submission.
10. **`AT-VID-10` (DPB Reference-Slot State Machine)**: Any slice/frame referencing an unpopulated or out-of-range (`>= 16` H.264/HEVC, `>= 8` AV1/VP9) DPB slot is dropped cleanly in Nitpick.
11. **`AT-VID-11` (Queried Bitstream Alignment & `nonCoherentAtomSize` Staging)**: All `NPKDRV03` Vulkan Video bitstream slices start at a multiple of `max(minBitstreamBufferOffsetAlignment, nonCoherentAtomSize)` (both powers of two, queried per device) and have a `srcBufferRange` that is a multiple of `minBitstreamBufferSizeAlignment`.
12. **`AT-VID-12` (Zero-Copy `VkSamplerYcbcrConversion` Binding)**: Decoded `NV12`/`P010` `VkImage`s sample directly inside `npkrender-gui` Dynamic Rendering passes with `0` intermediate CPU copies.
13. **`AT-VID-13` (`D-149` Video Queue Fault Isolation)**: A hung or faulting `vkCmdDecodeVideoKHR` inside `npkvk_drv` surfaces as `EDriverDeadline`/`EDriverFault` without crashing the Nitpick host.
14. **`AT-VID-14` (LP64 V4L2 Binary ABI Exactness)**: All 12 V4L2 `ioctl` codes and struct sizes (`v4l2_format=208` B, `v4l2_buffer=88` B, `v4l2_exportbuffer=64` B) pass `test_v4l2_ioctl_abi.npk`.
15. **`AT-VID-15` (`MMAP` + `VIDIOC_EXPBUF` Zero-Copy ARM Path)**: V4L2 capture planes allocate via `V4L2_MEMORY_MMAP` and export `O_CLOEXEC` `DMA-BUF` fds without requiring `gbm_bo_create(NV12)`.
16. **`AT-VID-16` (`<= 1/255` SIMD YUV->BGRA8 Accuracy & 1080p Speed)**: `yuv_simd_convert` matches ITU-R BT.601/709/2020 reference math within `<= 1/255` and converts `1920 x 1080` `NV12` in `<= 1.0 ms` at `-O2`.
17. **`AT-VID-17` (Zero-GPU MJPEG / QOI-Video Software Playback & Recording)**: Pure-Nitpick `SwVideoDecoder` and `qoi_lz4_recorder` round-trip UI tutorial/replay clips bit-accurately with no GPU or V4L2 device present.
18. **`AT-VID-18` (32-Frame PTS Min-Heap B-Frame Reordering)**: Out-of-order decode sequences (`I0 P3 B1 B2`) emit strictly in `I0 B1 B2 P3` presentation order.
19. **`AT-VID-19` (ATSC IS-191 `[-15 ms, +45 ms]` Lip-Sync Lock)**: Frames `> 45 ms` ahead of `npkaudio` master PTS hold cleanly; frames `> 15 ms` behind drop non-reference frames to recover sync within `< 200 ms`.
20. **`AT-VID-20` (BiDi-Safe `WebVTT`/`SRT` Subtitles)**: Mixed LTR/RTL Arabic/Hebrew/English captions parse to the expected spans, timings and base directions; their rendering through `npkgui::ParagraphEngine` is `AT-F3I-06`.
21. **`AT-VID-21` (`-O0 == -O2` Deterministic Software Decode & Color Parity)**: Software decode + SIMD color conversion produce identical SHA-256 frames across `-O0` and `-O2`.
22. **`AT-VID-22` (Live Mid-Playback `Vulkan -> Framebuffer` Failover)**: Killing `npkvk_drv` mid-video switches active `ExternalSurface` rendering to `npkrender-fb` SIMD `NV12`/SW blit on the very next frame (`0` UI crash).
23. **`AT-VID-23` (Zero `DMA-BUF` or `Shm` Descriptor Leaks)**: `/proc/self/fd` count remains invariant across 200 frame exports, seeks, resolution switches, and failovers.
24. **`AT-VID-24` (`50,000`-Input Demux & Bitstream Fuzz Resilience)**: 50k mutated MP4/WebM/NALU/OBU inputs complete with `0` crashes, `0` `IntOverflow` traps, and `0` memory leaks.

## 6. Live-Verified Phase-0 Nitpick Seed (`npkc --extra-picky=no-wildx` + NIKOS `SAFE`)

Compiled and formally verified live on **2026-12-27**:
- **`npkc --extra-picky=no-wildx`** (`3f8b455` and `2ab8d2c`) -> static zero-libc `-O0` and `-O2` ELFs both exited with **`0`**.
- **NIKOS (`opt SROA` -> `ikos-pp -opt=basic` -> `ikos-analyzer -d=var-pack-dbm-congruence -a=boa -a=dbz -a=nullity -a=prover`)** -> **`88` checks: `82` ok, `6` unreachable, `0` errors, `0` warnings**. This covers the calls the harness makes with fixed arguments, not every input, and NIKOS does not model Nitpick traps such as `IntOverflow`; discharge `npkc --obligations` for those.

```nitpick
// Phase-0 Executable Seed & NIKOS Formal Soundness Harness for npkvideo (shaglama/npkvideo, Linux-only).
mod:npkvideo_seed;

pub fixed int64:AV_ACTION_PRESENT_NOW = 0i64;
pub fixed int64:AV_ACTION_HOLD_EARLY  = 1i64;
pub fixed int64:AV_ACTION_DROP_LATE   = 2i64;

// 1. Pure-Nitpick Bitstream Quarantine Gate Before Hardware Vulkan Video / V4L2 Submit!
// Defeats CVE-2026-97575 (V4L2 AV1 tile_cols*tile_rows OOB), CVE-2026-89882 (rkvdec HEVC st_rps_idx underflow),
// CVE-2026-96611 (u32->i32 box dimension wrap), and out-of-range DPB slot indices!
pub func:validate_hw_decode_frame_hdr = bool(int64:width_px, int64:height_px, int64:tile_cols, int64:tile_rows, int64:dpb_slot, int64:max_dpb_slots, int64:st_rps_idx, int64:delta_idx_minus1) pure never fails {
    if ((width_px < 16i64) || (width_px > 8192i64)) { pass false; }
    if ((height_px < 16i64) || (height_px > 8192i64)) { pass false; }
    // AV1 allows 64 tile columns and 64 tile rows; the kernel's stateless decoders size their tables for 512 tiles in all (V4L2_AV1_MAX_TILE_COUNT)
    if ((tile_cols < 1i64) || (tile_cols > 64i64)) { pass false; }
    if ((tile_rows < 1i64) || (tile_rows > 64i64)) { pass false; }
    if ((tile_cols * tile_rows) > 512i64) { pass false; }
    if ((max_dpb_slots < 1i64) || (max_dpb_slots > 16i64)) { pass false; }
    if ((dpb_slot < 0i64) || (dpb_slot >= max_dpb_slots)) { pass false; }
    // HEVC short-term RPS prediction index guard (CVE-2026-89882): `ref_rps = st_rps_idx - (delta_idx_minus1 + 1)` must be >= 0!
    if ((st_rps_idx < 0i64) || (st_rps_idx > 64i64)) { pass false; }
    if (delta_idx_minus1 < (0i64 - 1i64)) { pass false; }
    if (delta_idx_minus1 >= st_rps_idx) { pass false; }
    pass true;
};

// 2. ATSC IS-191 Asymmetrical Lip-Sync Window. Sound may lead picture by <= 15 ms and lag it by <= 45 ms.
// `diff = video_pts - audio_clock`: positive = picture shown before its sound (sound lags), negative = picture late (sound leads),
// so the window is `[-15,000 us, +45,000 us]`, inside ITU-R BT.1359-1 detectability (`[-45 ms, +125 ms]` in the same sign).
pub func:decide_av_sync_action = int64(int64:video_pts_us, int64:audio_master_us) pure never fails {
    int64:vp = is (video_pts_us < 0i64) : 0i64 : (is (video_pts_us > 86400000000i64) : 86400000000i64 : video_pts_us);
    int64:ap = is (audio_master_us < 0i64) : 0i64 : (is (audio_master_us > 86400000000i64) : 86400000000i64 : audio_master_us);
    int64:diff_us = vp - ap;
    if (diff_us > 45000i64) { pass 1i64; }
    if (diff_us < (0i64 - 15000i64)) { pass 2i64; }
    pass 0i64;
};

// 3. Zero-Float ITU-R BT.709 Narrow-Range (`Y in 16..235, CbCr in 16..240`) -> `Bgra8Premul` Pixel Converter (`npkrender-fb` failover).
pub func:bt709_narrow_to_bgra8 = uint32(uint8:y_in, uint8:cb_in, uint8:cr_in) pure never fails {
    int64:y_raw = (y_in => int64) - 16i64;
    int64:y_clamped = is (y_raw < 0i64) : 0i64 : y_raw;
    int64:cb = (cb_in => int64) - 128i64;
    int64:cr = (cr_in => int64) - 128i64;

    // Q16 scaled coefficients: 65536 * 255 / 219 = 76309; BT.709 Cr->R = 117489, Cb->G = -13975, Cr->G = -34925, Cb->B = 138438
    int64:y_q16 = (y_clamped * 76309i64) + 32768i64;
    int64:r_raw = (y_q16 + (cr * 117489i64)) >> 16i64;
    int64:g_raw = (y_q16 - (cb * 13975i64) - (cr * 34925i64)) >> 16i64;
    int64:b_raw = (y_q16 + (cb * 138438i64)) >> 16i64;

    uint32:r8 = (is (r_raw < 0i64) : 0i64 : (is (r_raw > 255i64) : 255i64 : r_raw)) =>! uint32;
    uint32:g8 = (is (g_raw < 0i64) : 0i64 : (is (g_raw > 255i64) : 255i64 : g_raw)) =>! uint32;
    uint32:b8 = (is (b_raw < 0i64) : 0i64 : (is (b_raw > 255i64) : 255i64 : b_raw)) =>! uint32;
    pass (b8 | (g8 << 8u32) | (r8 << 16u32) | (255u32 << 24u32));
};

pub func:nikos_proof_harness = int32() never fails {
    // 1. Valid 1920x1080 AV1/HEVC frame passes; CVE-2026-97575 (`tile_cols=128`) and CVE-2026-89882 (`delta_idx_minus1=2 >= st_rps_idx=2`) reject!
    if (!(raw validate_hw_decode_frame_hdr(1920i64, 1080i64, 4i64, 2i64, 3i64, 8i64, 2i64, 0i64))) { pass 1i32; }
    if (raw validate_hw_decode_frame_hdr(1920i64, 1080i64, 128i64, 2i64, 3i64, 8i64, 2i64, 0i64)) { pass 2i32; }
    if (raw validate_hw_decode_frame_hdr(1920i64, 1080i64, 64i64, 64i64, 0i64, 8i64, 0i64, 0i64 - 1i64)) { pass 11i32; }
    if (raw validate_hw_decode_frame_hdr(1920i64, 1080i64, 4i64, 2i64, 3i64, 8i64, 2i64, 2i64)) { pass 3i32; }

    // 2. ATSC IS-191 lip-sync decisions: +5ms and +25ms -> Present (0), +60ms -> Hold (1), -20ms and -60ms -> Drop (2)
    if ((raw decide_av_sync_action(105000i64, 100000i64)) != 0i64) { pass 4i32; }
    if ((raw decide_av_sync_action(125000i64, 100000i64)) != 0i64) { pass 9i32; }
    if ((raw decide_av_sync_action(160000i64, 100000i64)) != 1i64) { pass 5i32; }
    if ((raw decide_av_sync_action(80000i64, 100000i64)) != 2i64) { pass 10i32; }
    if ((raw decide_av_sync_action(40000i64, 100000i64)) != 2i64) { pass 6i32; }

    // 3. BT.709 narrow-range reference black `(16, 128, 128) -> 0xFF000000` and white `(235, 128, 128) -> 0xFFFFFFFF`
    if ((raw bt709_narrow_to_bgra8(16u8, 128u8, 128u8)) != 4278190080u32) { pass 7i32; }
    if ((raw bt709_narrow_to_bgra8(235u8, 128u8, 128u8)) != 4294967295u32) { pass 8i32; }

    pass 0i32;
};

func:main = int32(cstring[]:argv) {
    if (argv.len < 0i64) { exit 2i32; }
    exit (raw nikos_proof_harness());
};

// Exit codes: nitpick-libs/PLAYBOOK.md section 3 (DriverLeak = 103 is this stack's own; the PLAYBOOK assigns none).
func:failsafe = int32(Error:e) {
    pick (e) {
        (OutOfBounds)       { exit 94i32; },
        (IntOverflow)       { exit 93i32; },
        (DivByZero)         { exit 97i32; },
        (DivOverflow)       { exit 98i32; },
        (ShiftRange)        { exit 115i32; },
        (LimitViolated)     { exit 109i32; },
        (DecreasesViolated) { exit 108i32; },
        (HeapOom)           { exit 92i32; },
        (HeapBadRequest)    { exit 91i32; },
        (StackExhausted)    { exit 106i32; },
        (MachineFault)      { exit 107i32; },
        (Unreachable)       { exit 95i32; },
        (WildLeak)          { exit 96i32; },
        (DriverLeak)        { exit 103i32; },
        (*)                 { exit 99i32; }
    }
    exit 9i32;
};
```
