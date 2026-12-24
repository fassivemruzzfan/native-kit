# Native encoder fallback gate (macOS 14+)

Run `make test-media-intel` on a native Intel Mac with Command Line Tools,
Python 3 and FFmpeg/ffprobe (including libx264). No Blood bootstrap, WebKit
session, display or hardware encoder is needed. On any supported Mac,
`make test-media` runs the portable retry-policy cases; the x86_64 build
additionally runs real software encodes. It is also part of `make test`.

The standalone driver compiles the same private encoder implementation as
the kit. It checks hardware-only selection, software-only selection, optional
speed settings, returning vs throwing encoders, bounded retries, distinct
temporary files, cleanup, invalid arguments and non-replacing publication
(including another writer winning the race). Failure injection lives only in
the test executable and does not add an SDK option or alter the release binary.
On x86_64 it deliberately denies the hardware attempt, then uses real
AVFoundation/VideoToolbox software H.264 and HEVC. FFmpeg independently
decodes both files and checks stream layout, dimensions, count and contents
of every frame. Errors and unsupported software encoders fail the gate.

The full `make verify` remains necessary: it exercises unmodified automatic
selection, audio/video, MCP, adapters and SDK consumers. A passing software
test does not certify hardware acceleration; record `hardware: true` on an
Intel Mac with the relevant hardware encoder to claim that path. An Intel
macOS 15 (or later) pass does not substitute for a native Sonoma 14.x run.

Apple's [RequireHardware](https://developer.apple.com/documentation/videotoolbox/kvtvideoencoderspecification_requirehardwareacceleratedvideoencoder)
requires accelerated encoding; [EnableHardware](https://developer.apple.com/documentation/videotoolbox/kvtvideoencoderspecification_enablehardwareacceleratedvideoencoder)
set to false prohibits it. The software attempt omits hardware-only hints.

### CI-only decoder dependencies

On the hosted x86_64 Macs, `tests/ci/media-tools/install.py` uses 74 SHA-256-pinned conda-forge archives (about 74 MiB compressed), plus a separately pinned micromamba bootstrap. All downloads are verified before an offline install into the runner's temporary directory. Only wrappers for `ffmpeg` and `ffprobe` are added to later steps' PATH. The helper checks versions, encodes a real libx264 clip, identifies it with ffprobe and decodes it before the kit's tests begin. No codec binaries or conda environment are distributed in the SDK or compiler. Local `make test-media-intel` and `make verify` still use FFmpeg on your own PATH. A cross-platform archive check (`python3 tests/ci/media-tools/install.py --verify-downloads DIR`) checks bytes only, not macOS runtime behavior.
