Model: Neon
Date: 2026-12-27
Project: `npkvideo` (Linux-Native Hardened MP4/Matroska Demuxer, Bitstream Quarantine, Vulkan Video / V4L2 `DMA-BUF` Hardware Decoder & `npkrender-gui` Zero-Copy Media Engine in Nitpick)
Target Repository: `https://github.com/shaglama/npkvideo` (initial commit `bcd6a8dc1051e47e1c308646ee800480338c0e6e`, `Apache-2.0`)
Platform Scope: **100% Linux-Focused** (Zero Windows/macOS shims; Khronos Vulkan Video for H.264, HEVC, AV1 and VP9; software decode for QOI-Stream and MJPEG only; Linux V4L2 M2M deferred)
Companion Repositories: `npkaudio` (`ee13f39`), `npkvulkan` (`8c9b515`), `npkrender-fb` (`c6fadab`), `npkrender-gui` (`c3dab1e`), `npkgui` (`80aed38`), `npkimg` (`91ed846`)
Mandate: `safety > correctness > performance > all else` (`100% --extra-picky=no-wildx`, zero `libavformat`/`libavcodec` C FFI, pure-Nitpick container & SPS/PPS/OBU/DPB quarantine before hardware submit, `D-149` `NPKDRV03` Vulkan Video isolation, ATSC IS-191 lip-sync, Z3/`npkprove` + NIKOS `SAFE`)

# `npkvideo` Master Architecture & Parallel Implementation Blueprint

## 1. Executive Mandate & Linux-Native Zero-Copy Architecture

**`shaglama/npkvideo`** (`NPKVideo -- Video library in Nitpick`, initial commit `bcd6a8dc1051e47e1c308646ee800480338c0e6e`) is Nitpick's **Linux-native, zero-`FFmpeg` video demuxing, decoding, and presentation library**. It demuxes every supported container in software, but it contains no software decoder for H.264, HEVC, AV1 or VP9: those play only through a hardware decode queue, and sections 1.1 to 1.3 say exactly what plays where.

Linking `libavformat` / `libavcodec` (`FFmpeg`) or `GStreamer` into a safety-critical Nitpick application violates **`D-149`** and imports millions of lines of C bit-parsers plagued by integer-overflow and OOB CVEs (`CVE-2026-96611`; section 2.2 lists the others and marks the ids that were not confirmed against a public record). Passing untrusted video headers straight to kernel V4L2 drivers has also produced kernel out-of-bounds CVEs in 2026 (**`CVE-2026-97575`** in Linux V4L2 AV1 tile controls and **`CVE-2026-89882`** in Linux `rkvdec` HEVC RPS prediction).

`npkvideo` eliminates both attack classes simultaneously via a **Three-Barrier Linux Architecture**:

1. **Barrier 1 — 100% Pure-Nitpick Demuxer & Bitstream/DPB Quarantine (`src/demux/*`, `src/bitstream/*`)**:
   - Untrusted **ISO-BMFF / MP4 (`ISO/IEC 14496-12`)** and **Matroska / WebM (`RFC 9559`, Oct 2024 + `EBML` `RFC 8794`)** containers are parsed 100% in `--extra-picky=no-wildx` Nitpick with checked 64-bit box/VINT arithmetic, with no value narrowed to a signed 32-bit integer.
   - Before **any** compressed slice or OBU crosses into hardware decode, Nitpick parses and validates H.264 (`SPS`/`PPS`), H.265/HEVC (`VPS`/`SPS`/`PPS` + short-term `st_ref_pic_set` delta bounds), and AV1 (`Sequence Header OBU` + `Frame Header` `tile_cols`/`tile_rows` <= `64 x 64` and `tile_cols * tile_rows <= 512`) and simulates the **Decoded Picture Buffer (`DPB`, `<= 16` reference slots for H.264/HEVC, `<= 8` for AV1/VP9)** state machine, so that a malformed reference index is refused before a kernel or GPU driver sees it.
   - Validation is not all the host does. A Vulkan Video decode queue decodes slices, not streams: for every picture the caller supplies the parsed parameter sets, the picture's own state (H.264 `frame_num`, picture order counts and reference marking; HEVC picture order count and the reference picture set lists; the whole AV1 or VP9 uncompressed frame header), the DPB slot of every reference, and the byte offset of every slice or tile. The host therefore parses slice and frame headers and runs each codec's reference-marking process itself (`WP-VID-31..34`). This is the largest part of the hardware path, a few thousand lines per codec; parameter-set validation alone cannot drive a decode queue.
2. **Barrier 2 — Decode Engine (Vulkan Video for the Interframe Codecs, Software for QOI-Stream and MJPEG)**:
   - **Tier 1 (`npkvulkan` Vulkan Video via `NPKDRV03`)**: Extends `npkvulkan`'s `D-149` out-of-process supervised driver (`npkvk_drv`) with bounded `VK_KHR_video_queue` + `VK_KHR_video_decode_queue` commands (`VK_KHR_video_decode_h264`, `VK_KHR_video_decode_h265`, `VK_KHR_video_decode_av1` released Feb 2024, and `VK_KHR_video_decode_vp9` released Jun 2025). Mesa RADV and ANV and the NVIDIA proprietary driver implement these on many devices, but support is per device, per codec, per profile and per build: some distributions build Mesa without H.264 and H.265 decode, and a device may have no decode queue. `npkvideo` reads what is supported from `VkVideoCaps` at open and assumes nothing. Decode runs in the renderer's own `npkvk_drv` process on the renderer's `VkDevice`. That is what makes presentation copy-free, and it means that every decoded picture and all decoder state exist only while that process lives. This is the only decoder for H.264, HEVC, AV1 and VP9.
   - **Tier 2 (Deferred — Direct Kernel V4L2 M2M `/dev/video*` `ioctl`)**: The design is a pure-`sys()` V4L2 M2M multiplanar pipeline using `V4L2_MEMORY_MMAP` + `VIDIOC_EXPBUF` (`0xC0405610`) -> `DMA-BUF` fd, which avoids the RK3588 Panfrost/Panthor `gbm_bo_create` `NV12` failure. It is not part of the first release, for three reasons. The toolchain pin is `x86_64` only, and stateful V4L2 decoders exist almost only on ARM systems-on-chip. Desktop Intel and AMD hardware exposes decode through VA-API and Vulkan Video, not V4L2. And handing an exported `DMA-BUF` to `npkvk_drv` needs host-to-driver descriptor passing, which `NPKDRV03` provides only for the one memfd sent at `INIT_REQ`. Section 2.1, `WP-VID-12`, `WP-VID-13` and `WP-VID-20` are kept as the plan for an ARM port.
   - **Tier 3 (Software — QOI-Stream and MJPEG Only)**: `SwVideoDecoder` decodes the stack's own lossless QOI-Stream recordings and MJPEG in pure Nitpick on a worker thread, into `CpuBgra8` frames that either renderer backend can show. It plays UI tutorials and failure replays with no GPU, and a GPU helper crash does not affect it. There is no software decoder for H.264, HEVC, AV1 or VP9 and none is planned for the first release: existing conforming decoders for any one of them are tens of thousands of lines of C before optimisation, and Nitpick has no inline assembly and no SIMD shuffle with which to make one fast (section 1.2).
3. **Barrier 3 — `npkrender-gui::ExternalSurface` Presentation & the `npkaudio` Clock**:
   - On `VulkanBackend`, decoded `NV12` (8-bit `4:2:0`) and `P010` (10-bit `4:2:0`) `VkImage`s bind directly to `npkrender-gui::ExternalSurface` (the `SceneCmd` in `PORT-RGUI-02`) through `VkSamplerYcbcrConversion`, or through the shader-matrix fallback of `WP-VK-32`, with BT.601 / BT.709 / BT.2020 matrices in narrow or full range. No pixel is copied.
   - On `FramebufferBackend`, only software-decoded streams are shown: `npkvideo` gives the surface a `CpuBgra8` frame already converted and already scaled to the destination size, and the backend blits it. Hardware-decoded pictures cannot be shown there in the first release, because `npkvulkan` has no command that reads a decode output image back into `Shm` (section 3.3).
   - Each frame carries its visible rectangle (a 1080-line H.264 stream is coded as 1088 lines and cropped), pixel aspect ratio, rotation and colour description (`VideoColorInfo`). The surface is drawn from those, not from the coded size.
   - Pacing follows the `npkaudio` stream clock when one is valid and a monotonic media clock otherwise (section 1.2). The ATSC IS-191 window `[-15 ms, +45 ms]` (`diff = video_pts - audio_clock`) is the acceptance bound on the result; it is not the scheduling rule.

### 1.1 Where Each Codec Is Decoded, and What Happens When the GPU Helper Dies

| Codec | Decoder | Renderer on `VulkanBackend` | Renderer on `FramebufferBackend` (no GPU, by policy, or after a fault) |
| :--- | :--- | :--- | :--- |
| QOI-Stream, MJPEG | Host process, worker thread | Shown (uploaded as `CpuBgra8`) | Shown |
| H.264, HEVC, AV1, VP9 | Decode queue inside `npkvk_drv` | Shown without a copy, if `VkVideoCaps` lists the codec, profile, bit depth and size | Not shown: `DecodeState.Unavailable`, `EVidNoDecoder`; the audio track still plays |

When `npkvk_drv` dies during playback (a crash, a hang past its deadline, or a lost device):

1. The renderer's supervisor reaps the process and draws the same frame with `FramebufferBackend` (`npkrender-gui` blueprint section 3.2). The UI does not stop, and nothing in `npkvideo` is needed for that.
2. A software stream is unaffected. The next call to `video_step_for_present` returns the next `CpuBgra8` frame, so playback continues on the next frame.
3. A hardware stream loses its decode session, its DPB and every decoded picture, because all of them were in the dead process. `VideoPlayer` learns of the death from a changed `backend_epoch` or from `EDriverFault` on a submit. It forgets every `VkYcbcrImage` handle it holds without sending a release for it, and enters `DecodeState.Suspended`. `video_step_for_present` then returns no frame and the `VideoView` widget shows its placeholder. Demuxing continues, audio packets keep flowing to `npkaudio`, and the clock keeps running, so sound is not interrupted.
4. Resume. When the renderer's cooldown probe has respawned the driver and switched back to `VulkanBackend` (a further epoch change), the player queries `VkVideoCaps` again, creates a new session, sends the parameter sets again, moves the video track back to the last sync sample at or before the current clock position, decodes forward from there without presenting, and returns to `DecodeState.Running` when a decoded picture reaches the clock. The delay is the renderer's cooldown, one session creation and the decode of at most one group of pictures.
5. No resume. If the renderer has locked itself to the framebuffer (`circuit_locked_fb`, after three faults), or the new device reports no decode support for the stream, the state becomes `DecodeState.Unavailable` and stays so for the session. Audio plays to the end.
6. Fault budget. A hostile stream that crashes the vendor decoder would otherwise spend the renderer's three-fault budget and lock the whole UI to the framebuffer. The player therefore resumes a given stream automatically only once. A second fault while the same stream is decoding, within `VideoLimits.refault_window_pictures` (`300`) pictures of the resume, sets `DecodeState.Blocked` (`EVidDecoderFaulted`), and that stream is not submitted again in this session.

