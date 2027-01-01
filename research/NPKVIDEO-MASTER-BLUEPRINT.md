Model: Neon (plan), Opus 5.6 (as built, 2027-01-01)
Date: 2026-12-27
Project: `npkvideo` (films for Linux programs: MP4, Matroska and WebM, the headers of four codecs for decoders in hardware, pictures in step with the sound, subtitles, recordings of a screen)
Target Repository: `https://github.com/shaglama/npkvideo` (initial commit `bcd6a8dc1051e47e1c308646ee800480338c0e6e`, `Apache-2.0`)
Foundation Dependencies: `npkaudio` (`PORT-AUD-01`, `PORT-AUD-02`, `PORT-AUD-12`; it needs `npkbus`), `npkimg` (`PORT-IMG-05`, `PORT-IMG-09`), `npkcompress` (`PORT-CMP-10`), `npktext-bidi` (UTF-8 and directions)
Mandate: `safety > correctness > performance > all else` (`100% --extra-picky=no-wildx`, no C library in the process, no floating point, files of strangers that do no harm, headers that are understood before a driver sees them, NIKOS `SAFE`)
Scope: `35` Work Packages (`WP-VID-01..35`; `WP-VID-10`, `11` still to come, `WP-VID-12`, `13`, `20` deferred), `12` Ports, `27` Acceptance Gates

# `npkvideo` Master Architecture & Parallel Implementation Blueprint

This document describes what was built. Section 3.12 lists where that is not what was planned, and why. Where another repository names something of the plan, section 4 says what it is called now.

## 1. Role

`npkvideo` is what a Nitpick program shows films with. It reads the file, says which picture belongs on the screen at this moment, and gives the sound to `npkaudio`, whose clock it follows.

What it is:

1. **Readers of files** that strangers made: MP4 and QuickTime, whole or in fragments, Matroska and WebM, from a disk or a pipe.
2. **Readers of headers** for H.264, HEVC, AV1 and VP9. Hardware that decodes them has no memory of its own: for every picture it wants to be told every number of its headers, which pictures it is built on, and where its slices or
   tiles are. All of that is found and checked here, before a driver sees any of it.
3. **Decoders** for the two kinds of film that need no hardware: Motion JPEG, and QOI-Stream, this library's own lossless format for recordings of a screen. And a recorder for that.
4. **A player**: a thread that reads and decodes ahead, a clock that is led by the sound, jumps to any picture, and a film that goes on when its decoder dies.
5. **Subtitles**: WebVTT and SubRip, as texts with times, places, styles and directions.

What it is not:

- **It doesn't decode H.264, HEVC, AV1 or VP9 itself**, and won't: decoders that are fast enough are tens of thousands of lines each. Hardware does that, through Vulkan Video, in the process of `npkvulkan`'s driver. **That connection is
  still to come** (`WP-VID-10`, `WP-VID-11`): it needs `npkvulkan`'s `WP-VK-31` and the rest of `npkrender-gpu`'s `WP-GPU-16`. Until then such films are heard and not seen, but for programs that have a decoder of their own.
- **It has no window.** It gives pixels, or the number of a picture that hardware has. `npkgui` shows them (`PORT-F3I-03`).
- **It doesn't know networks**, nor DASH, HLS, AVI, MPEG-TS or Ogg. Encrypted tracks are refused.
- **It makes HDR not fit** an ordinary screen; it says that a film is HDR.

H.264 and HEVC have patents in some countries. What is here reads their headers and decodes nothing; whether that needs a licence somewhere is for the owner to decide. Their code is in `h264.npk` and `hevc.npk`, and is used in
`hard_frames.npk` alone.

## 2. What Surrounds It

### 2.1 What plays where

| Codec | Who decodes | Without hardware for it |
| :--- | :--- | :--- |
| Motion JPEG, QOI-Stream | the film's thread | the same |
| H.264 (Baseline, Main, High; 8 bits), HEVC (Main, Main 10), AV1 (Main), VP9 (profiles 0 and 2 with 10 bits) | whoever takes jobs from `film_next_job` | not seen; the sound plays |
| Opus, FLAC, PCM | `npkaudio` | |
| AAC, ADPCM | nobody yet (`WP-AUD-31`) | not heard; the picture plays |

Only whole pictures in 4:2:0. What is interlaced is refused (`Unsupported`), and so are slice groups, 4:2:2, 4:4:4, black and white AV1, and extensions of HEVC.

### 2.2 Faults of others, and what they mean here

