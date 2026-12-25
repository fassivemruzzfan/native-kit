# Preparing an Intel Mac on Sonoma 14.8.2

The primary runtime target is **Intel macOS 14.8.2 (23J126)**. Leave that machine on this version for qualification. Four numbers mean different things: the running OS, the host OS supported by Xcode, the SDK shipped with Xcode, and the deployment target recorded in each binary.

* **Apple tools:** [Apple's compatibility table](https://developer.apple.com/xcode/system-requirements/) lists **Xcode 16.2** as the last full Xcode release that runs on Sonoma 14.8.2. It ships the **15.2 SDK** and Swift 6.0, which supports Swift 5 language mode. Xcode 16.3 requires Sequoia 15.2. Both kit manifests request Swift tools 5.9 and macOS 14. The deployment floor stays 14.0. Do not hunt for an SDK branded “14.8.2”: the patch number belongs to the runtime, not an Xcode SDK. The [separate 14.0 import audit](SONOMA-AUDIT.md) is optional for this point-release qualification.
* **Xcode vs standalone CLT:** [Apple's command-line tools guidance](https://developer.apple.com/documentation/xcode/installing-the-command-line-tools) distinguishes the standalone package from full Xcode. A full Xcode 16.2 install from Apple is the most reproducible baseline. An already-installed compatible CLT can be tried without `xcodebuild`; it must pass the same SDK/link/SwiftPM tests. Do not assume a CLT version merely because the OS or a developer directory has a familiar name. The official Xcode host-version table is not a standalone CLT support matrix.
* **Node:** Use an official **darwin-x64 Node 24** distribution with its matching `include/node` headers. [Node's support notes](https://nodejs.org/en/blog/migrations/v22-to-v24) specify a 13.5 minimum for official macOS binaries. The Xcode 16.1 minimum mentioned there is for **building Node itself**, not for running the prebuilt Node binary. If your Node installation separates the headers, set `NODE_INCLUDE` to the folder containing `node_api.h` and `node_version.h` for exactly that Node patch version.
* **Rust, Python and FFmpeg:** Native Intel Rust **1.85+** with its standard library (see [Rust's Apple target notes](https://doc.rust-lang.org/rustc/platform-support/apple-darwin.html)); **Python 3.9+** with the standard library for the full gate; `git`, `make`, `jq`, and the Apple command-line tools. `ffmpeg` and `ffprobe` are **test tools**, not consumer SDK dependencies. They must provide lavfi, H.264 (libx264), AAC, and MP4 decoding/probing. The locked Intel test tools can be used instead of relying on an available Homebrew bottle.
* **Apple framework declarations:** The SDK's Swift example uses [NSApplication.activate()](https://developer.apple.com/documentation/appkit/nsapplication/activate%28%29), available starting in macOS 14.0. The runtime uses [WebKit's identifier-based data store](https://developer.apple.com/documentation/webkit/wkwebsitedatastore/init%28foridentifier%3A%29), likewise starting in 14.0. The [VideoToolbox speed preference](https://developer.apple.com/documentation/videotoolbox/kvtcompressionpropertykey_prioritizeencodingspeedoverquality) starts in macOS 11.0. Declared availability does not establish behavior in Sonoma's WebKit/encoder or imply working hardware acceleration.

For an **already installed** Xcode, choose it for a single shell rather than changing the system setting, e.g.:

```sh
export DEVELOPER_DIR=/Applications/Xcode_16.2.app/Contents/Developer
xcrun --sdk macosx --show-sdk-version
xcrun --sdk macosx --show-sdk-build-version
```

Adjust the app path to the real installation or omit the variable to keep the existing selected developer directory. If the test codecs are not already installed, the following is an **optional, explicit download** of the repository's SHA-256-pinned Intel test-only tools into a new temporary directory; it installs nothing system-wide. Keep that temporary directory alive through the full test.

```sh
media_work=$(mktemp -d "${TMPDIR:-/tmp}/bnk-media.XXXXXXXX")
RUNNER_TEMP="$media_work" python3 tests/ci/media-tools/install.py --bin-dir-file "$media_work/bin-dir"
export PATH="$(cat "$media_work/bin-dir"):$PATH"
```

Run the offline prerequisite check from the kit checkout. The report path must not already exist:

```sh
python3 -B compiler/check_sonoma_toolchain.py --report toolchain-probes.json
```

It validates the *selected* Apple SDK; compiles and links every Objective-C source declared by `runtime/package.blood` with its real frameworks, zlib and libm; runs an actual host buffer round trip; and builds/runs a dependency-free SwiftPM/SwiftUI/WebKit probe. It also compiles the real Rust embed sample to metadata (not a linked Blood client), checks matching Node headers by compiling/loading an addon from a `.mts` entry point, and encodes/probes/decodes a short H.264/AAC fixture. It does not install anything, touch system configuration, open a browser, or run a Blood compiler. A pass gets you to the expensive checks; it is **not** proof of a working compiler, real web rendering, or a complete port.

Only the complete exact-host qualifier (bootstrap, installed compiler, SDK package, client and runtime suites in a logged-in GUI session) can establish the point-release claim. A hosted macOS 15 Intel run with Xcode 16.2 is useful toolchain evidence **only**.
