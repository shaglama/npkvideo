# npkvideo

[![CI](https://github.com/shaglama/npkvideo/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/shaglama/npkvideo/actions/workflows/ci.yml)

Films for Linux programs in [Nitpick](https://github.com/alternative-intelligence-cp/nitpick): it reads MP4, Matroska and WebM, shows each picture when it is due, keeps it together with its sound, finds any moment, reads
subtitles, and records a screen without losing a pixel. Without a C library, and without floating point. Part of the [npkgui](https://github.com/shaglama/npkgui) stack; the sound is [npkaudio](https://github.com/shaglama/npkaudio)'s.

- **Nothing that a file says can hurt.** Files are read as what they are, the work of strangers: every size is compared before memory is asked for, and a damaged file ends early or is refused. Nothing here traps.
- **Headers are checked before hardware sees them.** For H.264, HEVC, AV1 and VP9 every number up to the picture itself is read here, and which pictures it is built on. That is where drivers have had their holes. The tests
  compare it with FFmpeg and dav1d, number by number.
- **Lips.** What is heard says which picture is seen. In the tests two films at once, with jumps, pauses and other languages, have the right picture at every moment that was looked at.
- **Exactly there.** A jump ends at the picture that is seen at that time, not at one nearby, and the sound begins with it.
- **Your window never waits.** A thread of its own reads and decodes; what you call for each picture of the screen only looks at what is there.
- **Films outlive their decoder.** When the process with the graphics driver dies, the sound goes on, and the picture comes back with the next one. A film that brings it down twice in a row isn't tried again.

## What plays

| | |
| :--- | :--- |
| Files | MP4 and QuickTime, whole or in fragments; Matroska and WebM; from a disk or out of a pipe |
| Pictures | Motion JPEG, and QOI-Stream, this library's own format for recordings of a screen |
| Pictures, **with a decoder that isn't there yet** | H.264, HEVC, AV1 and VP9. All but the decoding itself is done and tested, and a program that has a decoder can use it today (see below). The connection to the graphics hardware by Vulkan Video is still to come: until then such films are only heard |
| Sound | Opus, FLAC and PCM. **Not AAC**, which most MP4 files have: they are silent for now |
| Subtitles | WebVTT and SubRip, in files of their own |

There will be no decoder for H.264, HEVC, AV1 or VP9 on the processor: on machines without a decode queue they stay sound alone. What is interlaced or encrypted is refused, and so are 4:2:2, 4:4:4, 12 bits, and 10 in H.264.

## Use

Check out this repository next to [npkaudio](https://github.com/shaglama/npkaudio), [npkbus](https://github.com/shaglama/npkbus), [npkcompress](https://github.com/shaglama/npkcompress), [npkimg](https://github.com/shaglama/npkimg),
[npktext-bidi](https://github.com/shaglama/npktext-bidi) and [Nitpick](https://github.com/alternative-intelligence-cp/nitpick), and import its one public file by a relative path. This plays a film with its sound:

```nitpick
use "../../npkvideo/src/api/npkvideo_api.npk".*;
use "../../npkaudio/src/api/npkaudio_api.npk".*;

async func:watch = VideoStatus(int64:file, string:helper) {
    EngineConfig:c = raw engine_config(helper, "My player");                // npkaudio: the program that its scripts/build_driver.sh makes
    AudioEngine:e = raw audio_engine(@c);
    FilmHouse:house = raw film_house(1i64);                                 // as many films as are seen at once
    VideoStatus:said = VideoStatus.Ok;
    {
        drop audio_mixer(raw audio_shared(@e));                             // the threads of the sound, which end with this block
        drop audio_feeder(raw audio_shared(@e));
        drop audio_control(raw audio_shared(@e));
        drop film_worker(raw film_house_shared(@house), 0i64);              // and one for each film, which reads and decodes

        Film:film = raw film_open(@house, USUAL_FILM, file);                // a file or a pipe, which belongs to the film now
        FilmSound:sound = raw film_sound();
        bool:over = false;
        while (!over) unbounded {                                           // for every picture of the screen, here 60 in a second
            int64:now = raw time_of_machine();
            VideoTick:t = raw video_tick(now, now + 16667i64, 16667i64);    // when this one will be seen, and how far they are apart
            drop film_hear(@film, @sound, @e, @t);
            FilmPicture:p = raw film_show(@film, @t);
            if (p.fresh) { drop draw(raw film_pixels(@film), p.width, p.height); }      // yours: blue, green, red and 255, row after row
            FilmState:s = raw film_state(@film, now);
            said = s.status;                                                // Ok, or what is wrong with the file
            over = s.ended || (s.status != VideoStatus.Ok);
            relay (await sleep(raw duration_ms(15i64)));
        }
        drop film_silence(@sound, @e);
        drop film_close(@film);
        drop film_house_stop(@house);
        drop audio_stop(@e);
    }
    drop film_house_close(@house);
    drop audio_close(@e);
    pass said;
};
```

And this records a screen, as a Matroska file:

```nitpick
use "../../npkvideo/src/api/npkvideo_api.npk".*;

func:record = VideoStatus(int64:file, int64:width, int64:height, int64:pictures) never fails {
    Recorder:r = raw record_to(file, width, height);
    buffer:screen = buffer_new(4i64 * width * height);
    int64:k = 0i64;
    while (k < pictures) decreases (pictures - k) {
        drop copy_screen(screen[0i64...screen.len], k);                     // yours: blue, green, red and any fourth
        discard(raw record_picture(@r, screen[0i64...screen.len], 4i64 * width, k * 33333i64));     // at any times, in microseconds
        k = k + 1i64;
    }
    pass (raw record_end(@r, pictures * 33333i64));
};
```

None of the calls waits, and none fails. Times are microseconds.

| | |
| :--- | :--- |
| Films | `film_house`, `film_house_shared`, `film_worker`, `film_house_stop`, `film_house_close`; `film_open`, `film_close` |
| Pictures | `film_show`, `film_pixels`; `film_rest` says how long nothing will change; `film_size` for smaller ones |
| Going about | `film_play`, `film_seek` to a picture or to the last one that can be had at once, `film_step` to the next one |
| Sound | `film_sound`, `video_tick`, `film_hear`, `film_gain`, `film_choose_sound`, `film_silence` |
| What there is | `film_state`, `film_track`, `can_hear`; `sync_of` for how far picture and sound are apart |
| Decoders | `film_decoder`, `film_next_job`, `film_job_done`, `film_keeps`; `hard_shape`, `hard_references` |
| Subtitles | `subtitles_from`, `cues_at`, `next_cue_change` |
| Recording | `record_to`, `record_picture`, `record_end` |
| Single pictures | `yuv_to_bgra`, `scale_bgra`, `shown_size` |

What to know before relying on it:

- **A decoder of your own** gets films that are opened with `hardware: true`. Tell `film_decoder` that it is there, take jobs from `film_next_job` in the order in which they have to be decoded, and say `film_job_done`. Then `film_show`
  says which number is to be seen, and `film_keeps` which memory may not be used again yet. `tests/wp19_player.npk` has one made of code.
- **Out of a pipe** films can't jump, and an MP4 whose description comes last can't be read at all: `NeedsSeeking`. FFmpeg's `-movflags faststart` puts it first.
- **Large pictures** of Motion JPEG and QOI-Stream are made smaller before they get to you, if you say with `most_width` and `most_height` how large they have to be.
- **Limits**: pictures of 8,192 x 8,192, packets of 32 MiB, 64 tracks.
- **HDR** is said (`is_hdr`), and not changed: making it fit an ordinary screen is up to whoever draws it.
- **Subtitles** are texts with times, places and styles, and the direction of each line. Drawing them is npkgui's.

## Recordings

QOI-Stream keeps what has changed from one picture to the next, in tiles of 64 x 64 pixels, as images in the format QOI that are compressed once more with LZ4. Each pixel comes back as it was, and the same pictures give the same
file. It lies in a Matroska file as `V_NPK/QOISTREAM/1`. Other players don't know it; `src/pixels/qoi_stream.npk` describes it in ten lines.

## How it is tested

| | |
| :--- | :--- |
| Files | 38 films of FFmpeg with 4,884 packets, and 600 made here with 119,143, in tables, fragments and lacings of all kinds; 2,400 jumps; 15,000 damaged ones |
| Headers | All 515,425 numbers in the headers of 140 conformance streams and 54 of x264, x265, SVT-AV1 and libvpx next to FFmpeg, and the pictures that each is built on next to FFmpeg and dav1d; 1,000 damaged streams |
| The player | 72 films with 23.976 to 60 pictures in a second on screens with 50 to 144; 208 jumps in films of eleven kinds; a decoder that dies in the middle; 200 films opened and closed |
| Picture and sound | Two films at once with all threads, and the picture that is seen belongs to what is heard |
| Colours | All 2^24 of them by five formulas in both ranges: none is off by more than 1 of 255 |
| Subtitles | The files of web-platform-tests for WebVTT, and 300 of SubRip next to FFmpeg |
| Recordings | Every pixel comes back, and FFmpeg finds the same packets |
| Proofs | NIKOS: the functions that read bytes of files, the clock and the order of pictures do no undefined operation and read nothing outside, whatever they get |

[MILESTONES.md](roadmap/MILESTONES.md) has the numbers for each gate.

```sh
python3 tests/assets.py                 # conformance streams, into ~/.cache/npkvideo
python3 tests/suite.py --references     # FFmpeg as PyAV, numpy, Pillow
scripts/ci.sh                           # every gate
```

It needs Linux on x86-64, LLVM 20.1.8, a C compiler, Node.js, Python 3.14, and the repositories above. The proofs need NIKOS; without it `NPKVIDEO_ALLOW_NO_NIKOS=1` leaves them out.

| | |
| :--- | :--- |
| `src/api` | The file to import |
| `src/play` | Films: the worker, the clock, the order of pictures, sound, subtitles, and what happens when a decoder dies |
| `src/demux` | Files: MP4, Matroska, and the bytes of files and pipes |
| `src/bitstream` | The headers of H.264, HEVC, AV1 and VP9 |
| `src/pixels` | Colours, sizes, Motion JPEG, QOI-Stream, and the recorder |
| `src/contracts` | What all of them share |
| [Blueprint](research/NPKVIDEO-MASTER-BLUEPRINT.md) | The design, the interfaces that others rely on, the work packages and their acceptance tests |
| [Milestones](roadmap/MILESTONES.md) | Where it stands, and what was measured |

## License

Apache-2.0. See [LICENSE](LICENSE).