| Fault | Where | Here |
| :--- | :--- | :--- |
| `CVE-2026-97575` | Linux, V4L2's controls for AV1: more than 64 columns or rows of tiles, or more than 512 tiles | `av1.npk` refuses them (`AT-VID-09`) |
| `CVE-2026-89882` | Linux, `rkvdec`: a set of references that is made from one that doesn't exist | `hevc.npk` compares the number with how many there are (`AT-VID-07`) |
| `CVE-2026-96611` | FFmpeg before 9.0: a width of 32 bits without its highest one | Every number of a file is worked with in 64 bits, and sides end at 8,192 (`AT-VID-03`) |
| `CVE-2026-125224` | FFmpeg up to 9.0.2: what describes a codec is read again for every packet, when it is wrong | It is read once, and a track that it doesn't fit is refused (`AT-VID-06`) |

The plan named three more that no public record could confirm. What it wanted against them, lengths of 64 bits and a reader of bits that knows its end, is there.

### 2.3 What Nitpick gives, and what that means

- **No thread lives longer than the block that started it.** So the application starts the films' threads, one for each film that is seen at once (`film_house`), and `film_house_stop` ends them.
- **Nothing borrowed crosses to another thread.** What the two threads of a film share is one block of words; who writes a word is written next to its name.
- **A trap ends the process.** Therefore nothing here can trap, whatever is in a file.
- **Large structures** that are handed around by value take the compiler minutes. The readers of codecs sit in lists.
- **Loops over pixels** are `for` loops over slices of exactly the right length, with operators that wrap: only then does LLVM use instructions for many numbers at once.

## 3. Technical Specification

Functions don't fail. What can go wrong with a film is a `VideoStatus`: `Ok`, `End`, `NotThis`, `Damaged`, `Unsupported`, `TooLarge`, `Encrypted`, `NeedsSeeking`, `NoDecoder` or `ReadError`. Times are microseconds, and begin with 0 where
the film begins. Limits: pictures of 8,192 x 8,192, packets of 32 MiB, 64 tracks, 256 MiB for what describes a film.

### 3.1 The bytes of a file (`byte_source.npk`)

Everything asks for the bytes that it wants to see and finds them in a window. Of a file any place can be asked for; it is read in steps that grow from 4 KiB to 1 MiB as long as reading goes on. A pipe goes only forwards, and wakes up
when the application wants something.

### 3.2 MP4 (`PORT-VID-03`)

- **Boxes** with sizes of 32 and 64 bits, and one at the end that goes up to the end of the file. None may be larger than the one around it, and none is read twice.
- **Tables** (`stts`, `ctts`, `stsc`, `stsz`, `stz2`, `stco`, `co64`, `stss`) stay as the file has them and are walked with cursors, so that a track costs the same with ten samples or ten million.
- **Edits**: an empty one at the beginning, and one piece of the film. Others are refused.
- **Fragments** (`moof`, `traf`, `trun`, `tfdt`), with `sidx`, `mfra`, or neither: then places are found by looking for fragments in the middle of the file.
- Out of a pipe, a file whose `moov` comes behind its `mdat` has the status `NeedsSeeking`.

### 3.3 Matroska and WebM (`PORT-VID-04`)

- **Elements** whose size nobody knew when they were written end where something begins that can't be in them.
- **Lacing** of all three kinds: several packets in one block. Sums that don't fit refuse the block.
- **Cues** when there are some, and otherwise by halving the file and looking for a cluster.
- Where a cluster is damaged, reading goes on with the next one.

### 3.4 Headers (`PORT-VID-05`, `PORT-VID-06`)

One reader of bits for all four codecs: behind the end there are zeros, and a flag says that some were read. Each codec has a structure that keeps what stays from one picture to the next, and says for the last one:

| | H.264 | HEVC | AV1 | VP9 |
| :--- | :--- | :--- | :--- | :--- |
| Parameter sets | SPS, PPS | VPS, SPS, PPS with scaling lists | sequence header | none |
| The picture | slice headers up to where a slice begins, with their lengths | the same | the whole uncompressed header, with what follows from earlier ones | the same |
| What it is built on | 16 slots and the one that is made: marks, long-term ones, gaps, three ways to count the order | the five lists of the reference picture set | 8 slots; 7 names, also when only two are written | 8 slots, 3 names |
| For the decoder | the slices as Annex B, and where each begins | the same | the tiles, and where each begins | the picture, and its compressed header |

- **Pictures that never came**: a picture that is built on one of them is `incomplete` and isn't given to a decoder, and neither is what is built on that, until one comes that stands alone. Where an H.264 film has open groups, the
  pictures in front of the place that was jumped to are left out.
