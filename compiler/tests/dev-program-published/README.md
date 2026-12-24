# Published Intel Program integration gate

The production compiler lowers nine checked, TLS-, allocation-, ownership-, or park-bearing BIR bodies with **published** provider edges, applies its real crossing normalization, and calls its Program runtime provisioner and immutable signed Intel executable publisher. It compares the selected-generation receipt's digest with the actual linked dylib, verifies its signatures and exact symbol set, then commits and reopens the real typed C2 index using a prepublication tool/provider pin. Unlike a format-only publisher fixture there is no stand-in `blood_dev_run` or fabricated provider receipt.

```
python3 compiler/tests/dev-program-published/test.py --source /path/to/patched-blood --blood /path/to/blood
```

The native branch requires native Intel macOS 14+ (not Rosetta); it verifies both signatures using Apple's tool, executes the signed published image, and requires three named real failures with exit code 101. For a Linux cross-format gate, add `--clang PATH --linker PATH --interface PATH` with a cross-capable Clang, ld64.lld and a separately sourced Intel libSystem `.tbd`. The cross branch reports the external interface SHA-256 and never labels its result a Darwin run. This checks the signed publisher/Program/receipt boundary, not the public CLI's choice of backend, a complete upstream bootstrap, or any particular Apple SDK.
