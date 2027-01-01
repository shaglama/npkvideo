# What was measured

The numbers behind the gates of the [blueprint](../research/NPKVIDEO-MASTER-BLUEPRINT.md), section 6, on 2027-01-01, with PyAV 19.2.0 and its FFmpeg, dav1d, numpy 2.6.0 and Pillow 13.0.0 on Linux 7.0. Each is asserted by the test that is named;
`tests/check_npkvideo_plan.py` compares the list of gates with the blueprint. No decoder of a graphics card has been tried: the connection to Vulkan Video isn't written, and the gates that need it say so. In the tests of the player FFmpeg or a decoder made of code
decodes.

| Gate | Result | Test |
| :--- | :--- | :--- |
| `AT-VID-01`, `AT-VID-02` | Every file compiles with `--extra-picky=no-wildx`. NIKOS: eight harnesses for the functions that read bytes of files, for the clock and for the order of pictures, 5,939 checks, and the seed, all `SAFE`. No function of a whole program works with floating point | all, `wp28_proofs.py`, `check_npkvideo_plan.py` |
| `AT-VID-03`, `AT-VID-04`, `AT-VID-05`, `AT-VID-06` | 38 films of FFmpeg with 4,884 packets, each read whole and in pieces; 600 files made here with 119,143 packets, in tables, fragments and lacings of all kinds; 2,400 jumps. From a pipe 20 films are the same and 18 are refused. 52 files that are wrong in one way are called what they are | `wp04_files.py` |
| `AT-VID-07`, `AT-VID-08`, `AT-VID-09`, `AT-VID-25` | 140 conformance streams and 54 of x264, x265, SVT-AV1 and libvpx: 515,425 numbers in the headers of 15,589 packets are those that FFmpeg reads. 15 streams are refused, for their profile or their depth. 512 tiles of an AV1 picture pass, 1,024 don't | `wp07_headers.py` |
| `AT-VID-10` | Of 40 streams 157 pictures were taken out: the 405 others that are built on one of them are noticed, and no other | `wp07_headers.py` |
| `AT-VID-11`, `AT-VID-12`, `AT-VID-13`, `AT-VID-26` | Still to come, with the connection to Vulkan Video (`WP-VID-10`, `WP-VID-11`), on a machine with a decode queue | |
| `AT-VID-14`, `AT-VID-15` | Deferred, with V4L2 (`WP-VID-12`) | |
| `AT-VID-16` | All colours of 8 bits by five formulas in both ranges: 99.8 to 99.99 % exact, and none off by more than 1. 400 pictures in all forms with 8 and 10 bits, 600 sizes. A picture of 3840 x 2160 takes three to five times as long as copying it does | `wp14_pixels.py`, `wp27_bench.py` |
| `AT-VID-17` | Six recordings with 497 pictures come back as they were, and FFmpeg finds the same packets; 12 films in Motion JPEG with 144 images are what libjpeg makes of them | `wp14_pixels.py` |
| `AT-VID-18` | 517 sequences of pictures, with room for 0 to 31 that wait | `wp17_clock.py` |
| `AT-VID-19` | 72 films with 23.976 to 60 pictures in a second on screens with 50 to 144. With all threads, two films at once and their sounds, on a busy machine: the right picture at 99.7 % of all times or more, and none left out. What the machine has disturbed is tried again | `wp19_player.py`, `wp21_live.py` |
| `AT-VID-20` | The 40 files of web-platform-tests for WebVTT, 78 texts with marks; 300 files of SubRip with 6,494 texts | `wp18_subtitles.py` |
| `AT-VID-21` | Each of these tests runs at `-O0` and at `-O2`, and compares the two | all |
| `AT-VID-22` | 163,051 sequences of events. A decoder made of code dies in the middle of films in five forms: the sound goes on, and the picture comes back where it is. With a real driver: still to come, with `WP-VID-11` | `wp17_clock.py`, `wp19_player.py` |
| `AT-VID-23` | 200 films opened and closed: always 4 files open, and 48 pages of memory more at the end than at the beginning | `wp19_player.py`, `wp21_live.py` |
| `AT-VID-24` | 15,000 damaged files, 1,000 damaged streams with 209,433 answers, 24,000 damaged subtitles, 50,000 damaged images; 355,454 answers of films that are damaged to orders that make no sense | `wp04_files.py`, `wp07_headers.py`, `wp14_pixels.py`, `wp18_subtitles.py`, `wp19_player.py` |
| `AT-VID-27` | 208 jumps in each of eleven kinds of films, with 2,067 to 2,909 pictures for the decoder | `wp19_player.py` |

## Found on the way

- FFmpeg writes the order count of a picture of H.264 that makes all others be forgotten as it was before, and not as 0. The tests know that.
- FFmpeg throws away what it hasn't shown yet when a stream of HEVC begins anew, for a stream may ask for that. A player shows everything when its time comes.
- The syntax of AV1 allows 4,096 tiles in a picture. Here more than 512 are refused, and now there is a test that says so: the code let them pass until this table was written.

## Milestones

Files, headers, the player, its sound, subtitles and recordings are there. The decoder that runs on the graphics card is the next one: section 3.13 of the blueprint says what it needs of `npkvulkan`.