- **What changes in the middle** of a film, sizes too, is a new parameter set, and the decoder is told.
- AV1's and VP9's pictures that are only shown again give the number of the one that is there.

### 3.5 Pixels (`PORT-VID-09`)

- **Colours**: I420, 4:2:2, 4:4:4, NV12 and P010 to blue, green, red and 255, by BT.601, BT.709 and BT.2020 in both ranges, with whole numbers; no colour is further than 1 of 255 from the formulas. What a film doesn't say is guessed by
  its height, as everybody does. Colours lie between two pixels as in MPEG-2 and JPEG.
- **Sizes**: averages of everything that a new pixel covers down to half, and straight lines from one pixel to the next otherwise. Turned by quarters at the same time.

### 3.6 QOI-Stream and recordings (`PORT-VID-10`)

A picture is a packet of a Matroska file whose codec is `V_NPK/QOISTREAM/1`: a head of 16 bytes, and a block of LZ4. All numbers have their lowest byte first.

| Place | Bytes | What |
| :--- | :--- | :--- |
| 0 | 4 | `NQS1` |
| 4 | 1 | 0: all of the picture, 1: what has changed, 2: nothing has, and both lengths are 0 |
| 5 | 1 | 6, for tiles of 2^6 pixels |
| 6 | 2 | 0 |
| 8 | 4 | how long the rest is without LZ4 |
| 12 | 4 | how long it is |

All of a picture is an image in the format QOI. What has changed is a bit for each tile, row by row and the lowest bit first, and then one image, 64 pixels wide, with all changed tiles below each other; tiles that the edge cuts are filled
with their last column and row. Lengths are compared with what the size of the picture allows before memory is asked for.

The recorder writes all of a picture at least every 120 pictures, and an entry of the table for jumping (`Cues`) with each. Nothing in a file says when, where or by what version it was made, so the same pictures give the same bytes.
Into a pipe it writes everything but the length of the film and the table's place.

`npktest-ui`'s `.npkreplay` is another format, and that repository's. A tool that wants one as a film gives its pictures to the recorder.

### 3.7 The film (`PORT-VID-12`)

| Thread | What it does | When it waits |
| :--- | :--- | :--- |
| `film_worker` | reads the file, decodes Motion JPEG and QOI-Stream into four pictures, gives up to 10 seconds of sound and up to 8 pictures for a decoder, jumps | for a bell that the application rings, or for a short time |
| the application | `film_hear`, `film_show` for every picture of the screen, and whatever somebody presses | never |

- **Two readers** look at a file, one for the pictures and one for the sound, for these may stand far from each other. A pipe has one, which keeps up to 32 MiB of what the other kind wants.
- **Pictures that are over** aren't decoded when one that stands alone is due already. Pictures for a decoder that is half a second late are left out up to the next that stands alone.
- **`film_rest`** says how long nothing will change, so that a screen that is saved doesn't have to be drawn.
- **Jumps** have numbers, and everything that was made before the last one is thrown away wherever it is met. `film_seek` goes to exactly the picture that is seen at a time, or to the last one before it that stands alone. The sound
  begins at the same time, after what its decoder needs to get going.
- **Another sound** can be chosen while the film goes on. It is read from a place 0.2 seconds ahead, and joins there.

### 3.8 The clock (`PORT-VID-11`)

1. What is heard says what time it is in the film, as long as something is heard. Without it a clock of its own goes on from there.
2. A picture is due when its time is nearer to this picture of the screen than to the next one. The latest that is due is seen; the others are counted as dropped.
3. A film waits for its first picture, and then for half a second at most for its sound.
4. It never goes back but for a jump.

ATSC IS-191 says how far picture and sound may be apart: the picture at most 45 ms early and 15 ms late. `SyncMetrics` counts what is outside. That is how the result is judged, not how it is made.

**The order of pictures**: pictures come in the order in which they are decoded. They wait until more are there than the film ever lets wait, which its headers say; a film without such a number gets the largest that its level allows.

### 3.9 Sound (`film_sound.npk`)

`film_hear` takes packets from the worker and gives them to a stream of `npkaudio`'s engine, which decodes, mixes and says what is heard. It stays paused until the film is where its first sample belongs, less the time that the engine
takes. Gaps of more than 30 seconds are waited for; the engine fills shorter ones with silence.

### 3.10 When a decoder dies (`recovery.npk`)

A table of states and events, and nothing else. `film_decoder` is told what has happened, and does everything but making a session.