At start-up the renderer draws its first frames on the framebuffer while the driver starts (`npkrender-gui` section 3.2, item 3). A hardware stream opened during that time waits in `DecodeState.Starting` until `VulkanBackend` is active, for at most `VideoLimits.decoder_start_deadline_ms` (`3000`), and then reports `Unavailable`. `decode_recovery.npk` (`WP-VID-35`) is this state machine as one pure function, so `AT-VID-22` can test all of it without a GPU.

### 1.2 Threads, Pacing and the Clock

- **Worker thread.** Reading the file, demuxing, header parsing and all software decoding run on one worker per player. Its body, `video_worker_thread`, is a `thread async func` that `npkvideo` exports and the application starts, for the reasons given in the `npkaudio` blueprint, section 1.1: a Nitpick thread cannot outlive the scope that starts it, borrows do not cross a spawn, and shared state is a `wild` block addressed by an `int64` and reached through `atomic_from_ptr` (`SeqCst` only). The UI thread never reads a file and never decodes. Decoding one 1080p MJPEG or QOI-Stream frame in scalar code takes several milliseconds, which a 120 Hz frame of `8.33 ms` cannot absorb. The worker's loop body is `video_worker_step`; tests call it directly, so headless CI is single-threaded and deterministic.
- **Queues.** Worker to UI thread: a queue of finished software frames (`VideoLimits.sw_queue_frames = 3` buffers from a fixed pool, each `dst_w * dst_h * 4` bytes) or, for a hardware stream, a queue of validated decode jobs (`VideoLimits.hw_queue_jobs = 8`: the picture's compressed bytes and its filled picture state). Worker to the audio feeder: a queue of audio packets (`VideoLimits.audio_queue_bytes = 4 MiB`). UI thread to worker: one command word (playing or paused, seek generation and target, stop). Every queue has one producer and one consumer. A frame or job carries the seek generation it was made under, and the consumer discards any that is stale.
- **Traps.** A trap ends the whole process (`D-063`), on the worker as anywhere else. Every parser therefore keeps the zero-trap rule of `AT-VID-24`: lengths and counts are range-checked before any arithmetic, and no value from the file reaches a shift, a division or an index unchecked.
- **Per frame on the UI thread.** `video_step_for_present(player, tick)` takes `VideoTick { mono_now_us, vblank_mono_us, refresh_us, audio_clock_us, audio_clock_valid }`. For a hardware stream the caller first moves decode jobs to the driver with `video_fill_decode_batch` and `video_on_decode_reply` (section 3.1), as many as the session has free DPB slots for. A decode command must return once it is queued on the GPU, with completion read from the timeline value in a later reply, so that the UI thread never waits for a decode. `video_step_for_present` then moves completed pictures through `PtsReorderHeap32` and chooses the frame to show.
- **Which frame.** Let `target` be the clock value at `vblank_mono_us`. The player shows the latest frame in presentation order with `pts_us <= target + refresh_us / 2` and releases every earlier one; if there is none newer than the frame on screen, that frame stays. This is the scheduling rule. `decide_av_sync_action` (the seed) classifies the result against the ATSC window for `AvSyncMetrics` and drives catch-up: while the newest decodable picture is `DROP_LATE`, the worker stops queueing pictures that no later picture references (H.264 `nal_ref_idc == 0`, HEVC sub-layer non-reference pictures, AV1 and VP9 frames with `refresh_frame_flags == 0`); when the player is more than `VideoLimits.resync_jump_us` (`500000`) late it jumps to the next sync sample at or after the clock.
- **Reorder depth.** The heap releases a picture when it holds more pictures than the stream's reorder depth: H.264 `max_num_reorder_frames` (or `max_dec_frame_buffering` when the VUI does not give it), HEVC `sps_max_num_reorder_pics`. AV1 and VP9 need none, because `show_frame` and `show_existing_frame` already give output order. Waiting for all `32` slots to fill would delay every stream by 32 pictures.
- **The clock.** With a valid audio clock (`PORT-AUD-12` `StreamClock`, read by the caller and passed in as a number, so `npkvideo` calls no `npkaudio` function), the audio position is the master. Without one, the player runs its own `MediaClock`, `pts = base_pts_us + (mono_now_us - base_mono_us)`, re-based on play, pause and seek. That is the case for a file with no audio track, for an audio codec `npkaudio` does not decode, for a failed audio open, and whenever `StreamClock.valid` is false. A muted stream still has a valid audio clock. On a change between the two clocks the media clock is re-based on the last value used, and a frame older than the one on screen is never shown, so the picture does not jump. When an audio track is being decoded, the player shows the first frame and holds it until the audio clock becomes valid or `500 ms` pass, so that playback does not start on one clock and step to the other. The playback rate is fixed at `1.0` in the first release.
- **SIMD.** Nitpick's `simd<T, N>` has elementwise arithmetic, comparisons and reductions but no shuffle, no select and no elementwise minimum or maximum, and its integer lanes trap on overflow. A YCbCr conversion needs a clamp per channel and byte interleaving, so the converter is written as plain integer loops with a clamp table, which LLVM may vectorise at `-O2`. The file keeps the name `yuv_simd_convert.npk` and its exported names because ports cite them.

### 1.3 First-Release Scope

- **In.** MP4 and fragmented MP4, Matroska and WebM. Through Vulkan Video: H.264 Constrained Baseline, Main and High; HEVC Main and Main 10; AV1 Main; VP9 profiles 0 and 2; all progressive, `4:2:0`, 8-bit or 10-bit. In software: QOI-Stream and MJPEG. Sidecar WebVTT and SRT files. Keyframe seek and exact seek. The QOI-Stream recorder.
- **Rejected at open with `EVidProfileUnsupported`.** H.264 with `frame_mbs_only_flag == 0` (interlaced, PAFF, MBAFF), with more than one slice group, or with a High 10 or higher profile; `4:2:2`, `4:4:4` and monochrome; more than 10 bits; HEVC range and screen-content extensions; AV1 with film grain on a device that does not report film-grain support; any stream larger than `VkVideoCaps` allows.
- **Deferred.** V4L2 (`WP-VID-12`, `WP-VID-13`, `WP-VID-20`, `AT-VID-14`, `AT-VID-15`). Showing hardware-decoded pictures on the framebuffer backend. HDR tone mapping: PQ and HLG streams decode and are flagged `is_hdr`, but only the matrix and range conversion is applied, so they look dim and desaturated. Subtitle tracks inside the container (Matroska `S_TEXT/*`, MP4 `tx3g` and `wvtt`). Playback rates other than `1.0`. Thumbnails of hardware streams.
- **Not planned.** Encrypted tracks (`encv`, `enca`, Matroska `ContentEncryption`), which are rejected with `EVidEncrypted`. Network protocols and DASH or HLS manifests: the byte source is a file or a pipe. AVI, MPEG-TS and Ogg containers. VP8, MPEG-2, VC-1 and Theora.
- **Patents.** AV1, VP9, QOI-Stream and MJPEG need no licensing decision. H.264 and HEVC pictures are decoded by the GPU vendor's hardware and driver; `npkvideo` contributes container and header parsing. Whether shipping those parsers needs a patent licence in a given market is a decision for the owner, and this plan does not settle it. The H.264 and HEVC code is confined to `h264_hevc_quarantine.npk`, `h264_slice_dpb.npk` and `hevc_slice_rps.npk` and to one row each in the player's codec table, so a build without them removes two rows and their imports.

## 2. Verified Linux V4L2 M2M `ioctl` ABI & Nine 2026 Video CVEs Defeated

### 2.1 LP64-Verified Linux V4L2 M2M `ioctl` Constants (`/usr/include/linux/videodev2.h`)

Verified directly via C `sizeof` compilation on x86_64 Linux LP64. This interface belongs to the deferred Tier 2 (section 1); the table is kept so that the ARM port starts from checked values:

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
| **`CVE-2026-97575`** *(Sep 2026, CVSS 7.8)* | Linux Kernel V4L2 Stateless AV1 (`v4l2-ctrls`) | `tile_cols` / `tile_rows` above `64` or a product above `V4L2_AV1_MAX_TILE_COUNT` (`512`) is not rejected, causing kernel OOB array access ([Red Hat](https://access.redhat.com/security/cve/CVE-2026-97575)). | `validate_hw_decode_frame_hdr` rejects `tile_cols > 64 \|\| tile_rows > 64`, and `validate_av1_seq_and_frame_obu` also rejects `tile_cols * tile_rows > 512`, in pure Nitpick before any V4L2 or Vulkan Video call. |
| **`CVE-2026-89882`** *(Sep 2026, CVSS 7.8)* | Linux Kernel `rkvdec` HEVC V4L2 driver | `st_rps_idx - (delta_idx_minus1 + 1)` underflows when `delta_idx_minus1 >= st_rps_idx` ([NVD](https://nvd.nist.gov/vuln/detail/CVE-2026-89882)). | Nitpick HEVC SPS/slice parser enforces `1 <= delta_idx_minus1 + 1 <= st_rps_idx` whenever inter-RPS prediction is used (`delta_idx_minus1 = -1` marks "not used") prior to driver submission. |
| **`CVE-2026-96611`** *(Sep 2026)* | `FFmpeg < 9.0` (`mov.c` `ispe`) | `uint32_t` MP4/HEIF width/height stored into signed `int32_t`, wrapping negative and bypassing buffer checks ([Safeguard](https://safeguard.sh/resources/blog/cve-2026-96611-ffmpeg-heif-ispe-integer-overflow)). | All container dimensions, box sizes, and sample counts stay in checked 64-bit `int64` (`16 <= w, h <= 8192`). |
| **`CVE-2026-40962`** & **`CVE-2026-125225`** (unverified ids) | `FFmpeg` (`mov.c` / `aac_adtstoasc`) | 32-bit subsample allocation overflow (`40962`) & `> 256 MiB` packet bit-length overflow (`125225`). | `VideoLimits.max_sample_bytes = 32 MiB`; all bit-reader lengths computed as `bytes * 8` in `int64`. |
| **`CVE-2026-30997`** & **`CVE-2026-52719`** (unverified ids) | `FFmpeg` AV1 / `GStreamer` VA-JPEG | Bitstream global-motion & segment-length OOB reads. | Bounds-checked `BitReader` returns typed `EVideoBitstreamTruncated` (`0` unchecked pointer increments). |
| **`CVE-2026-125224`** *(Nov 2026)* | `FFmpeg <= 9.0.2` (`vorbis_parser.c`, Vorbis extradata from Ogg or Matroska) | Invalid extradata re-parsed on every packet -> CPU DoS ([NVD](https://nvd.nist.gov/vuln/detail/CVE-2026-125224)). | Track extradata is parsed **once** at `Tracks`/`stsd` open; invalid extradata permanently marks track `TrackState.Rejected`. |
| **`CVE-2026-7933`** *(May 2026)* (unverified id) | Chromium `WebCodecs` | Out-of-bounds memory read via a crafted video file ([SentinelOne](https://www.sentinelone.com/vulnerability-database/cve-2026-7933/)). | Bounds-checked Nitpick parsers and frame views (an out-of-range index is a typed error, not a read) + `D-149` process boundary around `npkvk_drv`. |

The three rows marked "(unverified id)" could not be confirmed against a public record in this review. No design decision rests on them: the defences they are listed against (64-bit lengths, a bounds-checked bit reader, the process boundary) are required by the other rows and by `AT-VID-24`.

## 3. Repository Layout & Frozen 12-Port Contract (`PORT-VID-01..12`)

Aligning directly with `research/`, `roadmap/`, and `src/` in `shaglama/npkvideo` (`bcd6a8d`):

```
npkvideo/
├── LICENSE                                  # Existing Apache-2.0
├── README.md                                # Vulkan Video, V4L2 DMA-BUF, MP4/Matroska quarantine & A/V sync guide
├── nitpick.toml                             # Pure Nitpick (--extra-picky=no-wildx); integrates npkvulkan, npkrender-fb, npkrender-gui, npkimg, npkcompress; npkaudio for PORT-AUD-01 types only
├── research/
│   └── NPKVIDEO-MASTER-BLUEPRINT.md         # This master blueprint
├── roadmap/
│   └── MILESTONES.md                        # Track A..F parallel execution checklist & 2026 CVE regression log
├── scripts/
│   ├── build.sh                             # npkc --extra-picky=no-wildx + npkvk_drv video extension builder
│   ├── verify_seed.sh                       # Phase-0 seed -O0/-O2 parity + NIKOS SAFE gate
│   ├── fetch_media_fixtures.sh              # WP-VID-03: fetches the conformance streams of AT-VID-25/26 into a cache, each checked against a pinned SHA-256
│   └── run_headless_media_ci.sh             # Deterministic MP4/WebM demux, quarantine, BT.709 SIMD & A/V clock CI
├── src/
│   ├── contracts/
│   │   ├── media_types.npk                  # PORT-VID-01: VideoSessionId, TrackId, CodecKind (H264, Hevc, Av1, Vp9, QoiStream, Mjpeg), ColorMatrix (Bt601, Bt709, Bt2020), VideoColorInfo, DecodeState, VideoLimits, EVid*
│   │   └── frame_packet.npk                 # PORT-VID-02: DemuxPacket (track, pts_us, dts_us, duration_us, is_keyframe, slice_span), DecodedVideoFrame (DmaBufNv12 | VkYcbcrImage | CpuPlanarYuv | CpuBgra8; visible rect, aspect, rotation, colour), VideoTick
│   ├── demux/
│   │   ├── streaming_ring_source.npk        # ByteSource for a seekable file or a pipe: the worker thread's reads, a bounded window, and the DemuxNeed protocol
│   │   ├── isobmff_mp4.npk                  # PORT-VID-03: Hardened Sans-I/O MP4/fMP4 demuxer (size==1/0 rules, 1-based stbl checked math, signed ctts v1, elst, moof/traf/trun, avcC/hvcC/av1C)
│   │   └── matroska_webm.npk                # PORT-VID-04: Hardened RFC 9559 (Oct 2024) + RFC 8794 EBML demuxer (0x81..0xFE 1B IDs, Xiph/EBML/Fixed lacing, single-shot CodecPrivate guard)
│   ├── bitstream/
│   │   ├── h264_hevc_quarantine.npk         # PORT-VID-05: Exp-Golomb BitReader, H.264 SPS/PPS & HEVC VPS/SPS/PPS parser and validator (CVE-2026-89882 st_rps_idx guard), AVCC/HVCC -> Annex-B framer
│   │   ├── h264_slice_dpb.npk               # PORT-VID-05 (WP-VID-31): H.264 slice header, picture order count, frame_num gaps, reference marking, per-picture decode state
│   │   ├── hevc_slice_rps.npk               # PORT-VID-05 (WP-VID-32): HEVC slice segment header, picture order count, reference picture sets, per-picture decode state
│   │   ├── av1_obu_quarantine.npk           # PORT-VID-06: LEB128 OBU parser, Sequence/Frame Header validator (CVE-2026-97575 64x64 / 512-tile cap), & 8-slot/16-slot DPB reference simulator
│   │   ├── av1_frame_state.npk              # PORT-VID-06 (WP-VID-33): full AV1 uncompressed_header with per-slot saved state, tile offsets, show_existing_frame
│   │   └── vp9_frame_state.npk              # PORT-VID-06 (WP-VID-34): VP9 superframe index, uncompressed header, 8-slot reference state
│   ├── decode_hw/
│   │   ├── vulkan_video_packets.npk         # Packed NPKDRV03 video-decode wire commands (VKVID_CREATE_SESSION, VKVID_UPDATE_PARAMS, VKVID_DECODE_FRAME)
│   │   ├── vulkan_video_client.npk          # PORT-VID-07: NPKDRV03 batched VK_KHR_video_decode_queue encoder (queried bitstream offset/size alignment, nonCoherentAtomSize flush, DPB slot table, H264/HEVC/AV1/VP9)
│   │   └── linux_v4l2_m2m.npk               # PORT-VID-08 (deferred): Pure-sys() /dev/video* M2M decoder (LP64 ioctls, MMAP + VIDIOC_EXPBUF DMA-BUF zero-copy export, SOURCE_CHANGE event handler)
│   ├── color_sw/
│   │   ├── qoi_lz4_recorder.npk             # Lossless QOI-Stream (section 3.2) screen-capture encoder writing byte-reproducible Matroska .mkv
│   │   ├── yuv_simd_convert.npk             # PORT-VID-09: integer Q16 BT.601/BT.709/BT.2020 narrow & full-range NV12 / planar YUV / P010 -> Bgra8Premul converter and scaler (plain loops, section 1.2)
│   │   └── sw_intra_fallback.npk            # PORT-VID-10: Pure-Nitpick QOI-Stream and MJPEG (npkimg JPEG decoder) software decoder; the only decoder that needs no GPU
│   └── sync_api/
│       ├── subtitle_webvtt.npk              # WebVTT / SRT timed-text cue parser emitting plain styled spans (npkgui lays them out)
│       ├── dmabuf_cpu_mmap_fallback.npk     # (deferred with V4L2) DMA_BUF_IOCTL_SYNC read-only NV12 mapping routed through yuv_simd_convert
│       ├── decode_recovery.npk              # WP-VID-35: DecodeState machine for a lost, restarted or unavailable GPU helper (section 1.1)
│       ├── seek_keyframe_index.npk          # Keyframe index, seek generation, decoder flush & decode-only run to the target PTS
│       ├── av_clock_reorder.npk             # PORT-VID-11: Bounded 32-frame PTS reorder min-heap, MediaClock, vblank frame selection + ATSC IS-191 [-15ms, +45ms] classifier
│       └── video_player.npk                 # PORT-VID-12: VideoPlayer facade: worker thread body, per-frame step, audio packet queue, npkrender-gui::ExternalSurface binding
└── tests/
    ├── test_v4l2_ioctl_abi.npk              # (deferred) LP64 V4L2 struct sizes & ioctl codes + mocked fd M2M state machine
    ├── test_demux_bitstream_fuzz_50k.npk    # 50,000-case byte mutator over MP4, Matroska, H.264/HEVC SPS/RPS & AV1 OBUs
    ├── test_fd_dmabuf_leak_audit.npk        # /proc/self/fd and pool-memory invariance across open/close, seeks, resolution changes & helper losses
    ├── bench_1080p_4k_yuv_simd.npk          # 1080p / 4K conversion benchmark at -O2, relative to a copy of the destination buffer
    ├── test_nikos_video_proofs.sh           # SROA -> ikos-pp -> ikos-analyzer over the seed, AV1 quarantine & lip-sync controller
    ├── test_mp4_mkv_cve_corpus.npk          # CVE-2026-96611, CVE-2026-40962, CVE-2026-125224, size==0 nested atom bomb, & corrupt EBML lacing tests
    ├── test_dpb_rps_tile_quarantine.npk     # CVE-2026-97575 (128x128 AV1 tiles), CVE-2026-89882 (HEVC RPS underflow), & forged DPB slot 17 rejection proofs
    ├── test_h264_picture_state.npk          # WP-VID-31: per-picture state against reference-decoder traces (likewise test_hevc_, test_av1_ and test_vp9_picture_state.npk for WP-VID-32..34)
    ├── fixtures/picture_state/              # WP-VID-31..34: committed expected-state text files, one sub-directory per codec
    ├── test_vulkan_decode_md5.npk           # WP-VID-11: frame MD5 of conformance streams through a real decode queue (AT-VID-26)
    ├── test_decode_recovery.npk             # WP-VID-35: every DecodeState transition with a scripted decoder
    ├── test_bt709_bt2020_simd_parity.npk    # Verifies <= 1/255 channel accuracy of the Q16 converter against a committed table computed from the ITU-R equations
    └── test_av_sync_and_gpu_failover.npk    # 120-frame reorder, scripted-clock pacing, and helper loss during software and hardware playback
```

| Port ID | Module Path | Exported Contracts | Consumers |
| :--- | :--- | :--- | :--- |
| **`PORT-VID-01`** | `src/contracts/media_types.npk` | `VideoSessionId`, `TrackId`, `CodecKind`, `ColorMatrix`, `ColorRange`, `VideoColorInfo`, `DecodeState`, `VideoLimits`, `EVid*` | All `npkvideo` tracks & `npkgui` |
| **`PORT-VID-02`** | `src/contracts/frame_packet.npk` | `DemuxPacket`, `DemuxNeed`, `DecodedVideoFrame`, `DpbSlotState`, `VideoTick` | `PORT-VID-03..12`, the F3 bridge |
| **`PORT-VID-03`** | `src/demux/isobmff_mp4.npk` | `Mp4Demuxer`, `mp4_open_headers`, `mp4_next_packet`, `mp4_seek_keyframe` | `PORT-VID-12` |
| **`PORT-VID-04`** | `src/demux/matroska_webm.npk` | `MkvDemuxer`, `ebml_read_vint`, `mkv_open_headers`, `mkv_next_packet`, `mkv_seek_cluster` | `PORT-VID-12` |
| **`PORT-VID-05`** | `src/bitstream/h264_hevc_quarantine.npk`, `src/bitstream/h264_slice_dpb.npk`, `src/bitstream/hevc_slice_rps.npk` | `validate_h264_sps_pps`, `validate_hevc_vps_sps_pps_rps`, `reframe_avcc_hvcc_to_annexb`, `H264PictureState`, `h264_begin_picture`, `HevcPictureState`, `hevc_begin_picture` | `PORT-VID-07`, `PORT-VID-08`, `PORT-VID-12` |
| **`PORT-VID-06`** | `src/bitstream/av1_obu_quarantine.npk`, `src/bitstream/av1_frame_state.npk`, `src/bitstream/vp9_frame_state.npk` | `validate_av1_seq_and_frame_obu`, `validate_hw_decode_frame_hdr`, `DpbReferenceTracker`, `Av1FrameState`, `av1_begin_frame`, `Vp9FrameState`, `vp9_begin_frame` | `PORT-VID-07`, `PORT-VID-08`, `PORT-VID-12` |
| **`PORT-VID-07`** | `src/decode_hw/vulkan_video_client.npk` | `VkVideoDecoder` (`VK_KHR_video_decode_queue` over `npkvulkan` `NPKDRV03`) | `PORT-VID-12` |
| **`PORT-VID-08`** | `src/decode_hw/linux_v4l2_m2m.npk` | `V4l2M2mDecoder` (`MMAP` + `VIDIOC_EXPBUF` zero-copy `DMA-BUF` exporter). Deferred; the id is kept. | none in the first release |
| **`PORT-VID-09`** | `src/color_sw/yuv_simd_convert.npk` | `bt709_narrow_to_bgra8`, `convert_planar_yuv_scaled`, `scale_bgra8`, `convert_nv12_tile_simd`, `convert_p010_tile_simd` (`BT.601`/`709`/`2020`) | `PORT-VID-10`, `PORT-VID-12` (reaches `npkrender-fb` through `npkrender-gui::ExternalSurface`). The `NV12` and `P010` entry points have no playback caller until hardware pictures can be read back (section 3.3). |
| **`PORT-VID-10`** | `src/color_sw/sw_intra_fallback.npk`, `src/color_sw/qoi_lz4_recorder.npk` | `SwVideoDecoder` (`MJPEG` via `npkimg`, `QOI-Stream`), `qoi_stream_decode_frame`, `QoiStreamRecorder`, `qoi_recorder_open`, `qoi_recorder_push_frame`, `qoi_recorder_finish` | `PORT-VID-12`, headless CI, `npktest-ui` (`PORT-TUI-12`), `nitpick-ide` |
| **`PORT-VID-11`** | `src/sync_api/av_clock_reorder.npk` | `PtsReorderHeap32`, `MediaClock`, `select_frame_for_vblank`, `decide_av_sync_action`, `AvSyncMetrics` | `PORT-VID-12` |
| **`PORT-VID-12`** | `src/sync_api/video_player.npk` | `VideoPlayer`, `video_open`, `video_worker_thread`, `video_worker_step`, `video_step_for_present`, `video_bind_external_surface`, `video_set_playing`, `video_seek`, `video_status`, `video_audio_tracks`, `video_select_audio_track`, `video_next_audio_packet`, `video_close` | `npkrender-gui`, `npkgui::VideoView`, the F3 bridge (`PORT-F3I-02`, `PORT-F3I-03`) |

### 3.1 Signatures Other Repositories Code Against

Types are those of `PORT-VID-01` and `PORT-VID-02`. Audio track descriptions use `AudioTrackInfo` and `AudioCodecKind` from `npkaudio` `PORT-AUD-01`; `npkvideo` imports no `npkaudio` function.

| Port | Name | Takes | Gives |
| :--- | :--- | :--- | :--- |
| `PORT-VID-01` | `VideoColorInfo` | — | `matrix`, `range`, `primaries: int32`, `transfer: int32` (ITU-T H.273 code points), `is_hdr: bool` (transfer `16` PQ or `18` HLG) |
| `PORT-VID-01` | `DecodeState` | — | enum: `Starting`, `Running`, `Suspended`, `Unavailable`, `Blocked`, `Ended` |
| `PORT-VID-02` | `DecodedVideoFrame` | — | `pixels` (`VkYcbcrImage { handle, backend_epoch, timeline_value }` or `CpuBgra8 { bytes, stride }`; `DmaBufNv12` and `CpuPlanarYuv` are deferred or internal), `coded_w`, `coded_h`, `visible_x`, `visible_y`, `visible_w`, `visible_h`, `par_num`, `par_den`, `rotation_deg` (`0`, `90`, `180`, `270`), `color: VideoColorInfo`, `pts_us`, `duration_us`, `seek_gen` |
| `PORT-VID-02` | `VideoTick` | — | `mono_now_us`, `vblank_mono_us`, `refresh_us`, `audio_clock_us`, `audio_clock_valid` |
| `PORT-VID-02` | `DemuxNeed` | — | `offset: int64`, `min_len: int64`: the demuxer cannot continue until the source holds these bytes |
| `PORT-VID-12` | `video_open` | `VideoOpenParams { source_fd: int32, seekable: bool, dst_w: int32, dst_h: int32, limits: VideoLimits }` | `Result<VideoPlayer>`. Allocates the player, its queues and its shared block and reads nothing; the worker parses the headers. The caller owns `source_fd` and closes it after `video_close`. |
| `PORT-VID-12` | `video_shared_addr` | `VideoPlayer->` | `int64`, the argument of the worker |
| `PORT-VID-12` | `video_worker_thread` | `int64:shared_addr` | `thread async func`, `joins 2 s`; loops over `video_worker_step` with one bounded wait of at most `100 ms` per pass |
| `PORT-VID-12` | `video_worker_step` | `int64:shared_addr` | `int64`: `0` idle, `1` progressed, `2` stopped |
| `PORT-VID-12` | `video_bind_external_surface` | `VideoPlayer->`, `int64:ext_surface_id` | nothing; the id comes from the renderer (section 3.3 item 3) |
| `PORT-VID-10` | `qoi_recorder_open`, `qoi_recorder_push_frame`, `qoi_recorder_finish` | `int32:out_fd`, `w`, `h` / `QoiStreamRecorder->`, `fixed uint8[]:bgra`, `int64:pts_us` / `QoiStreamRecorder->` | `Result<QoiStreamRecorder>` / `Result<int64>` bytes written / `Result<int64>` total bytes, after writing `Cues` |
| `PORT-VID-12` | `video_on_backend` | `VideoPlayer->`, `BackendNotice { backend_epoch: int64, vulkan_active: bool, locked_to_fb: bool, caps: VkVideoCaps }` | nothing; drives `DecodeState` (section 1.1) |
| `PORT-VID-12` | `video_fill_decode_batch` | `VideoPlayer->`, `uint8[]:packets`, `uint8[]:slab`, `int64:slab_offset` | `BatchFill { packet_bytes, slab_bytes, jobs }`; writes `NPKDRV03` video packets and their bitstream bytes into buffers the caller lends |
| `PORT-VID-12` | `video_on_decode_reply` | `VideoPlayer->`, `fixed uint8[]:reply` | `Result<int64>` pictures completed; `EDriverFault` and `EDriverDeadline` are passed in as events by the caller |
| `PORT-VID-12` | `video_step_for_present` | `VideoPlayer->`, `VideoTick` | `PresentResult { has_frame, frame: DecodedVideoFrame, changed, state: DecodeState }` |
| `PORT-VID-12` | `video_set_playing`, `video_seek` | `VideoPlayer->`, `bool` / `int64:target_us`, `SeekMode` (`Keyframe`, `Exact`) | nothing; the worker acts on the next step, and `video_status().seek_gen` rises when the first frame of the new position is ready |
| `PORT-VID-12` | `video_status` | `VideoPlayer->` | `VideoStatus { open_state, error, duration_us, position_us, seek_gen, state: DecodeState, codec: CodecKind, visible_w, visible_h, color, metrics: AvSyncMetrics, dropped_frames }` |
| `PORT-VID-12` | `video_audio_tracks`, `video_select_audio_track` | `VideoPlayer->` / `int32:index` | the tracks as `AudioTrackInfo[]` (at most `8`) / nothing |
| `PORT-VID-12` | `video_next_audio_packet` | `VideoPlayer->`, `uint8[]:dst` | `AudioPacketOut { len, pts_us, duration_us, discard_end_frames, seek_gen, at_end }`; `len == 0` when the queue is empty. Called by the F3 audio feeder (`WP-F3I-02`), which passes `pts_us`, `discard_end_frames` and the bytes to `audio_stream_push_packet` and calls `audio_stream_flush` when `seek_gen` changes. |
| `PORT-VID-12` | `video_close` | `VideoPlayer->` | nothing; sets the stop flag, after which the worker returns within one bounded wait |

A frame per render pass therefore costs the caller, in order: `video_on_backend` if the renderer's epoch changed, `video_fill_decode_batch`, one dispatch, `video_on_decode_reply`, and `video_step_for_present`. For a software stream only the last call does anything.

### 3.2 The QOI-Stream Format and Who Owns the Recording

QOI-Stream is this repository's format. `WP-VID-15` owns the decoder, `WP-VID-23` owns the encoder and the Matroska writer, and no other repository defines a frame format for recordings. `npktest-ui`'s `.npkreplay` (`PORT-TUI-12`) is a bundle: it stores the `.mkv` written here, unchanged, beside its own test and report files.

One Matroska `SimpleBlock` holds one frame. The track's `CodecID` is `V_NPK/QOISTREAM/1`, which is private to this stack, so other players will not decode it. A frame is a 16-byte little-endian header followed by one LZ4 block (`npkcompress` `lz4_block_encode` and `lz4_block_decode`, `PORT-CMP-10`):

| Offset | Bytes | Field |
| :---: | :---: | :--- |
| `0` | `4` | Magic `"NQS1"` |
| `4` | `1` | Kind: `0` key frame, `1` delta frame, `2` repeat of the previous picture (both lengths are `0`) |
| `5` | `1` | `tile_log2`, always `6` (64-pixel tiles) |
| `6` | `2` | Reserved, `0` |
| `8` | `4` | `raw_len`: length of the payload after LZ4 decoding |
| `12` | `4` | `lz4_len`: length of the LZ4 block that follows |

A key frame's payload is one QOI v1.0 image (`npkimg` `PORT-IMG-05`, four channels, alpha `255`) of the whole frame. A delta frame's payload is a bitmap of `ceil(tiles / 8)` bytes (tiles in raster order, least significant bit first, set when the tile changed), followed by one QOI v1.0 image `64` pixels wide and `64 * changed_tiles` pixels high that stacks the changed tiles in raster order; an edge tile is padded by repeating its last column and row. QOI's worst case is five bytes per pixel plus a 14-byte header and an 8-byte end marker, so the decoder checks `raw_len <= 5 * pixels + bitmap_len + 22` (`pixels` is `w * h` for a key frame and `4096 * tiles` for a delta frame) and `lz4_len <= VideoLimits.max_sample_bytes` before it allocates or decodes, refuses a delta frame that arrives before any key frame, and refuses a QOI image whose size is not the one the header implies.

The recorder writes a key frame at least every `VideoLimits.qoi_key_interval` (`120`) frames and a `Cues` entry for each, so a scrub decodes at most `120` frames. Its Matroska output has fixed `MuxingApp` and `WritingApp` strings, no `DateUTC` and no `SegmentUID`, and frame timestamps come from the caller, so the same frames and timestamps give the same bytes on every run.

### 3.3 What This Plan Needs From Its Neighbours

None of these is frozen in the neighbouring plans as of this revision. Each is a precondition of the work package named.

1. A path for decode batches (`WP-VID-11`). The renderer owns the `Bridge` to `npkvk_drv`, which has one owner and serial `dispatch`, so `npkvideo` cannot dispatch. The owner of the Vulkan context (`npkvulkan` `PORT-VK-02`, reached through `npkrender-gui` `WP-RGUI-18` or the F3 bridge `WP-F3I-03`) must lend a packet buffer and a bitstream slab range, dispatch between frames, and return the reply. The decode command of `WP-VK-31` must return once the work is queued and report completion through the timeline value.
2. Per-profile capabilities (`WP-VID-11`). `VkVideoCaps` is described as one codec mask with one set of limits. Vulkan reports video capabilities per profile, so it must give, for each profile of section 1.3: supported or not, the largest coded extent and level, `maxDpbSlots`, `maxActiveReferencePictures`, the two bitstream alignments, whether DPB and output images coincide, and for AV1 whether film grain is supported.
3. The producer side of `ExternalSurface` (`WP-VID-19`). `PORT-RGUI-02` defines the scene command (`ext_surface_id`, `dst_bounds_q6`, `opaque`) but not how a producer creates an id, gives it the current frame (`VkYcbcrImage` or `CpuBgra8`), or says that there is none. The player also needs to read `backend_epoch`, the active backend, `circuit_locked_fb`, the predicted time of the next vblank and the refresh interval.
4. A plane readback (`AT-VID-26`, and the deferred framebuffer presentation). `AT-VK-26` checks decoded frames against published checksums, which needs the decode output planes in host memory, but `npkvulkan` lists a readback only for BGRA targets. The same command, kept as a real opcode, is what would let hardware-decoded pictures be shown on the framebuffer backend while a driver process is alive.
5. Picture parameters for `AT-VK-26`. `npkvulkan` is built before `npkvideo`, and only `WP-VID-31..34` produce the per-picture state a decode command needs. `AT-VK-26` must therefore run from recorded packet fixtures, or its stream-level part must be `AT-VID-26` here.
6. Abbreviated JPEG (`WP-VID-15`). MJPEG frames commonly omit `DHT` and rely on the standard Huffman tables of ITU-T T.81 Annex K. `npkimg` `PORT-IMG-09` must decode such a frame with caller-supplied default tables and into a caller-supplied buffer.

## 4. Parallel Zero-Collision Work-Package Breakdown (`35` WPs Across 6 Tracks)

After Phase 0 (`WP-VID-01..03`), **6 parallel worker seats (`Track A..F`)** execute concurrently with zero shared writable files. `WP-VID-31..35` were added after the first numbering and are listed last; `WP-VID-31..34` belong to Track B and `WP-VID-35` to Track F. A row that begins "Deferred" is not part of the first release (section 1.3) and its gates are not part of the sign-off:

| WP ID | Track | Exclusive Writable File Path(s) | Exact Deliverable & Technical Invariants | Depends On | Gate(s) |
| :--- | :---: | :--- | :--- | :--- | :--- |
| **`WP-VID-01`** | **Phase 0** | `nitpick.toml`, `src/contracts/media_types.npk` | Defines `CodecKind` (`H264`, `Hevc`, `Av1`, `Vp9`, `QoiStream`, `Mjpeg`), `ColorMatrix`, `ColorRange`, `VideoColorInfo`, `DecodeState`, the `EVid*` errors named in this document, and `VideoLimits` (`max_w = max_h = 8192`, `max_sample_bytes = 32 MiB`, `sw_queue_frames = 3`, `hw_queue_jobs = 8`, `audio_queue_bytes = 4 MiB`, `max_tracks = 16`, `max_box_depth = 16`, `max_ebml_depth = 16`, `resync_jump_us = 500000`, `refault_window_pictures = 300`, `decoder_start_deadline_ms = 3000`, `qoi_key_interval = 120`); zero `DEF-235` banned keywords. | — | `AT-VID-01` |
| **`WP-VID-02`** | **Phase 0** | `src/contracts/frame_packet.npk` | `DemuxPacket` (`track`, `int64` `pts_us`/`dts_us`/`duration_us`, `is_keyframe`, `slice_span`), `DemuxNeed`, `DecodedVideoFrame` with the fields of section 3.1 (`VkYcbcrImage`, `CpuBgra8`; `DmaBufNv12` and `CpuPlanarYuv` reserved), `VideoTick`, `DpbSlotState`. | `WP-VID-01` | `AT-VID-01` |
| **`WP-VID-03`** | **Phase 0** | `scripts/build.sh`, `scripts/verify_seed.sh`, `scripts/fetch_media_fixtures.sh` | Out-of-tree `--extra-picky=no-wildx` builder + Phase-0 `-O0 == -O2` static ELF & NIKOS `SAFE` verification runner. `fetch_media_fixtures.sh` downloads the public conformance streams used by `AT-VID-25` and `AT-VID-26` (ITU-T H.264.1 and H.265.1 suites, the AOM and libvpx test vectors) into a cache directory and checks each against a SHA-256 pinned in the script; the streams are not committed. | `WP-VID-02` | `AT-VID-02` |
| **`WP-VID-04`** | **Track A** *(MP4 & Matroska)* | `src/demux/isobmff_mp4.npk` | Sans-I/O ISO-BMFF/MP4 & fMP4 demuxer that returns a `DemuxNeed` when bytes are missing. Boxes: `size==1` 64-bit `largesize`, `size==0` top-level-only, depth at most `max_box_depth`, 1-based `stbl` arithmetic checked in 64 bits (`CVE-2026-96611` proof). Sample tables: `stts`, `ctts` v0 and signed v1, `stsc`, `stsz` and `stz2`, `stco` and `co64`, `stss` (absent means every sample is a sync sample); they are walked with cursors, not expanded into per-sample arrays, and a file whose `stts` total differs from the `stsz` count is rejected. Edit lists: an optional empty edit followed by one normal-rate edit is applied as a timestamp offset; anything else is rejected with `EVidEditList`. Fragments: `mvex`/`trex` defaults, `moof`/`traf`/`tfhd` (all flag combinations, `default-base-is-moof`), `tfdt`, `trun` with signed composition offsets, `sidx` and `mfra`/`tfra` for seeking. A `moov` after `mdat` needs a seekable source (`EVidNeedsSeekableSource` on a pipe). Video entries `avc1`/`avc3`, `hvc1`/`hev1`, `av01`, `vp09`, `jpeg` with `avcC`/`hvcC`/`av1C`/`vpcC`; for `avc3`/`hev1` the parameter sets are taken from the samples. Per-entry `colr` (`nclx`), `pasp`, `clap`, and the `tkhd` matrix for rotations of `0`, `90`, `180` and `270` degrees. Audio entries `mp4a` (`esds`), `Opus` (`dOps`), `fLaC` (`dfLa`), `ipcm`/`sowt`/`twos`, reported as `AudioTrackInfo`. `encv` and `enca` are rejected with `EVidEncrypted`. | `WP-VID-02` | `AT-VID-03`, `AT-VID-04` |
| **`WP-VID-05`** | **Track A** *(MP4 & Matroska)* | `src/demux/matroska_webm.npk` | Sans-I/O RFC 9559 (Oct 2024) + RFC 8794 EBML demuxer that returns a `DemuxNeed` when bytes are missing: `0x81..0xFE` 1-byte IDs (`0x80` and `0xFF` are invalid), `EBMLMaxIDLength <= 4`, `EBMLMaxSizeLength <= 8`, `DocType` `matroska` or `webm`, nesting at most `max_ebml_depth`, unknown-size `Segment` and `Cluster` (ended by the next element that cannot be their child), `Void` and `CRC-32` skipped. `Cluster` + `i16` `SimpleBlock` and `BlockGroup` (`BlockDuration`, `ReferenceBlock` absent means keyframe, `DiscardPadding`) with `TimestampScale` math in 64 bits; Xiph/EBML/Fixed lacing bounds checks. Tracks: `DefaultDuration`, `CodecDelay`, `SeekPreRoll`, `Video` (`PixelWidth`/`Height`, crop, `DisplayWidth`/`Height`, `Colour` with matrix, range, transfer, primaries), `Audio`; `ContentCompression` by header stripping is applied, any other `ContentEncoding` and all `ContentEncryption` are rejected. Codec ids `V_MPEG4/ISO/AVC`, `V_MPEGH/ISO/HEVC`, `V_AV1`, `V_VP9`, `V_MJPEG`, `V_NPK/QOISTREAM/1`, `A_OPUS`, `A_FLAC`, `A_PCM/INT/LIT`, `A_PCM/FLOAT/IEEE`, `A_AAC`. Seeking uses `SeekHead` and `Cues`; a file without `Cues` is seeked by bisection on `Cluster` ids with re-synchronisation. `CodecPrivate` is validated once and cached (`CVE-2026-125224` proof). | `WP-VID-02` | `AT-VID-05`, `AT-VID-06` |
| **`WP-VID-06`** | **Track A** *(MP4 & Matroska)* | `tests/test_mp4_mkv_cve_corpus.npk` | Hostile container corpus testing nested `size==0` infinite-loop boxes, `u32 > INT32_MAX` `ispe`/`tkhd` dimensions, negative `EBML` lace deltas, and invalid `CodecPrivate` streams. | `WP-VID-04`, `WP-VID-05` | `AT-VID-03..06` |
| **`WP-VID-07`** | **Track B** *(Bitstream Quarantine)* | `src/bitstream/h264_hevc_quarantine.npk` | Bounds-checked RBSP emulation-prevention (`0x000003`) stripper + Exp-Golomb reader; H.264 SPS/PPS (`max_num_ref_frames <= 16`) & HEVC VPS/SPS/PPS (`st_ref_pic_set` `CVE-2026-89882` underflow check) + length-prefixed AVCC/HVCC -> Annex-B rewriter. The parsers do not only validate: they keep every field the session-parameter packets of `WP-VK-31` carry, which is the whole SPS and PPS including scaling lists, the VUI (colour description, timing, `max_num_reorder_frames`, `max_dec_frame_buffering`; HRD parameters are parsed to be skipped), frame cropping, HEVC `profile_tier_level`, sub-layer ordering, long-term reference pictures in the SPS, and PPS tile columns and rows. Profiles outside section 1.3 are rejected here. About `2,500` lines. | `WP-VID-02` | `AT-VID-07`, `AT-VID-08` |
| **`WP-VID-08`** | **Track B** *(Bitstream Quarantine)* | `src/bitstream/av1_obu_quarantine.npk` | LEB128 OBU parser for the low-overhead format (temporal delimiter, sequence header, frame header, frame, tile group, metadata and padding OBUs; tile list OBUs and `large_scale_tile` are rejected; operating point `0` only), full `sequence_header_obu` including `color_config`, `av1C` <-> `OBU_SEQUENCE_HEADER` consistency check, `tile_cols`/`tile_rows <= 64` and `tile_cols * tile_rows <= 512` validator (`CVE-2026-97575` proof), and deterministic 8-slot/16-slot `DpbReferenceTracker` state machine, which `WP-VID-31..34` use for slot bookkeeping. | `WP-VID-02` | `AT-VID-09`, `AT-VID-10` |
| **`WP-VID-09`** | **Track B** *(Bitstream Quarantine)* | `tests/test_dpb_rps_tile_quarantine.npk` | Proves 100% pure-Nitpick interception of `128`-col AV1 tile bombs, underflowing HEVC RPS deltas, unallocated DPB reference slot references, and `> 8192 px` mid-stream SPS switches. | `WP-VID-07`, `WP-VID-08` | `AT-VID-07..10` |
| **`WP-VID-10`** | **Track C** *(Vulkan Video)* | `src/decode_hw/vulkan_video_packets.npk` | Packed `NPKDRV03` video-decode wire commands (`VKVID_CREATE_SESSION`, `VKVID_UPDATE_PARAMS`, `VKVID_DECODE_FRAME`) enforcing the queried `minBitstreamBufferOffsetAlignment` / `minBitstreamBufferSizeAlignment` & `nonCoherentAtomSize` flush alignment in `Shm`. The opcodes, `VkVideoCaps` and the `npkvk_drv` side are `npkvulkan` `WP-VK-31`; this module only fills the packets. `WP-VID-11` also needs `WP-VK-32` (YCbCr sampler). | `WP-VID-02` | `AT-VID-11` |
| **`WP-VID-11`** | **Track C** *(Vulkan Video)* | `src/decode_hw/vulkan_video_client.npk`, `tests/test_vulkan_decode_md5.npk` | `VkVideoDecoder`, a sans-I/O client of `VK_KHR_video_decode_queue` (`H.264`, `H.265`, `AV1`, `VP9`): `vkvid_fill_batch` turns decode jobs into `NPKDRV03` packets and bitstream bytes in buffers the caller lends, and `vkvid_on_reply` consumes the driver's reply (section 3.3 item 1). It chooses the profile from per-profile `VkVideoCaps`, creates and re-creates sessions (on a parameter-set change, a new coded size, or a new driver process), keeps the DPB slot table, and binds output pictures through `VkSamplerYcbcrConversion` (`BT.601`/`709`/`2020`) into `npkrender-gui` with timeline-semaphore synchronisation. Sessions need one DPB slot beyond the reference slots for the picture being decoded (`17` for H.264/HEVC, `9` for AV1/VP9, within `maxDpbSlots`); the quarantine validators take the reference-slot count. An output picture stays allocated until the player releases it, so the output pool holds the reorder depth plus the pictures queued for display plus one; a 4K 10-bit stream with `16` references holds about `0.5 GiB` of GPU memory, and a session that the device cannot allocate fails with `EVidNoDecoder`, not a fault. Cannot start before section 3.3 items 1 and 2 are frozen. | `WP-VID-07`, `WP-VID-08`, `WP-VID-10`, `WP-VID-31..34` | `AT-VID-12`, `AT-VID-13`, `AT-VID-26` |
| **`WP-VID-12`** | **Track D** *(Linux V4L2 M2M)* | `src/decode_hw/linux_v4l2_m2m.npk` | Deferred with Tier 2 (section 1.3). Pure-`sys()` `/dev/video*` multiplanar M2M backend: LP64-verified `QUERYCAP`, `S_FMT`, `REQBUFS(MMAP)`, **`VIDIOC_EXPBUF` (`0xC0405610`)** `DMA-BUF` plane exporter, `epoll` non-blocking `QBUF`/`DQBUF`, `VIDIOC_DECODER_CMD` EOS drain, and `V4L2_EVENT_SOURCE_CHANGE` dynamic reallocation. | `WP-VID-07`, `WP-VID-08` | `AT-VID-14`, `AT-VID-15` |
| **`WP-VID-13`** | **Track D** *(Linux V4L2 M2M)* | `tests/test_v4l2_ioctl_abi.npk` | Deferred with `WP-VID-12`. LP64 struct size & hex `ioctl` assertion suite (`v4l2_capability=104` B, `v4l2_format=208` B, `v4l2_buffer=88` B, `v4l2_exportbuffer=64` B, `v4l2_decoder_cmd=72` B, `v4l2_event=136` B) + mocked fd M2M state-machine test. | `WP-VID-12` | `AT-VID-14` |
| **`WP-VID-14`** | **Track E** *(SIMD Color & SW)* | `src/color_sw/yuv_simd_convert.npk` | Zero-float `Q16` converter to `Bgra8Premul`, written as plain integer loops with a clamp table (section 1.2), for BT.601, BT.709 and BT.2020 in narrow and full range with bilinear chroma upsampling. `convert_planar_yuv_scaled` converts `4:2:0`, `4:2:2` and `4:4:4` planar input and scales to the destination size in one pass (bilinear; a box filter when reducing by more than two), and `scale_bgra8` does the same for QOI-Stream frames; both honour the visible rectangle and rotation. The `NV12` and 10-bit `P010` entry points are written and tested but have no playback caller in the first release. | `WP-VID-02` | `AT-VID-16` |
| **`WP-VID-15`** | **Track E** *(SIMD Color & SW)* | `src/color_sw/sw_intra_fallback.npk` | Pure-Nitpick software decoder for QOI-Stream (the format of section 3.2, on `npkimg` QOI and `npkcompress` LZ4 blocks) and MJPEG (`npkimg` `PORT-IMG-09`; baseline frames, with the standard Huffman tables when a frame carries none, section 3.3 item 6). It runs on the worker thread and writes `CpuBgra8` frames at the destination size into the fixed pool. These two are the only codecs that play without a GPU. | `WP-VID-02`, `WP-VID-14` | `AT-VID-17` |
| **`WP-VID-16`** | **Track E** *(SIMD Color & SW)* | `tests/test_bt709_bt2020_simd_parity.npk` | Proves `<= 1/255` accuracy of `yuv_simd_convert` against an exact integer-rational evaluation of the ITU-R equations (coefficients as fractions, round half up) over all `2^24` 8-bit `(Y, Cb, Cr)` triples and a `1/64` sample of the 10-bit space, plus colour bars and a chroma ramp through the scaler. The accuracy of the Vulkan sampler is `AT-VK-25`. | `WP-VID-14`, `WP-VID-15` | `AT-VID-16`, `AT-VID-17` |
| **`WP-VID-17`** | **Track F** *(A/V Sync & Heap)* | `src/sync_api/av_clock_reorder.npk` | Bounded 32-slot `PtsReorderHeap32` that releases a picture when it holds more than the stream's reorder depth; `MediaClock` (monotonic, re-based on play, pause, seek and on a change of master); `select_frame_for_vblank`, the scheduling rule of section 1.2; and `decide_av_sync_action`, the ATSC IS-191 `[-15 ms, +45 ms]` classifier that feeds `AvSyncMetrics` and the catch-up decisions. The master is the audio clock when the caller reports it valid and the media clock otherwise; a muted stream still has a valid audio clock. | `WP-VID-02` | `AT-VID-18`, `AT-VID-19` |
| **`WP-VID-18`** | **Track F** *(A/V Sync & Heap)* | `src/sync_api/subtitle_webvtt.npk` | Pure-Nitpick `WebVTT` / `SRT` timed-text cue parser for sidecar files, emitting its own styled-span records (text, style, cue timing, base direction). Subtitle tracks inside a container are deferred (section 1.3). `npkvideo` does not import `npkgui`, which is built after it: `WP-F3I-04` feeds the spans to `npkgui::ParagraphEngine`, which does the UAX #9 layout. | `WP-VID-01` | `AT-VID-20` |
| **`WP-VID-19`** | **Integration** | `src/sync_api/video_player.npk` | Top-level `VideoPlayer` with the signatures of section 3.1: `video_worker_step` runs `ByteSource -> (Mp4Demuxer \| MkvDemuxer) -> quarantine and picture state -> decode job or SwVideoDecoder` and fills the frame, job and audio-packet queues; the UI-thread calls run `VkVideoDecoder -> PtsReorderHeap32 -> select_frame_for_vblank -> npkrender-gui::ExternalSurface`. It executes the actions of `decode_recovery.npk`, holds the codec table of section 1.3, and reports through `video_status`. A parameter-set or size change in mid-stream ends the session and starts a new one at the next sync sample. Needs section 3.3 item 3. | `WP-VID-04..11`, `WP-VID-14..18`, `WP-VID-22`, `WP-VID-24`, `WP-VID-31..35` | `AT-VID-21`, `AT-VID-22` |
| **`WP-VID-20`** | **Integration** | `src/sync_api/dmabuf_cpu_mmap_fallback.npk` | Deferred with Tier 2 (section 1.3): it applies only to `DMA-BUF`s the host owns, which only the V4L2 path produces. Live failover adapter: when `npkvk_drv` faults during active hardware V4L2 or CPU-mappable `DMA-BUF` playback, `DMA_BUF_IOCTL_SYNC` (`0x40086200`) maps the `NV12` `DMA-BUF` read-only and routes it through `yuv_simd_convert` onto `npkrender-fb`. | `WP-VID-12`, `WP-VID-14`, `WP-VID-19` | `AT-VID-15` |
| **`WP-VID-21`** | **Integration** | `tests/test_av_sync_and_gpu_failover.npk`, `scripts/run_headless_media_ci.sh` | End-to-end playback test under a scripted clock, with no thread: demuxes MP4 + WebM fixtures, verifies monotonic output order, verifies late-frame drop recovery, and reports helper loss at frame 45. For a QOI-Stream and an MJPEG stream it asserts that frame 46 is presented on the next step. For a hardware stream, driven by a scripted decoder on every runner and by a real `SIGKILL` of `npkvk_drv` where a decode queue exists, it asserts the sequence of section 1.1. `run_headless_media_ci.sh` prints one `PASS`, `FAIL` or `SKIP <gate>: <reason>` line per gate. | `WP-VID-19`, `WP-VID-35` | `AT-VID-18..23` |
| **`WP-VID-22`** | **Polish & Proof** | `src/demux/streaming_ring_source.npk` | `ByteSource`: the worker thread's reads (`pread64` on a seekable descriptor, `read` on a pipe) into a bounded window of at most `8 MiB`, serving the demuxers' `DemuxNeed` requests. A request outside the window repositions it on a seekable source and fails with `EVidNeedsSeekableSource` on a pipe. Short reads, `EINTR` and `EAGAIN` are handled; end of file and a read error are distinct results. MP4 reads each track through its own sample table, so on a seekable source the distance between a video sample and its audio does not matter; on a pipe and in Matroska, packets arrive in file order, and if one queue fills while the other is empty playback ends with `EVidInterleaveTooWide`. | `WP-VID-04`, `WP-VID-05` | `AT-VID-04` |
| **`WP-VID-23`** | **Polish & Proof** | `src/color_sw/qoi_lz4_recorder.npk` | `QoiStreamRecorder`: the encoder for the format of section 3.2 and its Matroska writer (key-frame interval, `Cues`, byte-reproducible output), so `nitpick-ide` / `npktest-ui` can record failure replays. Tile change detection compares against the previous frame; an unchanged frame is written as kind `2`. `npkvideo` owns this format; `.npkreplay` embeds the `.mkv` unchanged. | `WP-VID-05`, `WP-VID-15` | `AT-VID-17` |
| **`WP-VID-24`** | **Polish & Proof** | `src/sync_api/seek_keyframe_index.npk` | Seek planner over the demuxers' indexes (`stss`, `sidx`/`tfra`, `Cues`, or bisection): `Keyframe` mode goes to the last sync sample at or before the target; `Exact` mode then decodes forward without presenting until the frame whose interval contains the target. Each seek raises the seek generation, flushes decoder state and `PtsReorderHeap32`, and positions the audio track at the last packet at or before the target minus the track's pre-roll (`SeekPreRoll`, `80 ms` for Opus). After a seek into an HEVC stream at a CRA picture the RASL pictures are skipped; an AV1 or VP9 seek lands on a shown key frame. | `WP-VID-04`, `WP-VID-05`, `WP-VID-17` | `AT-VID-27` |
| **`WP-VID-25`** | **Polish & Proof** | `tests/test_demux_bitstream_fuzz_50k.npk` | `50,000`-case deterministic byte mutator over MP4 `moov`/`moof`, Matroska `Cluster` lacing, H.264/HEVC parameter sets and slice headers, AV1 OBUs and frame headers, VP9 frame headers, and QOI-Stream frames (`0` traps, `0` OOB, `0` leaks). | `WP-VID-06`, `WP-VID-09`, `WP-VID-15`, `WP-VID-31..34` | `AT-VID-24` |
| **`WP-VID-26`** | **Polish & Proof** | `tests/test_fd_dmabuf_leak_audit.npk` | Verifies that the `/proc/self/fd` count and the frame-pool and queue memory are unchanged across 200 open/close cycles, 20 seeks, 20 mid-stream resolution changes, and 3 helper losses with resume. | `WP-VID-21` | `AT-VID-23` |
| **`WP-VID-27`** | **Polish & Proof** | `tests/bench_1080p_4k_yuv_simd.npk` | Benchmarks `1920 x 1080` and `3840 x 2160` planar `4:2:0` -> `Bgra8Premul` conversion and QOI-Stream frame decode at `-O2`, each as a ratio to a `mcpy` of the destination buffer measured in the same run (median of 31), and prints the ratios. It asserts the ratio of `AT-VID-16` and no absolute time. | `WP-VID-14`, `WP-VID-15` | `AT-VID-16` |
| **`WP-VID-28`** | **Polish & Proof** | `tests/test_nikos_video_proofs.sh` | Runs `SROA -> ikos-pp -> ikos-analyzer` across `npkvideo_seed.npk`, `av1_obu_quarantine.npk`, and `av_clock_reorder.npk` (`0` unsafe, `0` warnings). | `WP-VID-08`, `WP-VID-17` | `AT-VID-02` |
| **`WP-VID-29`** | **Polish & Proof** | `roadmap/MILESTONES.md` | Complete 35-WP, 12-Port, 27-Gate signoff, CVE defense ledger, the benchmark ratios, and for `AT-VID-12` and `AT-VID-26` the device name and driver version of each recorded pass. A gate that was skipped is listed as not run. | `WP-VID-21..28`, `WP-VID-35` | `AT-VID-01..13`, `AT-VID-16..27` |
| **`WP-VID-30`** | **Polish & Proof** | `README.md` | Complete Linux video developer manual covering MP4/WebM quarantine, which codecs play where (section 1.1), Mesa RADV/ANV and NVIDIA Vulkan Video setup including distributions that build Mesa without H.264 and H.265, and `npkgui` `VideoView` embedding. | `WP-VID-29` | `AT-VID-24` |
| **`WP-VID-31`** | **Track B** *(Bitstream Quarantine)* | `src/bitstream/h264_slice_dpb.npk`, `tests/test_h264_picture_state.npk`, `tests/fixtures/picture_state/h264/` | H.264 per-picture state for a decode queue (`H264PictureState`, `h264_begin_picture`): access-unit and first-slice detection, the slice header through `dec_ref_pic_marking` (which requires parsing `ref_pic_list_modification` and `pred_weight_table` to reach it), picture order count types `0`, `1` and `2`, `frame_num` gaps, sliding-window marking and memory-management operations `1..6` including long-term pictures, IDR handling, the reference list with each picture's `FrameNum`, picture order counts and long-term flag mapped to DPB slots, the slice offsets, and the stream's reorder depth. A picture that refers to a missing reference is dropped up to the next IDR. About `2,000` lines. | `WP-VID-07`, `WP-VID-08` | `AT-VID-25` |
| **`WP-VID-32`** | **Track B** *(Bitstream Quarantine)* | `src/bitstream/hevc_slice_rps.npk`, `tests/test_hevc_picture_state.npk`, `tests/fixtures/picture_state/hevc/` | HEVC per-picture state (`HevcPictureState`, `hevc_begin_picture`): the slice segment header through the long-term reference fields, picture order count derivation, the short-term set coded in the slice with its bit count (`NumBitsForSTRefPicSetInSlice`) and `NumDeltaPocsOfRefRpsIdx`, the five reference picture set lists mapped to DPB slots, marking of pictures that left the set, IRAP handling with RASL pictures skipped after a CRA or BLA start, slice segment offsets, and the reorder depth from `sps_max_num_reorder_pics`. A picture whose set names a missing reference is dropped up to the next IRAP. About `2,000` lines. | `WP-VID-07`, `WP-VID-08` | `AT-VID-25` |
| **`WP-VID-33`** | **Track B** *(Bitstream Quarantine)* | `src/bitstream/av1_frame_state.npk`, `tests/test_av1_frame_state.npk`, `tests/fixtures/picture_state/av1/` | AV1 per-frame state (`Av1FrameState`, `av1_begin_frame`): the whole `uncompressed_header` (frame size with references and superres, `frame_refs_short_signaling`, tile info, quantisation, segmentation, delta, loop filter, CDEF, loop restoration, transform mode, skip mode, global motion, film grain), with the state each of the `8` reference slots saves and a later frame loads through `primary_ref_frame` (order hints, loop-filter deltas, segmentation, global motion, film grain), `show_existing_frame` including the key-frame refresh, and the offset and size of every tile from the tile group OBUs. About `3,000` lines. | `WP-VID-08` | `AT-VID-25` |
| **`WP-VID-34`** | **Track B** *(Bitstream Quarantine)* | `src/bitstream/vp9_frame_state.npk`, `tests/test_vp9_frame_state.npk`, `tests/fixtures/picture_state/vp9/` | VP9 per-frame state (`Vp9FrameState`, `vp9_begin_frame`): the superframe index with hidden frames, the `uncompressed_header` (profile, colour configuration, frame size with references, intra-only, refresh flags, reference indices and sign bias, loop filter and segmentation with their persistence, quantisation, tile info, compressed-header size), the `8` reference slots with their sizes and the reference scaling limits, and the `vpcC` consistency check. Without this package nothing in the plan could feed the VP9 decode queue that `WP-VID-11` and `WP-VK-31` name. About `1,200` lines. | `WP-VID-08` | `AT-VID-25` |
| **`WP-VID-35`** | **Track F** *(A/V Sync & Heap)* | `src/sync_api/decode_recovery.npk`, `tests/test_decode_recovery.npk` | `decode_recovery_step(state, event) -> (state, action)`, the pure state machine of section 1.1. Events: backend became Vulkan with or without support for the stream, backend lost, backend locked to the framebuffer, submit fault, session created or refused, a picture reached the clock, start deadline, end of stream. Actions: forget handles, create session, seek to the sync sample at the clock, report unavailable, report blocked. The test drives every transition with a scripted decoder and no GPU. | `WP-VID-02` | `AT-VID-22` |

## 5. Machine-Checkable Acceptance Gates (`AT-VID-01..27`)

Every gate is run by `scripts/run_headless_media_ci.sh`, which prints one `PASS`, `FAIL` or `SKIP <gate>: <reason>` line per gate. A gate that needs hardware the runner lacks is skipped with its reason and recorded as not run; it never counts as passed. Timing gates compare against a baseline measured in the same run on the same machine, because the stack names no reference hardware. `AT-VID-14` and `AT-VID-15` belong to the deferred Tier 2 and are not part of the first-release sign-off.

1. **`AT-VID-01` (`Apache-2.0` `LICENSE`, Zero-Wildx & Keyword Hygiene)**: `LICENSE` is present at repo root, and 100% of `src/**/*.npk` compiles under `npkc --extra-picky=no-wildx` with `0` `DEF-235` banned keywords and `0` `FFmpeg` links.
2. **`AT-VID-02` (NIKOS Formal Soundness `SAFE`)**: Hardware quarantine, lip-sync controller, and BT.709 color kernels pass `SROA -> ikos-pp -> ikos-analyzer` with `0` errors and `0` warnings (`SAFE`).
3. **`AT-VID-03` (MP4 Box `size==0`/`1` & `CVE-2026-96611` Immunity)**: Nested `size==0` boxes and `u32 > INT32_MAX` dimensions reject cleanly in 64-bit arithmetic without loops or signed wrap.
4. **`AT-VID-04` (Signed `ctts` v1, Fragmented `fMP4` & Byte-Source Accuracy)**: Out-of-order B-frame MP4 and fragmented `moof`/`trun` streams produce composition timestamps equal to the committed reference schedules (monotonic once reordered), including a file with an empty edit followed by one media edit. The same files read through `ByteSource` with every read cut short at a pseudo-random length give the same packets, and the fixture whose `moov` follows `mdat` fails with `EVidNeedsSeekableSource` when read from a pipe.
5. **`AT-VID-05` (RFC 9559 Matroska/WebM Lacing Exactness)**: Single-byte `0x81..0xFE` Element IDs and Xiph, EBML (signed delta), and Fixed-size laced `SimpleBlock`s demux accurately and reject negative/OOB lace sums.
6. **`AT-VID-06` (`CVE-2026-125224` One-Shot `CodecPrivate` Quarantine)**: Malformed `CodecPrivate` / `stsd` extradata rejects the track once at header open (`0` per-packet re-parse CPU DoS).
7. **`AT-VID-07` (`CVE-2026-89882` HEVC RPS Underflow Quarantine)**: Crafted HEVC short-term reference picture sets with `delta_idx_minus1 >= st_rps_idx` are rejected in pure Nitpick before touching kernel/GPU drivers.
8. **`AT-VID-08` (AVCC/HVCC -> Annex-B Start-Code Framing)**: Length-prefixed MP4/MKV NALUs convert deterministically to Annex-B with validated SPS/PPS/VPS headers prepended on sync frames.
9. **`AT-VID-09` (`CVE-2026-97575` AV1 Tile-Grid Quarantine)**: AV1 frames advertising `tile_cols > 64`, `tile_rows > 64`, or `tile_cols * tile_rows > 512`, or mismatched `av1C` profiles reject before V4L2/Vulkan submission.
10. **`AT-VID-10` (DPB Reference-Slot State Machine)**: Any slice/frame referencing an unpopulated or out-of-range (`>= 16` H.264/HEVC, `>= 8` AV1/VP9) DPB slot is dropped cleanly in Nitpick.
11. **`AT-VID-11` (Queried Bitstream Alignment & `nonCoherentAtomSize` Staging)**: All `NPKDRV03` Vulkan Video bitstream slices start at a multiple of `max(minBitstreamBufferOffsetAlignment, nonCoherentAtomSize)` (both powers of two, queried per device) and have a `srcBufferRange` that is a multiple of `minBitstreamBufferSizeAlignment`.
12. **`AT-VID-12` (Zero-Copy `VkSamplerYcbcrConversion` Binding)**: On a runner whose device reports a decode queue, while a colour-bar stream plays on `VulkanBackend` the frame's command stream contains no pixel upload for the video surface, and a BGRA readback of the composed frame matches the BT.709 reference bars within `2/255`. Skipped, with the reason printed, where no decode queue exists.
13. **`AT-VID-13` (`D-149` Video Queue Fault Isolation)**: With `npkvk_drv` stopped by `SIGSTOP` before a decode batch is dispatched, the dispatch returns `EDriverDeadline` within the configured deadline; with it killed by `SIGKILL`, the dispatch returns `EDriverFault`. In both cases the host process continues and the player, given the event, enters `DecodeState.Suspended`. This runs on any device, because the driver need not reach the decode call.
14. **`AT-VID-14` (LP64 V4L2 Binary ABI Exactness; deferred with Tier 2)**: All V4L2 `ioctl` codes and struct sizes of section 2.1 (`v4l2_format=208` B, `v4l2_buffer=88` B, `v4l2_exportbuffer=64` B) pass `test_v4l2_ioctl_abi.npk`.
15. **`AT-VID-15` (`MMAP` + `VIDIOC_EXPBUF` Zero-Copy ARM Path; deferred with Tier 2)**: V4L2 capture planes allocate via `V4L2_MEMORY_MMAP` and export `O_CLOEXEC` `DMA-BUF` fds without requiring `gbm_bo_create(NV12)`; on a named ARM board, or skipped.
16. **`AT-VID-16` (`<= 1/255` YUV->BGRA8 Accuracy & Relative Speed)**: `yuv_simd_convert` matches the exact integer-rational evaluation of the ITU-R BT.601/709/2020 equations within `1/255` per channel, in narrow and full range, over all `2^24` 8-bit triples and the 10-bit sample of `WP-VID-16`. At `-O2`, converting a `1920 x 1080` planar `4:2:0` frame to `Bgra8Premul` takes at most `16` times a `mcpy` of the `8,294,400`-byte destination measured in the same run (median of 31 each). The ratio is printed and recorded; no absolute time is asserted.
17. **`AT-VID-17` (Zero-GPU MJPEG / QOI-Stream Software Playback & Recording)**: With no GPU and no V4L2 device, `QoiStreamRecorder` followed by `SwVideoDecoder` returns every pixel of a 300-frame UI recording unchanged; two recordings of the same frames and timestamps are byte-identical, and identical between `-O0` and `-O2`; a scrub to any frame decodes at most `qoi_key_interval` frames; and an MJPEG fixture that includes frames without `DHT` decodes to its committed reference frames within `2/255`.
18. **`AT-VID-18` (32-Frame PTS Min-Heap B-Frame Reordering)**: Out-of-order decode sequences (`I0 P3 B1 B2`) emit strictly in `I0 B1 B2 P3` presentation order, and for every reorder depth `d` in `0..16` the heap releases a picture as soon as it holds `d + 1`.
19. **`AT-VID-19` (Vblank Scheduling & ATSC IS-191 `[-15 ms, +45 ms]` Lock)**: Under a scripted clock and scripted vblank times at `60 Hz` and `120 Hz`, with fixtures of 24, 30 and 60 frames per second: every presented frame is the one `select_frame_for_vblank` defines, and `video_pts - clock` at each presentation is inside `[-15 ms, +45 ms]`. When the scripted decoder is stalled for `300 ms` and then completes up to four pictures per step, the player drops only pictures no later picture references and is inside the window again within `200 ms` of clock time. When the audio clock is reported invalid in mid-stream the media clock takes over, no frame is presented out of order, and the position steps by at most one refresh interval.
20. **`AT-VID-20` (BiDi-Safe `WebVTT`/`SRT` Subtitles)**: Mixed LTR/RTL Arabic/Hebrew/English captions parse to the expected spans, timings and base directions; their rendering through `npkgui::ParagraphEngine` is `AT-F3I-06`.
21. **`AT-VID-21` (`-O0 == -O2` Deterministic Software Decode & Color Parity)**: Software decode and colour conversion produce identical SHA-256 frames across `-O0` and `-O2`.
22. **`AT-VID-22` (Helper Loss During Playback)**: In all three parts the host process does not exit and `AT-VID-23` holds. (a) Software streams, every runner: with the renderer on `VulkanBackend` (lavapipe is enough) and a QOI-Stream and an MJPEG stream playing, `SIGKILL` of `npkvk_drv` is followed, at the next render pass, by the next frame of each stream in order on `FramebufferBackend`. (b) Hardware state machine, every runner: `test_decode_recovery.npk` and the scripted-decoder run of `WP-VID-21` show, after a loss at frame 45, `Suspended` with no frame returned and audio packets still delivered in order without a gap; after the backend returns, one new session, one seek to the sync sample at the clock, and `Running` with the first presented frame inside the sync window; with the backend locked to the framebuffer, `Unavailable`; and with a second fault inside the refault window, `Blocked` and no further submit. (c) Real decode, where a decode queue exists: the same with a fixture of a codec the device reports and a real `SIGKILL`; the time from the renderer reporting `VulkanBackend` active again to the first presented frame is at most three times the open-to-first-frame time measured in the same run at the same stream position. Skipped, with the reason printed, elsewhere.
23. **`AT-VID-23` (Zero Descriptor or Memory Leaks)**: The `/proc/self/fd` count and the frame-pool and queue byte counts are the same before and after 200 open/close cycles, 20 seeks, 20 mid-stream resolution changes and 3 helper losses with resume.
24. **`AT-VID-24` (`50,000`-Input Demux & Bitstream Fuzz Resilience)**: 50k mutated MP4, WebM, parameter-set, slice-header, OBU, VP9 frame-header and QOI-Stream inputs complete with `0` crashes, `0` traps of any kind (a trap would end the process, section 1.2) and `0` memory leaks. Every input ends in a typed error or a valid parse within a step count bounded by its length.
25. **`AT-VID-25` (Per-Picture State Against Reference-Decoder Traces)**: For every stream named in `tests/fixtures/picture_state/<codec>/LIST`, the per-picture state produced by `WP-VID-31..34` equals the committed trace taken from the codec's reference decoder: output order, picture order counts or order hints, the reference set by slot, the marking after the picture, and every slice or tile offset. Each list holds at least `20` progressive streams within the profiles of section 1.3 and must cover, for H.264, the three picture order count types, `frame_num` gaps, memory-management operations and long-term pictures; for HEVC, inter-set prediction, long-term pictures and CRA and BLA starts with leading pictures; for AV1 and VP9, show-existing frames, intra-only frames, superres or reference scaling, and persistence of loop-filter and segmentation state. A case that no public stream covers is named in the list as uncovered. No GPU is used; a runner without the fixture cache prints `SKIP`.
26. **`AT-VID-26` (Bit-Exact Decode Through a Real Decode Queue)**: On a runner whose device reports a decode queue for the codec, each stream of the `AT-VID-25` lists decodes through `VkVideoDecoder`, and the luma and chroma planes read back from every output picture (section 3.3 item 4) have the MD5 published with the stream, in output order. A runner without a decode queue for a codec prints `SKIP AT-VID-26 <codec>: no decode queue`. Release sign-off needs one recorded pass for each of H.264, HEVC, AV1 and VP9, with the device name and driver version written into `roadmap/MILESTONES.md`.
27. **`AT-VID-27` (Seek Exactness)**: For 200 pseudo-random targets from a fixed seed in each of an MP4 with B-frames, a fragmented MP4 with `sidx`, a Matroska file with `Cues` and one without: `Keyframe` mode lands on the last sync sample at or before the target; `Exact` mode presents first the frame whose `[pts, pts + duration)` contains the target; the first audio packet delivered is the last one at or before the target minus the track's pre-roll; and nothing made under an earlier seek generation is delivered after `seek_gen` rises. Runs with the scripted decoder on every runner.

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
