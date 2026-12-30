# npkvideo

A video library for the [npkgui](https://github.com/shaglama/npkgui) stack, in [Nitpick](https://github.com/alternative-intelligence-cp/nitpick), without C libraries. It will play video files: containers and headers are read in Nitpick, and the pictures are decoded by the GPU through Vulkan Video.

**Planned.** Nothing here can be used yet. The [execution order](https://github.com/shaglama/npkgui/blob/main/roadmap/EXECUTION-ORDER.md) shows what comes before it.

## What it will do

- MP4, Matroska and WebM, read as untrusted input.
- H.264, HEVC, AV1 and VP9 through hardware decode queues; Motion JPEG and QOI streams in software.
- Presentation in step with the sound, exact seeking, subtitles.
- A recorder for lossless screen recordings.

It decodes through [npkvulkan](https://github.com/shaglama/npkvulkan), takes its clock from [npkaudio](https://github.com/shaglama/npkaudio), and uses [npkimg](https://github.com/shaglama/npkimg) for Motion JPEG.

## What's here

| | |
|---|---|
| [Blueprint](research/NPKVIDEO-MASTER-BLUEPRINT.md) | The design, the interfaces that others rely on, the work packages and their acceptance tests |
| [Phase 0](roadmap/PHASE0-CHECKLIST.md) | Where to begin |
| `src/seed` | Small programs that pin down the riskiest arithmetic of the plan |

`scripts/verify_seed.sh` builds the seed with `npkc`, runs it at `-O0` and `-O2`, and has NIKOS check it where that is installed. It
needs Linux on x86-64 and LLVM 20.1.8.

## License

Apache-2.0. See [LICENSE](LICENSE).