| State | What it means | What leads out of it |
| :--- | :--- | :--- |
| `Starting` | nothing was seen yet | a picture; 3 seconds without a decoder lead to `Unavailable` |
| `Running` | | the end; the loss of the decoder |
| `Suspended` | the decoder died, and the sound goes on | a new one: the film is decoded from the last picture that stands alone, and seen from where the sound is |
| `Unavailable` | nothing here decodes this film | |
| `Blocked` | it has brought the decoder down again, within 300 pictures after the first time | |
| `Ended` | | a jump |

Films that need no hardware don't notice any of it.

### 3.11 Subtitles (`subtitles.npk`)

WebVTT as the W3C's parser does it, with regions, places, classes, voices, languages and ruby; SubRip with its usual tags and places. Texts may come in UTF-8 or UTF-16. Every line says in which direction it runs (`npktext-bidi`). `cues_at`
says which ones are seen at a time, and `next_cue_change` until when. Nothing in such a file is an error.

### 3.12 What is different from the plan

| Planned | Built | Why |
| :--- | :--- | :--- |
| Typed errors `EVid*` from every function | `VideoStatus`, and functions that never fail | There is nothing in a film for which a program has to stop |
| `VideoPlayer` with a worker that gives packets of sound to a bridge in `npkgui` | `Film`, and `film_hear`, which gives them to `npkaudio` itself | The bridge would have had nothing else to do, and every application needs the same |
| Demuxers that say which bytes they need (`DemuxNeed`) | They ask a window for them | One way to read instead of two, and pipes work with the same code |
| A validator for headers next to a reader of them | Only the reader, which says what is wrong | Two readers of the same bits disagree one day |
| Traces of reference decoders in the repository (`tests/fixtures`) | FFmpeg and dav1d are asked during the test, about every header of 140 conformance streams | More streams, and nobody has to believe a file |
| The player jumps when it is half a second late | Pictures are left out up to the next that stands alone | The picture catches up without the sound noticing |
| `video_on_backend`, `video_fill_decode_batch`, `video_on_decode_reply` | `film_decoder`, `film_next_job`, `film_job_done`, `film_keeps` | A decoder gets one picture after the other, and may be any |
| Vulkan Video in the first release | Everything up to it | Nothing that has a decode queue was there to test it with, and `WP-VK-31` isn't written. Code for it that never ran would only look finished |
| The raw pointers of `simd<T, N>` for colours | `for` loops | LLVM makes vector instructions from them |
| `.fps` of a recording fixed | Any times, if they rise | Screens change when they want to |
| Files named after standards and barriers | `mp4`, `matroska`, `h264`, `film`... | They are read more often than their standards |

### 3.13 What the connection to Vulkan Video needs

1. **`WP-VK-31`** in `npkvulkan`: sessions, parameter sets, and a command that decodes a picture, in the driver's process. Everything that the structures `StdVideoDecodeH264PictureInfo` and its like ask for is in `H264Picture`, `HevcPicture`,
   `Av1Picture` and `Vp9Picture`, and the parameter sets next to them.
2. **The rest of `WP-GPU-16`** in `npkrender-gpu`: a relay, for the renderer owns the one bridge to the driver. It lends it between two pictures of the screen, and gives the number of the timeline at which a picture is done.
3. **Here** (`WP-VID-10`, `WP-VID-11`): a loop that takes `film_next_job`, finds a slot and memory for it with `hard_references` and `film_keeps`, aligns the slices as the device says, and answers with `film_job_done`.
4. **A machine with a decode queue** for each codec, for `AT-VID-12` and `AT-VID-26`.

### 3.14 For a port to ARM (deferred)

Small ARM machines decode through V4L2 instead of Vulkan. The numbers were measured on x86-64 with `<linux/videodev2.h>`; that the structures have the same sizes on 64-bit ARM is likely and not tested.

| Request | Number | Bytes | For |
| :--- | :--- | :--- | :--- |
| `VIDIOC_QUERYCAP` | `0x80685600` | 104 | whether it takes streams and gives pictures |
| `VIDIOC_S_FMT` | `0xC0D05605` | 208 | the codec, and NV12 |
| `VIDIOC_REQBUFS`, `QUERYBUF` | `0xC0145608`, `0xC0585609` | 20, 88 | memory of the driver's |
| `VIDIOC_QBUF`, `DQBUF` | `0xC058560F`, `0xC0585611` | 88 | bytes in, pictures out |
| `VIDIOC_EXPBUF` | `0xC0405610` | 64 | a picture as a descriptor for the renderer |
| `VIDIOC_STREAMON`, `STREAMOFF` | `0x40045612`, `0x40045613` | 4 | begin, and forget everything for a jump |
| `VIDIOC_DECODER_CMD` | `0xC0485660` | 72 | the end: give what is still there |
| `VIDIOC_SUBSCRIBE_EVENT`, `DQEVENT` | `0x4020565A`, `0x80885659` | 32, 136 | another size in the middle |

