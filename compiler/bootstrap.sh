#!/usr/bin/env bash
# Rebuild the complete upstream Blood compiler with this fork's portability patches.
# Never executes an ARM binary on Intel or a cross-built Intel binary on ARM.
set -euo pipefail
export LC_ALL=C
here=$(cd "$(dirname "$0")" && pwd -P)
readonly REV=932e591be5ac93db64bb9fdc52c7ca8322485431
readonly UPSTREAM=https://github.com/anomalyco/blood.git
die() { printf 'bootstrap: %s\n' "$*" >&2; exit 1; }
usage() {
    cat >&2 <<'USAGE'
Usage:
  bash compiler/bootstrap.sh cross-arm WORK
     Apple Silicon macOS 15+: verified upstream seed -> patched host compiler
     -> x86_64 Darwin 14.0 seed, at WORK/transfer/blood-x86_64.tar.gz.
  bash compiler/bootstrap.sh emit-linux WORK
     Linux x86_64: verified upstream seed -> patched host compiler -> portable
     Intel Darwin 14.0 IR archive, at WORK/transfer/blood-x86_64-ir.tar.gz.
  bash compiler/bootstrap.sh link-ir IR_ARCHIVE WORK
     Intel macOS 14+: link transferred IR into a seed at
     WORK/transfer/blood-x86_64.tar.gz.
  bash compiler/bootstrap.sh seed-intel COMPILER_ARCHIVE WORK
     Intel macOS 14+: use a trusted, checksummed Intel compiler package to
     compile a new seed from this checkout's patches, in WORK/transfer/.
  bash compiler/bootstrap.sh native SEED_ARCHIVE WORK
     Intel macOS 14+: seed -> self-build -> seal std store -> run clean-room
     compiler tests and install Blood + blood-dev at WORK/install.
Every WORK is a new/empty directory so no prior object cache can pass a test.
USAGE
    exit 2
}
# Explicitly avoid developer caches and injected git credentials. As upstream,
# build-from-source seed downloads use the SHA-256 checks in seed.json.
export BLOOD_STD_STORE=0 BLOOD_OBJ_CACHE=0
export BLOOD_THREADS=${BLOOD_THREADS:-1} BLOOD_JOBS=${BLOOD_JOBS:-1}
export BLOOD_LTO=off COPYFILE_DISABLE=1
unset BLOOD_PGO_GENERATE BLOOD_PGO_USE LLVM_PROFILE_FILE BLOOD_QUERY_V2 B2_QUERY_V2
new_work() {
    mkdir -p "$1"
    work=$(cd "$1" && pwd -P)
    [[ -z "$(ls -A "$work")" ]] || die "work directory must be empty: $work"
}
intel_host() {
    [[ "$(uname -sm)" = "Darwin x86_64" ]] || die "needs native Intel macOS"
    [[ "$(sysctl -in sysctl.proc_translated 2>/dev/null || true)" != 1 ]] || die "Rosetta is not a native Intel host"
    osver=$(sw_vers -productVersion)
    [[ "${osver%%.*}" -ge 14 ]] || die "macOS 14 or newer is required"
    printf 'native host: %s %s\n' "$(uname -sm)" "$osver"
    export MACOSX_DEPLOYMENT_TARGET=14.0 BLOOD_CPU=generic
    # Calling the absolute Xcode clang executable does not establish an SDK
    # automatically. Without its sysroot even libSystem aliases such as -lm
    # can be missing at the last link after hundreds of successful objects.
    SDKROOT=$(xcrun --sdk macosx --show-sdk-path) || die "cannot resolve macOS SDK"
    [[ -d "$SDKROOT" && -r "$SDKROOT/usr/lib/libSystem.tbd" ]] || die "invalid macOS SDK: $SDKROOT"
    export SDKROOT
    printf 'native macOS SDK: %s\n' "$SDKROOT"
}
source_receipt() {
    local action=$1 file=$2; shift 2
    python3 -B "$here/source-receipt.py" "$action" --patches "$here/patches" --upstream "$REV" "$@" "$file"
}
prepare_source() {
    src="$work/source"
    mkdir "$src"
    git -C "$src" init -q
    git -C "$src" remote add origin "$UPSTREAM"
    GIT_TERMINAL_PROMPT=0 git -C "$src" fetch --quiet --depth=1 --no-tags origin "$REV"
    git -C "$src" checkout --quiet --detach FETCH_HEAD
    [[ "$(git -C "$src" rev-parse HEAD)" = "$REV" ]] || die "source pin drifted"
    shopt -s nullglob
    patches=("$here"/patches/*.patch)
    [[ ${#patches[@]} -ge 2 ]] || die "missing compiler portability patches"
    for patch in "${patches[@]}"; do
        printf 'Apply %s\n' "${patch##*/}"
        git -C "$src" apply --index --check "$patch"
        git -C "$src" apply --index "$patch"
    done
    source_receipt write "$work/COMPILER-SOURCE.json" --tree "$(git -C "$src" write-tree)"
    (cd "$src" && sh tools/stage-bootstrap-ws.sh "$work/bootstrap-ws")
    boot="$work/bootstrap-ws"
}
build_host_compiler() {
    # A seed from a previous release cannot be assumed to implement the x64
    # port. First build the patched compiler for its own native host.
    local platform=$1
    local seed="$work/seed"
    unset MACOSX_DEPLOYMENT_TARGET BLOOD_CPU
    (cd "$src"; BLOOD_RELEASE_REPO=anomalyco/blood BLOOD_SEED_DIR="$seed" GITHUB_PATH= GH_TOKEN= GITHUB_TOKEN= bash .github/release/seed.sh "$platform")
    "$seed/blood" --version
    local host_source="$boot"
    if [[ $platform == linux-x86_64 && ${BLOOD_HOST_PROJECTION:-0} == 1 ]]; then
        local helper="$here/host-projection"
        bash "$helper/build-scanner.sh" "$src" "$work/parser"
        local scanner="$work/parser/blood-source-scan"
        python3 -B "$helper/test-projection.py" "$scanner"
        python3 -B "$helper/project-host.py" --scanner "$scanner" \
          --source "$boot" --out "$work/linux-host-seed-ws" \
          --receipt "$work/host-projection.json.gz"
        python3 -B "$helper/verify-full.py" "$boot" "$work/host-projection.json.gz"
        host_source="$work/linux-host-seed-ws"
    fi
    (cd "$host_source" && "$seed/blood" --db "$work/host-db" build --dev blood.drive.main -o "$work/blood-host")
    "$work/blood-host" --version
    if [[ $host_source != "$boot" ]]; then
        python3 -B "$here/host-projection/verify-full.py" "$boot" "$work/host-projection.json.gz"
    fi
}
pack_seed() {
    local bin=$1 receipt=$2
    mkdir "$work/transfer"
    mkdir "$work/seed-payload"
    cp "$bin" "$work/seed-payload/blood"
    chmod +x "$work/seed-payload/blood"
    bash "$here/verify-macho.sh" "$work/seed-payload/blood"
    printf '%s\n' "$REV" > "$work/seed-payload/UPSTREAM_REV"
    cp "$receipt" "$work/seed-payload/COMPILER-SOURCE.json"
    # Keep executable mode intact across Actions artifact uploads.
    tar -C "$work/seed-payload" -czf "$work/transfer/blood-x86_64.tar.gz" blood UPSTREAM_REV COMPILER-SOURCE.json
    (cd "$work/transfer" && shasum -a 256 blood-x86_64.tar.gz > SHA256SUMS.txt)
}
verify_seed_archive() {
    local arc=$1
    local parent
    parent=$(cd "$(dirname "$arc")" && pwd -P)
    arc="$parent/$(basename "$arc")"
    [[ -f "$arc" && -f "$parent/SHA256SUMS.txt" ]] || die "archive or SHA256SUMS.txt is missing"
    local expected actual
    expected=$(awk -v name="$(basename "$arc")" '$2 == name {print $1}' "$parent/SHA256SUMS.txt")
    [[ "$expected" =~ ^[0-9a-f]{64}$ ]] || die "missing or ambiguous archive hash"
    actual=$(shasum -a 256 "$arc" | awk '{print $1}')
    [[ "$actual" = "$expected" ]] || die "archive hash mismatch"
    archive="$arc"
}
[[ $# -ge 2 ]] || usage
case "$1" in
    cross-arm)
        [[ $# -eq 2 ]] || usage
        [[ "$(uname -sm)" = "Darwin arm64" ]] || die "cross-arm needs native Apple Silicon macOS"
        [[ $(sw_vers -productVersion | cut -d. -f1) -ge 15 ]] || die "the upstream ARM seed needs macOS 15+"
        new_work "$2"
        prepare_source
        build_host_compiler macos-arm64
        export MACOSX_DEPLOYMENT_TARGET=14.0 BLOOD_CPU=generic
        # Release path uses upstream LLVM cross backend. Do not use native
        # --dev backend for cross architecture.
        (cd "$boot" && "$work/blood-host" --db "$work/cross-db" build --target macos-x64 --opt 1 blood.drive.main -o "$work/blood-x86_64")
        pack_seed "$work/blood-x86_64" "$work/COMPILER-SOURCE.json"
        ;;
    emit-linux)
        [[ $# -eq 2 ]] || usage
        [[ "$(uname -sm)" = "Linux x86_64" ]] || die "emit-linux needs Linux x86_64"
        new_work "$2"
        prepare_source
        build_host_compiler linux-x86_64
        export MACOSX_DEPLOYMENT_TARGET=14.0 BLOOD_CPU=generic
        (cd "$boot" && "$work/blood-host" --db "$work/emit-db" build --emit-ir --target macos-x64 blood.drive.main -o "$work/ir")
        grep -qx 'target: x86_64-apple-darwin' "$work/ir/MANIFEST.txt"
        grep -E '^cflags:.*--target=x86_64-apple-macosx14\.0([. ]|$)' "$work/ir/MANIFEST.txt"
        grep -Eq '^[0-9]{4}-[^ ]+\.ll [0-9]' "$work/ir/MANIFEST.txt"
        test -s "$work/ir/bootstrap.sh"
        printf '%s\n' "$REV" > "$work/ir/UPSTREAM_REV"
        cp "$work/COMPILER-SOURCE.json" "$work/ir/COMPILER-SOURCE.json"
        mkdir "$work/transfer"
        tar -C "$work" -czf "$work/transfer/blood-x86_64-ir.tar.gz" ir
        (cd "$work/transfer" && sha256sum blood-x86_64-ir.tar.gz > SHA256SUMS.txt)
        ;;
    link-ir)
        [[ $# -eq 3 ]] || usage
        intel_host
        verify_seed_archive "$2"
        new_work "$3"
        tar -xzf "$archive" -C "$work"
        test "$(cat "$work/ir/UPSTREAM_REV")" = "$REV"
        source_receipt verify "$work/ir/COMPILER-SOURCE.json"
        grep -qx 'target: x86_64-apple-darwin' "$work/ir/MANIFEST.txt"
        grep -E '^cflags:.*--target=x86_64-apple-macosx14\.0([. ]|$)' "$work/ir/MANIFEST.txt"
        # The emitted script is produced by the pinned and checked-out compiler,
        # contains all its listed IR/native sources, and links with Clang alone.
        cc=$(xcrun --sdk macosx --find clang)
        # Check the actual driver and SDK before compiling hundreds of shards.
        printf 'int main(void) { return 0; }\n' |
            "$cc" --target=x86_64-apple-macosx14.0 -x c - -lm -o "$work/link-probe"
        "$work/link-probe"
        (cd "$work/ir" && CC="$cc" JOBS="$BLOOD_JOBS" sh bootstrap.sh)
        pack_seed "$work/ir/blood0" "$work/ir/COMPILER-SOURCE.json"
        ;;
    seed-intel)
        [[ $# -eq 3 ]] || usage
        intel_host
        new_work "$3"
        # The previous package is a build tool only. The seed must come from a
        # fresh compile of the new tree, never a relabelled previous executable.
        python3 -I -B "$here/install-intel.py" "$2" "$work/host"
        host="$work/host/blood"
        [[ $(cat "$work/host/UPSTREAM_REV") == "$REV" ]] || die "Intel host compiler uses a different upstream revision"
        bash "$here/verify-macho.sh" "$host"
        (cd "$work" && shasum -a 256 host/blood host/UPSTREAM_REV > HOST-SHA256SUMS.txt)
        prepare_source
        (cd "$boot" && BLOOD_TOOLCHAIN_AUTO=0 "$host" --db "$work/seed-db" \
            build --opt 1 blood.drive.main -o "$work/blood-x86_64")
        codesign --force --sign - --timestamp=none "$work/blood-x86_64"
        codesign --verify --strict "$work/blood-x86_64"
        "$work/blood-x86_64" --version
        pack_seed "$work/blood-x86_64" "$work/COMPILER-SOURCE.json"
        ;;
    native)
        [[ $# -eq 3 ]] || usage
        intel_host
        verify_seed_archive "$2"
        new_work "$3"
        mkdir "$work/intel-seed"
        tar -xzf "$archive" -C "$work/intel-seed"
        test "$(cat "$work/intel-seed/UPSTREAM_REV")" = "$REV"
        # Refuse a transfer prepared with different compiler patches, including when
        # upstream Blood has not changed. Check before executing the transferred seed.
        source_receipt verify "$work/intel-seed/COMPILER-SOURCE.json"
        prepare_source
        cmp "$work/intel-seed/COMPILER-SOURCE.json" "$work/COMPILER-SOURCE.json" || die "seed differs from the actual patched Git tree"
        seed="$work/intel-seed/blood"
        chmod +x "$seed"
        codesign --force --sign - --timestamp=none "$seed"
        bash "$here/verify-macho.sh" "$seed"
        "$seed" --version
        mkdir "$work/install"
        blood="$work/install/blood"
        (cd "$boot" && BLOOD_QUERY_PROFILE=1 "$seed" --db "$work/self-db" --json build blood.drive.main -o "$blood") | tee "$work/self-build.json"
        jq -e '.ok == true and .route == "query-v2"' "$work/self-build.json" >/dev/null
        codesign --force --sign - --timestamp=none "$blood"
        codesign --verify --strict "$blood"
        bash "$here/verify-macho.sh" "$blood"
        "$blood" --version
        (cd "$boot" && "$blood" --db "$work/std-db" build --std-store "$work/install/std-store")
        test -s "$work/install/std-store/sysroot.k2"
        # Target-specific compiler and runtime regressions on this native Intel process.
        # Use individual filters so a stale or absent case cannot pass as an empty selection.
        for spec in \
            "compiler/asm/darwin_x64_cold_tests.blood|Intel Darwin direct cold units emit" \
            "compiler/asm/darwin_x64_cold_tests.blood|Intel Darwin FFI address relocations" \
            "compiler/asm/darwin_x64_cold_tests.blood|Intel Darwin cold object links and runs" \
            "compiler/emit/native_dev_tests.blood|Intel Darwin cold projection verifies Program input" \
            "compiler/emit/native_dev_tests.blood|Intel Darwin backend is an internal typed target" \
            "compiler/emit/dev/intel_index_tests.blood|Intel Mach-O stream ABI isolates" \
            "compiler/emit/dev/intel_index_tests.blood|Intel Mach-O atomic receipt rejects" \
            "compiler/emit/dev/intel_selection_tests.blood|K2 Intel Program cannot be admitted" \
            "compiler/runner/selected_test_exec_tests.blood|K2 Intel JIT requires isolated tests" \
            "compiler/emit/emit_ir_macos_bundle_tests.blood|standalone macOS bundles select the native SDK" \
            "compiler/drive_core/toolchain/link_apple_tests.blood|macOS driver and direct links override a stale Homebrew Clang SDK" \
            "compiler/drive_core/toolchain/direct_ld_tests.blood|Darwin direct ld probes use the installed SDK" \
            "compiler/dev_arm64/fault_tests.blood|spawn_worker_with_ino and channel lifecycle reject bad args and configure quiet env" \
            "compiler/dev_arm64/runtime_tests.blood|Intel Program provider links and module receipts" \
            "compiler/emit/dev_incremental_tests.blood|dev_lower_input and dev_stage_units inline leaves, record deps, and fail closed" \
            "compiler/comptime/wx_tests.blood|Darwin native comptime selects" \
            "compiler/comptime/wire_tests.blood|tagged cell frees its owned fields once and retry fails closed NullPointer" \
            "compiler/comptime/worker_tests.blood|worker one-shot mode" \
            "compiler/llvm/llvm_preamble_tests.blood|Intel Darwin terminal select" \
            "compiler/llvm/crash_trace_tests.blood|x86 native crash ABI reads live signal frame" \
            "compiler/llvm/crash_altstack_registration_tests.blood|failed pthread altstack registration preserves" \
            "compiler/llvm/cdylib_trap_abi_tests.blood|Darwin embedded thread-exit hook runs before the thread-locals are freed" \
            "compiler/llvm/signal_safe_tests.blood|a signal_safe @c_fn lowers" \
            "compiler/llvm/llvm_preempt_tests.blood|preempt_llvm: hoisted safepoint" \
            "std/rt/futex_tests.blood|rt_futex: live Darwin os_sync_wait_on_address_with_timeout outcomes and wake" \
            "std/sync/atomic_tests.blood|park_u32, wake_one_u32, and wake_all_u32 stress across threads"; do
            file=${spec%%|*}
            filter=${spec#*|}
            threads=$BLOOD_THREADS
            # This stress test uses the runtime pool to park and wake simultaneous waiters.
            if [[ $file == std/sync/atomic_tests.blood ]]; then threads=4; fi
            (cd "$boot" && BLOOD_THREADS="$threads" "$blood" --db "$work/port-regression-db" --json test "$file" -k "$filter") | tee "$work/port-regression.json"
            jq -e '.ok == true and .executed == 1 and .failed == 0 and .refused == 0 and .skipped == 0' "$work/port-regression.json" >/dev/null
        done
        bash "$here/test-k2-intel-program.sh" "$blood" "$boot" "$work/install/std-store"
        # Companion developer tool: same minimal workspace as upstream release.
        mkdir -p "$work/bdev-ws/pkg" "$work/bdev-ws/apps"
        cp -R "$src/std" "$work/bdev-ws/std"
        cp -R "$src/pkg/binfmt" "$src/pkg/tar" "$work/bdev-ws/pkg/"
        cp -R "$src/apps/bdev" "$work/bdev-ws/apps/bdev"
        printf 'Workspace { members: ["std", "pkg/binfmt", "pkg/tar", "apps/bdev"] }\n' > "$work/bdev-ws/workspace.blood"
        (cd "$work/bdev-ws" && "$blood" --db "$work/bdev-db" build bdev.main -o "$work/install/blood-dev")
        codesign --force --sign - --timestamp=none "$work/install/blood-dev"
        codesign --verify --strict "$work/install/blood-dev"
        bash "$here/verify-macho.sh" "$work/install/blood-dev"
        "$work/install/blood-dev" --version
        cp "$src/LICENSE" "$src/UNICODE-LICENSE.txt" "$src/THIRD-PARTY-NOTICES.md" "$work/install/"
        # Match the upstream compiler release layout.  The freshly built
        # blood-dev derives the public API signatures from this source tree.
        # No previous fork release is needed for the first migration baseline.
        version=$("$blood" --json --version | jq -er '.version')
        sh "$src/tools/stage-compiler-share.sh" --stage --root "$src" \
            --version "$version" --bdev "$work/install/blood-dev" \
            --share-out "$work/install/share" --readme-out "$work/install/README.md"
        if [[ -f "$src/releases/v$version.md" ]]; then
            cp "$src/releases/v$version.md" "$work/install/share/migrations/UPSTREAM-RELEASE.md"
        fi
        chmod -R u+rwX,go+rX,go-w "$work/install/std-store"
        printf '%s\n' "$REV" > "$work/install/UPSTREAM_REV"
        mkdir -p "$work/install/share/native-kit"
        cp "$work/COMPILER-SOURCE.json" "$work/install/share/native-kit/compiler-source.json"
        # Gate the portable package outside the compiler checkout, not against
        # a stale stage1 executable or a source checkout's std/.
        mkdir "$work/clean"
        unset BLOOD_STD_STORE
        (cd "$work/clean"; sh "$src/tools/check-packaged-std.sh" "$blood"; "$blood" new hello)
        (cd "$work/clean/hello"
            "$blood" --json check | jq -e '.ok and .route == "query-v2"'
            "$blood" test
            "$blood" build hello.main -o hello
            bash "$here/verify-macho.sh" hello
            test "$(./hello)" = "hello from hello"
        )
        printf 'Native compiler and std store verified on %s\n' "$(sw_vers -productVersion)"
        ;;
    *) usage ;;
esac
