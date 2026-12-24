# Native compiler acceptance fixture

Run `bash compiler/test-native-abi.sh` with `BLOOD` set to the installed compiler
and its matching std store next to it (or `BLOOD_STD_STORE` set explicitly).
The default gate requires a physical Intel Mac and macOS 14 or later. Linux x86-64
can run the same C client as a harness smoke with `--linux-smoke`; this does **not**
establish Darwin ABI, SDK linkage or Sonoma runtime support.

The C11 client consumes the compiler's generated header and resolves imports from
a freshly built static archive. It exercises mixed integer/SSE and memory-passed
records in both directions, register exhaustion, a typed callback, mixed C varargs,
and a recoverable bounds error that must retain the owner name. A C system-header
oracle independently compares stat/lstat/fstat/fstatat metadata for regular and
symlink paths. Timed waits, a wake from another native task, and acquire/release
payload visibility exercise the installed standard library. All files are temporary.