Decoders without a memory of their own (`rkvdec`, `hantro`) want the headers too, which are all here.

## 4. Repository Layout & 12-Port Contract (`PORT-VID-01..12`)

```
npkvideo/
├── LICENSE
├── README.md
├── nitpick.toml
├── research/
│   └── NPKVIDEO-MASTER-BLUEPRINT.md
├── roadmap/
│   ├── MILESTONES.md
│   └── PHASE0-CHECKLIST.md
├── scripts/
│   ├── build.sh
│   ├── ci.sh
│   ├── nikos_gate.py
│   ├── verify_nikos.sh
│   └── verify_seed.sh
├── src/
│   ├── api/
│   │   └── npkvideo_api.npk
│   ├── bitstream/
│   │   ├── av1.npk
│   │   ├── h264.npk
│   │   ├── header_bits.npk
│   │   ├── hevc.npk
│   │   └── vp9.npk
│   ├── contracts/
│   │   └── video_types.npk
│   ├── demux/
│   │   ├── byte_source.npk
│   │   ├── matroska.npk
│   │   ├── media_file.npk
│   │   └── mp4.npk
│   ├── pixels/
│   │   ├── qoi_stream.npk
│   │   ├── recorder.npk
│   │   ├── scale.npk
│   │   ├── soft_frames.npk
│   │   └── yuv.npk
│   ├── play/
│   │   ├── clock.npk
│   │   ├── film.npk
│   │   ├── film_memory.npk
│   │   ├── film_sound.npk
│   │   ├── film_worker.npk
│   │   ├── hard_frames.npk
│   │   ├── order.npk
│   │   ├── recovery.npk
│   │   └── subtitles.npk
│   └── seed/
│       └── npkvideo_seed.npk
└── tools/
    └── files.npk
```

Everything that others use is in `src/api/npkvideo_api.npk`. The names of the plan are in brackets where they were others.

