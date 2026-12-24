# Verify the macOS 14.0 Intel import boundary

A binary built with `MACOSX_DEPLOYMENT_TARGET=14.0` can still import something that did not exist on the first Sonoma release. Running that binary on Intel macOS 15 does not settle the question. These are **three different checks**:

1. `python3 compiler/audit_sonoma.py --inspect FILE ...` inventories actual x86_64 slices, minimum OS, dependencies, imports, and individual static-archive members. It is not an SDK-availability check.
2. `--sdk` checks link-time symbol availability for those files using the **exact macOS 14.0 SDK**. Supply an Xcode 15.0-series SDK obtained directly from [Apple Developer Downloads](https://developer.apple.com/download/all/?q=Xcode%2015.0). The program neither downloads nor redistributes SDKs. It checks the SDK version, canonical name, supported architecture and the final SDK build, **23A334**, rather than trusting the directory name. A beta SDK can report the same version and canonical name. These checks detect accidental version mixups, not forged metadata.
3. A full native test on a real **Intel macOS 14.0** host must still run the compiler bootstrap, compiler tests, SDK package/client tests and runtime/availability fallback paths. Archive the actual `sw_vers` and architecture. Later 14.x and 15.x runs are useful additional evidence, not substitutes for 14.0.

## Example on a Mac with the exact SDK and built outputs

Apple's [Xcode support matrix](https://developer.apple.com/xcode/system-requirements) lists the macOS 14.0 SDK with Xcode 15.0.x; 15.1 and 15.2 already carry 14.2. Xcode 15.0.x officially runs on Ventura 13.5 through Sonoma 14.x. [Apple's Xcode resources](https://developer.apple.com/xcode/resources/) explain how to obtain older Xcode or Command Line Tools with an Apple Account. Use a previously authorized installation, or obtain the genuine release directly from Apple on an authorized Mac. Do not put SDK files or credentials in the repository or public CI artifacts. To inspect Apple tools without changing any system-wide selection:

```sh
DEVELOPER_DIR=/Applications/Xcode_15.0.app/Contents/Developer xcrun --sdk macosx --show-sdk-version        # 14.0
DEVELOPER_DIR=/Applications/Xcode_15.0.app/Contents/Developer xcrun --sdk macosx --show-sdk-build-version  # 23A334
```

The SDK build is not the Xcode build or host macOS build. [Chromium's recorded Xcode 15.0 toolchain](https://chromium.googlesource.com/chromium/src/+/041e2b44b5139de8075e73aa659937a281cd83b5/build/mac_toolchain.py) independently identifies the final SDK build. The [standard GitHub Intel runner inventory](https://github.com/actions/runner-images/blob/main/images/macos/macos-15-Readme.md#installed-sdks) currently starts its full-Xcode SDK list at macOS 15.0. A runner label or a `MacOSX14.sdk` symlink is not evidence that the exact SDK exists.

Apple command-line tools and Python 3.9+ are required. `DEVELOPER_DIR` may identify a distinct installed Xcode. MacOSX14.4.sdk, 14.5.sdk, etc. are not substitutes even with the deployment target set to 14.0. Adjust the install root for your build; do NOT omit missing promised products to manufacture a green result.

```sh
SDK14=/Applications/Xcode_15.0.app/Contents/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX14.0.sdk
INSTALL="${RUNNER_TEMP:?}/native-kit-compiler/install"
python3 compiler/audit_sonoma.py --sdk "$SDK14" \
  "$INSTALL/blood" "$INSTALL/blood-dev" build/bnk build/libbnk.dylib \
  build/bnk.node build/abi build/embed build/background \
  dist/BloodNativeKit/CBloodNativeKit.xcframework/macos-x86_64/libCBloodNativeKit.a
```

Also pass the installed compiler's native seed and built Swift/C/other client executables when retained. Supply a local dylib exactly once for every `@rpath` provider; there is no ambient search of the host's libraries. An install name referencing a developer's absolute Homebrew path is not an OS provider. Fix unexpected paths or package the dependency relocatably, then rerun. The Apple SDK check can run on a Mac with either CPU because its linker targets Intel; that does not constitute an Intel runtime test.

**What is checked.** The inspector combines undefined nlist symbols with chained-fixup imports and classic dyld bind, weak-bind and lazy-bind streams, maintaining the original library ordinal. In SDK mode the Apple linker must bind each strong **and weak** import against its declared SDK stub (including supported re-exports), or to its explicitly supplied local provider. The generated probe image's actual bindings are inspected again, so a same-named symbol in a different library does not suffice. Node-API names dynamically furnished by the Node host are identified only on a `.node` input; they must be exercised by the real Node adapter tests. Other unresolved namespaces or unsupported formats fail closed. Every Intel member of the archive needs acceptable deployment metadata and all members are force-linked against its generated module map dependencies before auditing the resulting dylib.

**Limits.** This is deliberately strict: an optional weak symbol absent from 14.0, a private self/weak namespace without a visible definition, or an unusable stub can produce a failure rather than an unsupported compatibility claim. Objective-C selectors, lookups through `dlsym`, actual load-path search order, optional code paths, host Node exports, processor-instruction choices and OS behavior are **not** proven. A clean check also does not audit files you did not pass to it.

**Tester controls.** Run `python3 compiler/audit_sonoma.py --self-test` and `python3 compiler/test_audit_sonoma.py -v`. On Linux the latter expects LLVM's `llvm-mc`, `ld64.lld` and `llvm-ar` in PATH or a directory set by `LLVM_BIN`. It generates real x86_64 Mach-O files but uses deliberately **invented** two-version stubs, not an Apple SDK and not a substitute for step 2. Negative controls cover a symbol available only in the wrong provider, the wrong SDK, a missing local dylib, a wrong architecture and an unavailable import in an otherwise-unused archive member. Do not publish SDK files or label fixtures as product builds.

See [Apple's Xcode 15 release notes](https://developer.apple.com/documentation/xcode-release-notes/xcode-15-release-notes), [Apple dyld's Mach-O binding model](https://github.com/apple-oss-distributions/dyld/blob/main/other-tools/dyld_info.cpp) and [Apple ld's two-level namespace and re-export options](https://github.com/apple-oss-distributions/ld64/blob/main/doc/man/man1/ld-classic.1).
