# Optional low-memory Linux host seed

This is a bootstrap workaround, **not a compiler test filter or an alternative release**. The pinned upstream compiler treats its root package as a tool and stages its own test batches on a normal executable build. Many of those files contain callable helpers as well as tests. Do not exclude whole files by name.

The optional source-only projector copies a freshly patched, staged compiler workspace into a new, disposable directory. It omits only syntactically complete top-level tests/properties in `compiler/` and `std/` files ending `_tests.blood`. It leaves all other files and every helper/function/type/declaration byte-for-byte intact, retains surrounding source line numbers, and never creates fake passing tests. Tests preceded by potentially attached documentation, parse errors, timeouts, or unexpected tree shapes are kept. It reparses each candidate and compares all surviving top-level items and comments before accepting it. The fresh original is not edited.

## Reproduce

Requirements on the **Linux x86-64 host only**: Bash, Python 3.10+ standard library, a C compiler, Git and `sha256sum`. No pip, npm, prebuilt parser binaries, owner secrets, or macOS access is required for this helper. The two public parser dependencies are fetched by immutable Git SHA. The generated grammar is checked against the pinned upstream Blood grammar and its own SHA; the C scanner comes from the actual Blood checkout, not a slightly older mirror copy. A changed grammar fails closed. To run offline, pass already pinned, clean source checkouts as the third and fourth arguments to `build-scanner.sh`.

Run after every compiler patch has been applied and the complete upstream workspace has been staged. All work and receipt paths below must be fresh, and all databases must live outside the source trees. There is no hard-coded file list tied to one patch series.

```sh
# helper=directory containing this README and the scripts
bash "$helper/build-scanner.sh" "$work/source" "$work/parser"
scanner="$work/parser/blood-source-scan"
python3 -B "$helper/test-projection.py" "$scanner"
python3 -B "$helper/project-host.py" --scanner "$scanner" \
  --source "$work/bootstrap-ws" --out "$work/linux-host-seed-ws" \
  --receipt "$work/host-projection.json.gz"
python3 -B "$helper/verify-full.py" "$work/bootstrap-ws" "$work/host-projection.json.gz"
(cd "$work/linux-host-seed-ws" && "$seed/blood" --db "$work/host-db" \
  --json build --dev blood.drive.main -o "$work/blood-host")
```

**After obtaining the Linux host seed**, switch back to the original `$work/bootstrap-ws` for cross-IR emission. The Intel self-build, official runtime/ABI tests, std sealing, release package, documentation and SDK must use **complete source**. `verify-full.py` refuses the host-only sentinel, changed files and any whole-tree digest mismatch. Keep the complete-source path and digest with CI receipts; optionally transfer the receipt beside IR for the native job and verify a freshly staged tree, before any tool writes into it. Do not modify a CI route that already passes unless needed.

Receipts record every original/projected file-tree hash, before/after hashes for every edited file, exact removed byte ranges, checked item counts and the scanner binary hash. A completed projection proves no memory ceiling for a whole compiler build; measure the real run. This helper does not make an untested macOS target supported.

For a quick real demonstration (it compiles an upstream sort-test file and explicitly calls its private production helper, compares ELF bytes and runs one restored original test):

```sh
bash "$helper/smoke.sh" "$work/source" "$seed/blood" "$scanner" "$work/real-projection-smoke"
```