| Port | Modules | What it offers | Who uses it |
| :--- | :--- | :--- | :--- |
| **`PORT-VID-01`** | `src/contracts/video_types.npk` | `VideoStatus` (`EVid*`), `VideoCodec` (`CodecKind`), `ColorInfo` (`VideoColorInfo`, `ColorMatrix`, `ColorRange`), `MediaTrack`, `TrackKind`, `is_hdr` | all modules; `npkgui` |
| **`PORT-VID-02`** | `src/contracts/video_types.npk`, `src/play/film_memory.npk` | `MediaPacket` (`DemuxPacket`), `PictureJob`, `TimePage`, `slot_word`, `sound_ring`, `picture_ring` | the ports below |
| **`PORT-VID-03`** | `src/demux/mp4.npk` | `Mp4` (`Mp4Demuxer`), `mp4_open` (`mp4_open_headers`), `mp4_next` (`mp4_next_packet`), `mp4_seek` (`mp4_seek_keyframe`) | `PORT-VID-12` |
| **`PORT-VID-04`** | `src/demux/matroska.npk`, `src/demux/media_file.npk`, `src/demux/byte_source.npk` | `Mkv` (`MkvDemuxer`), `vint_at` (`ebml_read_vint`), `mkv_open` (`mkv_open_headers`), `mkv_next` (`mkv_next_packet`), `MediaFile`, `media_open`, `media_next`, `media_read`, `media_seek`, `ByteSource`, `source_of_file` | `PORT-VID-12` |
| **`PORT-VID-05`** | `src/bitstream/h264.npk`, `src/bitstream/hevc.npk`, `src/bitstream/header_bits.npk` | `H264` (`H264PictureState`), `h264_open` (`validate_h264_sps_pps`), `h264_picture` (`h264_begin_picture`), `h264_reorder`, `Hevc` (`HevcPictureState`), `hevc_open` (`validate_hevc_vps_sps_pps_rps`), `hevc_picture` (`hevc_begin_picture`), `hevc_reorder`, `add_nal` (`reframe_avcc_hvcc_to_annexb`) | `PORT-VID-07`, `PORT-VID-08`, `PORT-VID-12` |
| **`PORT-VID-06`** | `src/bitstream/av1.npk`, `src/bitstream/vp9.npk`, `src/play/hard_frames.npk` | `Av1` (`Av1FrameState`), `av1_open` (`validate_av1_seq_and_frame_obu`), `av1_picture` (`av1_begin_frame`), `Vp9` (`Vp9FrameState`), `vp9_picture` (`vp9_begin_frame`), `HardFrames` (`DpbReferenceTracker`), `hard_next`, `hard_shape`, `hard_references` | `PORT-VID-07`, `PORT-VID-08`, `PORT-VID-12` |
| **`PORT-VID-07`** | none yet | Vulkan Video (`VkVideoDecoder`), still to come with `WP-VID-10` and `WP-VID-11` | `PORT-VID-12` |
| **`PORT-VID-08`** | none yet | V4L2 (`V4l2M2mDecoder`), deferred | `PORT-VID-12` |
| **`PORT-VID-09`** | `src/pixels/yuv.npk`, `src/pixels/scale.npk` | `YuvForm`, `YuvPlanes`, `yuv_to_bgra` (`bt709_narrow_to_bgra8`, `convert_nv12_tile_simd`, `convert_p010_tile_simd`), `scale_bgra` (`scale_bgra8`), `shown_size` | `PORT-VID-10`, applications |
| **`PORT-VID-10`** | `src/pixels/soft_frames.npk`, `src/pixels/qoi_stream.npk`, `src/pixels/recorder.npk` | `SoftFrames` (`SwVideoDecoder`), `soft_read`, `soft_show`, `QoiStream`, `qoi_stream_read` (`qoi_stream_decode_frame`), `qoi_stream_write`, `Recorder` (`QoiStreamRecorder`), `record_to` (`qoi_recorder_open`), `record_picture` (`qoi_recorder_push_frame`), `record_end` (`qoi_recorder_finish`) | `PORT-VID-12`, `npkforge` |
| **`PORT-VID-11`** | `src/play/clock.npk`, `src/play/order.npk`, `src/play/recovery.npk` | `VideoTick`, `FilmClock` (`MediaClock`), `clock_turn`, `is_due` (`select_frame_for_vblank`), `sync_of` (`decide_av_sync_action`), `SyncMetrics` (`AvSyncMetrics`), `PictureOrder` (`PtsReorderHeap32`), `order_put`, `order_take`, `DecodeState`, `recover` (`decode_recovery_step`) | `PORT-VID-12` |
| **`PORT-VID-12`** | `src/play/film.npk`, `src/play/film_worker.npk`, `src/play/film_sound.npk`, `src/play/subtitles.npk` | `FilmHouse`, `film_house`, `Film` (`VideoPlayer`), `film_open` (`video_open`), `film_worker` (`video_worker_thread`), `film_worker_step` (`video_worker_step`), `film_show` (`video_step_for_present`), `film_pixels`, `film_play` (`video_set_playing`), `film_seek` (`video_seek`), `film_state` (`video_status`), `film_track` (`video_audio_tracks`), `film_choose_sound` (`video_select_audio_track`), `film_hear` (`video_next_audio_packet`), `film_decoder` (`video_on_backend`), `film_next_job` (`video_fill_decode_batch`), `film_job_done` (`video_on_decode_reply`), `film_close` (`video_close`), `Subtitles`, `subtitles_from`, `cues_at`, `next_cue_change` | the bridge of `npkgui` to films (`PORT-F3I-02`, `PORT-F3I-03`, `PORT-F3I-04`), `npkforge` |

## 5. Work Packages (`WP-VID-01..35`)

Every file belongs to one of them; `tests/check_npkvideo_plan.py` compares this table with the repository.

