# Intel macOS compiler bootstrap

Native-kit uses the entire upstream [Blood](https://github.com/anomalyco/blood) compiler pinned at
`932e591be5ac93db64bb9fdc52c7ca8322485431`, not a replacement parser or a shim for native-kit's language subset.
Upstream's own seed manifest pins its release bootstrap (v0.0.22). The bootstrap script fetches that exact
source revision, applies this repository's compiler patches in lexical order and validates the seed
archive against upstream's SHA-256 manifest. A verified seed builds the patched compiler for its native
host before using the patched cross target.

Each IR/seed transfer includes a compiler-source receipt recording the upstream revision, the
ordered SHA-256 of every port patch, and the actual Git tree ID after applying those patches.
The receiving script checks the receipt against this native-kit checkout before invoking the
transferred code. The native build also checks the prepared tree. Use the same compiler patch
set on both machines; rebuild transfers made before receipts existed. The published compiler
keeps this receipt at `share/native-kit/compiler-source.json`. It identifies declared source
inputs, not a signature, reproducible binary hash, or replacement for trusting the producer.

The [Intel workflow](../.github/workflows/intel.yml) uses free standard public-repository GitHub-hosted
runners. Its default route emits portable LLVM IR on Linux x86_64 (16 GiB standard runner); the same
workflow can be manually dispatched with `arm-cross` to compile a native Apple Silicon stage1 and then
cross-build an x86_64 Mach-O. The ARM label only has 7 GiB; the optional route may exceed that capacity.
If a full Linux seed build exhausts memory, the optional linux-ir-low-memory workflow dispatch route
uses the guarded disposable host-only projection documented in [host-projection](host-projection/README.md).
The native compiler self-build, tests, std-store and final release always use the original full source.
Both routes run the resulting seed on a real Intel macOS runner to rebuild the compiler, seal a matching
standard-library store, build the companion `blood-dev`, and run a clean-room compiler app plus all
upstream native-kit `make verify` gates. Download the tested compiler and SDK from the workflow's artifacts
only once all required jobs are green. The artifact contains the SDK ZIP, compiler tarball
`blood-X.Y.Z-macos-x86_64.tar.gz` (the name expected by upstream toolchain installation)
and `SHA256SUMS.txt` together at the top level. Verify the checksums before extracting.
These are fork build artifacts, not an officially published upstream Intel release; the
unmodified upstream install/update URL does not supply them.

### Install the downloaded compiler on an Intel Mac

Requires native x86_64 macOS 14+, Xcode Command Line Tools and Python 3.8+. Download the
completed workflow's artifact from the fork you trust; extract the outer GitHub artifact ZIP
and run the following in that folder (replace `X.Y.Z` with the filename's version):

```sh
shasum -a 256 -c SHA256SUMS.txt
mkdir -p "$HOME/.local/opt"
python3 install-intel.py blood-X.Y.Z-macos-x86_64.tar.gz "$HOME/.local/opt/blood-intel-X.Y.Z"
export PATH="$HOME/.local/opt/blood-intel-X.Y.Z:$PATH"
blood --version
```

The local installer never downloads anything, requires no sudo, keeps `std-store` beside the
binaries, refuses an existing destination and changes no shell configuration. It validates the
checksum, checks Mach-O architecture and signatures, runs the compiler against its bundled
standard library, and only then atomically publishes the new directory. Use `--sha256 HEX` to
pin a digest obtained independently instead of the adjacent manifest. A checksum in the same
download catches corruption; it does **not** authenticate a publisher. To upgrade, install a
verified archive into a *new* versioned directory and update your PATH. No network updater or
upstream Intel release is assumed.

### Build from source

#### Rebuild on an Intel Mac

If you have a trusted Intel compiler archive from this port and its adjacent
`SHA256SUMS.txt`, you can build the next seed locally. This works across
patch changes at the same upstream revision. It needs Git access to the pinned
Blood source, Python 3 and the Apple command line tools. Use a new work
directory outside the checkout.

```sh
bash compiler/bootstrap.sh seed-intel /path/to/blood-0.0.22-macos-x86_64.tar.gz /tmp/blood-seed
(cd /tmp/blood-seed/transfer && shasum -a 256 -c SHA256SUMS.txt)
```

The installer checks the archive and probes the compiler in a private directory.
`HOST-SHA256SUMS.txt` records the build tool and its upstream revision. The
build uses the current patches, a new database and the standard library from
source. It signs the new executable locally and packs it with its own source
receipt. Feed `/tmp/blood-seed/transfer/blood-x86_64.tar.gz` to the native
stage below or directly to the [Sonoma qualifier](SONOMA-14.8.2.md).
Keep the original archive and checksum with the build log for provenance.
The local seed is an intermediate compiler. Only the full qualification
command runs the release checks.

#### Bootstrap from another machine

For a local Apple Silicon system running macOS 15+ with Xcode/CLT, Python 3.8+, Git and jq:

```sh
bash compiler/bootstrap.sh cross-arm /tmp/blood-arm-stage
# Copy both /tmp/blood-arm-stage/transfer files to your Intel Mac.
```

Alternatively on a Linux x86_64 system with Git, clang, jq, Python 3.8+ and tar:

```sh
bash compiler/bootstrap.sh emit-linux /tmp/blood-linux-stage
# Copy both /tmp/blood-linux-stage/transfer files to your Intel Mac.
# Then execute this on Intel macOS, not Linux:
bash compiler/bootstrap.sh link-ir /path/to/blood-x86_64-ir.tar.gz /tmp/blood-linked
```

**Standalone LLVM IR bundles.** Run `sh ./bootstrap.sh` inside a trusted
`blood build --emit-ir` export. For a macOS target on a real Mac, newly emitted
scripts keep a nonempty `SDKROOT` or ask the active Xcode/Command Line Tools
for its macOS SDK before compiling. This also works when `CC` names the
absolute Xcode clang executable. On a non-Mac cross host the script never
invokes `xcrun`; provide your cross toolchain and SDK as usual. The SDK path is
not the deployment version or evidence that a program ran on macOS 14.8.2.
For older already-exported bundles, on the Mac use:

```sh
SDKROOT="$(xcrun --sdk macosx --show-sdk-path)" CC="$(xcrun --find clang)" sh ./bootstrap.sh
```

#### Self-build on the Intel Mac

On the Intel Mac, with Xcode/CLT, Python 3.8+, Git and jq, set the path below to the seed archive from
`seed-intel`, `cross-arm` or `link-ir`. Keep its SHA256SUMS.txt in the same directory.
Choose a trusted producer because the archive contains executable compiler code.

```sh
bash compiler/bootstrap.sh native /path/to/blood-x86_64.tar.gz /tmp/blood-intel-stage
export BLOOD=/tmp/blood-intel-stage/install/blood
export BLOOD_STD_STORE=/tmp/blood-intel-stage/install/std-store
export MACOSX_DEPLOYMENT_TARGET=14.0
export BLOOD_CPU=generic
make verify
```

All WORK directories must be fresh/empty. For subsequent runs use different directories. For distribution,
keep the patched compiler binary and its own std-store together. Compiler licenses and third-party
notices, upstream compiler skill and API signatures, README, and migration data are included.
The Intel workflow re-extracts the actual release archive, checks signatures and the sealed standard
library outside the checkout, and runs upstream’s real TOML package checks, native and VM tests,
and warm-cache assertions before uploading it.

The Intel SDK package gate requires every public `bnk_`/`blood_` declaration in
its generated C header to be exported from the dylib and defined by an actual
object in the XCFramework archive. A matching copy of the header or a symbol
named only in an import does not count. This checks the symbol surface, not
calling conventions or behavior; the extracted native client tests still run.
The [earlier Devin build at `461a6746`](https://github.com/fassivemruzzfan/native-kit/actions/runs/51776925822/job/160079300884)
ran its released clients on Intel macOS 26.7.3. Its SDK ZIP
(`d5084f41ba70b616cad1ed8e1dbf1055912a3cbc5c238cb5ec6cbc7f5ba4d8a0`)
has all 10 current declarations in both libraries and 47 static members. It is
not an execution receipt for the current branch or for Sonoma 14.8.2.

**Verification scope.** GitHub retired its macOS 14 hosted runner in November 2026
([official notice](https://github.com/actions/runner-images/issues/13518)).
Automatic builds use `macos-26-intel`. Manual runs can also select `macos-15-intel`.
Both jobs test native Intel execution and verify Mach-O architecture and macOS 14.0
deployment metadata. To verify a specific Sonoma version, run the same native scripts
and Native Kit integration suite on an Intel Mac running that version.
The AR/IR/cross-build receipt alone is not the native-runtime proof. No private secrets or self-hosted
runners are used on untrusted public PRs.