| WP | Title | Files | Gates |
| :--- | :--- | :--- | :--- |
| **`WP-VID-01`** | Types, and the file to import | `nitpick.toml`, `src/contracts/video_types.npk`, `src/api/npkvideo_api.npk` | `AT-VID-01` |
| **`WP-VID-02`** | What the threads of a film share | `src/play/film_memory.npk` | `AT-VID-01`, `AT-VID-19` |
| **`WP-VID-03`** | Building, and the seed | `scripts/build.sh`, `scripts/verify_seed.sh`, `src/seed/npkvideo_seed.npk` | `AT-VID-02` |
| **`WP-VID-04`** | MP4 | `src/demux/mp4.npk`, `tests/boxes.py` | `AT-VID-03`, `AT-VID-04` |
| **`WP-VID-05`** | Matroska and WebM | `src/demux/matroska.npk` | `AT-VID-05`, `AT-VID-06` |
| **`WP-VID-06`** | Files next to FFmpeg, and files that are wrong | `tests/wp04_files.{npk,py}`, `tests/films.py` | `AT-VID-03`, `AT-VID-04`, `AT-VID-05`, `AT-VID-06` |
| **`WP-VID-07`** | Bits, and the parameter sets of H.264 and HEVC | `src/bitstream/header_bits.npk` | `AT-VID-07`, `AT-VID-08` |
| **`WP-VID-08`** | Sequences and tiles of AV1, and slots | (in `src/bitstream/av1.npk` and `src/play/hard_frames.npk`) | `AT-VID-09`, `AT-VID-10` |
| **`WP-VID-09`** | Headers next to FFmpeg and dav1d | `tests/wp07_headers.{npk,py}`, `tests/streams.py`, `tests/dav1d_headers.c`, `tests/assets.{lock,py}` | `AT-VID-07`, `AT-VID-08`, `AT-VID-09`, `AT-VID-10` |
| **`WP-VID-10`** | Pictures as jobs for Vulkan Video (still to come) | (none yet) | `AT-VID-11` |
| **`WP-VID-11`** | The client of Vulkan Video (still to come) | (none yet) | `AT-VID-12`, `AT-VID-13`, `AT-VID-26` |
| **`WP-VID-12`** | V4L2 (deferred) | (none yet) | `AT-VID-14`, `AT-VID-15` |
| **`WP-VID-13`** | Its numbers and sizes (deferred) | (none yet) | `AT-VID-14` |
| **`WP-VID-14`** | Colours and sizes | `src/pixels/{yuv,scale}.npk` | `AT-VID-16` |
| **`WP-VID-15`** | Motion JPEG and QOI-Stream | `src/pixels/{soft_frames,qoi_stream}.npk` | `AT-VID-17` |
| **`WP-VID-16`** | Pixels next to the formulas, FFmpeg and libjpeg | `tests/wp14_pixels.{npk,py}` | `AT-VID-16`, `AT-VID-17`, `AT-VID-21` |
| **`WP-VID-17`** | The order of pictures, and the clock | `src/play/{order,clock}.npk` | `AT-VID-18`, `AT-VID-19` |
| **`WP-VID-18`** | Subtitles | `src/play/subtitles.npk`, `tests/wp18_subtitles.{npk,py}` | `AT-VID-20` |
| **`WP-VID-19`** | The film | `src/play/{film,film_worker,film_sound,hard_frames}.npk` | `AT-VID-19`, `AT-VID-21`, `AT-VID-22` |
| **`WP-VID-20`** | V4L2's pictures without a renderer that takes them (deferred) | (none yet) | `AT-VID-15` |
| **`WP-VID-21`** | Films next to a model, and with all threads | `tests/wp19_player.{npk,py}`, `tests/players.py`, `tests/wp21_live.{npk,py}` | `AT-VID-18`, `AT-VID-19`, `AT-VID-21`, `AT-VID-22`, `AT-VID-23` |
| **`WP-VID-22`** | The bytes of files and pipes | `src/demux/byte_source.npk` | `AT-VID-04` |
| **`WP-VID-23`** | The recorder | `src/pixels/recorder.npk` | `AT-VID-17` |
| **`WP-VID-24`** | Going to a time | `src/demux/media_file.npk` | `AT-VID-27` |
| **`WP-VID-25`** | Damaged files | (in the suites) | `AT-VID-24` |
| **`WP-VID-26`** | Nothing stays behind | (in `tests/wp19_player.py` and `tests/wp21_live.py`) | `AT-VID-23` |
| **`WP-VID-27`** | What pictures cost | `tests/wp27_bench.{npk,py}` | `AT-VID-16` |
| **`WP-VID-28`** | Proofs | `scripts/verify_nikos.sh`, `scripts/nikos_gate.py`, `tests/nikos_gate.py`, `tests/nikos_unproven.json`, `tests/npkc_prepared.py`, `tests/veil.npk`, `tests/wp28_proofs.{npk,py}` | `AT-VID-01`, `AT-VID-02` |
| **`WP-VID-29`** | Results, and the machines that test | `roadmap/MILESTONES.md`, `scripts/ci.sh`, `tests/{suite.py,batch.npk,words.npk,check_npkvideo_plan.py}`, `.github/workflows/ci.yml`, `.github/ci/{pins.env,requirements.txt,setup-tools.sh}` | `AT-VID-24` |
| **`WP-VID-30`** | The README, and its programs | `README.md`, `tests/wp30_readme.py`, `tools/files.npk` | `AT-VID-17` |
| **`WP-VID-31`** | H.264 | `src/bitstream/h264.npk` | `AT-VID-25` |
| **`WP-VID-32`** | HEVC | `src/bitstream/hevc.npk` | `AT-VID-25` |
| **`WP-VID-33`** | AV1 | `src/bitstream/av1.npk` | `AT-VID-25` |
| **`WP-VID-34`** | VP9 | `src/bitstream/vp9.npk` | `AT-VID-25` |
| **`WP-VID-35`** | A film that outlives its decoder | `src/play/recovery.npk`, `tests/wp17_clock.{npk,py}` | `AT-VID-22` |

## 6. Acceptance Gates (`AT-VID-01..27`)

What was measured is in [MILESTONES.md](../roadmap/MILESTONES.md).

1. **`AT-VID-01`** Everything compiles with `--extra-picky=no-wildx`; no C library is linked; nothing works with floating point; raw pointers are only where threads share memory and where pixels are written several at once.
2. **`AT-VID-02`** NIKOS finds the harnesses `SAFE`: boxes, elements, units of the codecs, tiles, the clock, the order of pictures, and what happens when a decoder dies.
3. **`AT-VID-03`** Boxes that are larger than what is around them, that contain themselves or go to the end of the file where they may not, and sides of more than 31 bits are refused.
4. **`AT-VID-04`** MP4 files of FFmpeg's writers, whole and in fragments, have the packets, times and places that FFmpeg finds, also with every read cut short. A file whose `moov` comes last is `NeedsSeeking` out of a pipe.
5. **`AT-VID-05`** The same for Matroska and WebM. All three kinds of lacing; sums that don't fit are refused.
6. **`AT-VID-06`** What describes a codec is read once; a track that it doesn't fit is refused, and the others play.
7. **`AT-VID-07`** Sets of references of HEVC that are made from one that doesn't exist, or hold more than 16 pictures, are refused.
8. **`AT-VID-08`** Units with lengths in front become ones with start codes, with the parameter sets that the picture uses.
9. **`AT-VID-09`** AV1 pictures with more than 64 columns or rows of tiles, more than 512 tiles, or tiles that don't fit their data are refused.
10. **`AT-VID-10`** A picture that is built on one that isn't there is never given to a decoder, and every other one is.
11. **`AT-VID-11`** (still to come with `WP-VID-10`) Slices lie as the device wants them.
12. **`AT-VID-12`** (still to come with `WP-VID-11`, on a machine with a decode queue) Pictures go from the decoder to the screen without a copy, in the right colours.
13. **`AT-VID-13`** (still to come with `WP-VID-11`) A driver that stands still or is killed in the middle of a film is a `DecoderLost`, and the program goes on.
14. **`AT-VID-14`** (deferred with `WP-VID-12`) The numbers and sizes of V4L2.
15. **`AT-VID-15`** (deferred with `WP-VID-12`) Pictures of V4L2 without a copy.
16. **`AT-VID-16`** All 2^24 colours of 8 bits by five formulas in both ranges, and pictures in all forms with 8 and 10 bits, are within 1 of 255 of ITU-R's formulas. Converting a picture takes at most 8 times as long as copying it.
17. **`AT-VID-17`** Every pixel of a recording comes back; the same pictures give the same file; FFmpeg finds the same packets in it. Motion JPEG is what libjpeg makes of it, also without tables of its own.
18. **`AT-VID-18`** Pictures that come in any order that a film allows are shown in that of their times, each as soon as that is certain.
19. **`AT-VID-19`** Every picture is seen when it is due, for 23.976 to 60 pictures in a second on screens with 50 to 144, led by a sound or alone. With all threads and the sound of two films at once, the picture that is seen belongs to what is heard.
20. **`AT-VID-20`** WebVTT is read as browsers read it, SubRip as FFmpeg does, and mixed texts have the right directions.
21. **`AT-VID-21`** Everything is the same at `-O0` and `-O2`.
22. **`AT-VID-22`** All sequences of six events of a decoder do what the table says. When one made of code dies in the middle of a film, the sound goes on, and the film comes back where the sound is; the second time it is `Blocked`. (With a real driver: still to come with `WP-VID-11`.)
23. **`AT-VID-23`** After 200 films that were opened and closed, and after two with all threads, no descriptor and no memory is left.
24. **`AT-VID-24`** More than 80,000 damaged files and streams of all kinds end, without a trap, and the same at `-O0` and `-O2`.
25. **`AT-VID-25`** For 140 conformance streams and those of encoders with many settings, every number of every header is what FFmpeg reads, and the pictures that each is built on are those of its decoder, or dav1d's.
26. **`AT-VID-26`** (still to come with `WP-VID-11`, on a machine with a decode queue) Conformance streams have their checksums.
27. **`AT-VID-27`** More than 200 jumps in films of each of eleven kinds end at exactly the picture that is seen at that time, or at the last before it that stands alone, and the sound begins there.
