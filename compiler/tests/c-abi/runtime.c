#define _POSIX_C_SOURCE 200809L
#if defined(__APPLE__)
#define _DARWIN_C_SOURCE
#endif
#include "fixture.h"
#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static int64_t ns(struct timespec t) {
    return (int64_t)t.tv_sec * INT64_C(1000000000) + t.tv_nsec;
}

static int matches(intelabi_Meta got, const struct stat *ref) {
#if defined(__APPLE__)
    uint64_t dev = (uint32_t)ref->st_dev;
    struct timespec m = ref->st_mtimespec, c = ref->st_ctimespec;
#else
    uint64_t dev = (uint64_t)ref->st_dev;
    struct timespec m = ref->st_mtim, c = ref->st_ctim;
#endif
    int ok = got.dev == dev && got.ino == (uint64_t)ref->st_ino &&
           got.size == (uint64_t)ref->st_size && got.mode == (uint64_t)ref->st_mode &&
           got.links == (uint64_t)ref->st_nlink &&
           got.modified == ns(m) && got.changed == ns(c);
    if (!ok) {
        fprintf(stderr, "  C     dev=%" PRIu64 " ino=%" PRIu64 " size=%" PRIu64 " mode=%" PRIu64 " links=%" PRIu64 " mtime=%" PRId64 " ctime=%" PRId64 "\n",
                dev, (uint64_t)ref->st_ino, (uint64_t)ref->st_size, (uint64_t)ref->st_mode, (uint64_t)ref->st_nlink, ns(m), ns(c));
        fprintf(stderr, "  Blood dev=%" PRIu64 " ino=%" PRIu64 " size=%" PRIu64 " mode=%" PRIu64 " links=%" PRIu64 " mtime=%" PRId64 " ctime=%" PRId64 "\n",
                got.dev, got.ino, got.size, got.mode, got.links, got.modified, got.changed);
    }
    return ok;
}

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL: %s (line %d, trap %d)\n", #x, __LINE__, blood_last_trap_code()); return 1; } } while (0)
int check_host_runtime(void) {
    // A bounded watchdog makes an indefinitely parked waiter a failing test.
    alarm(30);
    CHECK(mkdir("data", 0700) == 0);
    FILE *f = fopen("data/sample", "wb");
    CHECK(f != NULL);
    CHECK(fputs("reference contents", f) >= 0 && fclose(f) == 0);
    CHECK(chmod("data/sample", 0640) == 0);
    CHECK(link("data/sample", "data/second-link") == 0);
    CHECK(symlink("sample", "data/alias") == 0);
    struct stat actual_file, actual_link;
    CHECK(stat("data/alias", &actual_file) == 0);
    CHECK(lstat("data/alias", &actual_link) == 0);
    CHECK(actual_file.st_ino != actual_link.st_ino && actual_file.st_nlink >= 2);
    const struct stat *expected[] = {&actual_file, &actual_link, &actual_file, &actual_link};
    for (uint32_t which = 0; which < 4; ++which) {
        intelabi_Meta got = probe_stat(which);
        if (!matches(got, expected[which])) {
            fprintf(stderr, "FAIL: std metadata vs system C stat for %s\n",
                    ((const char *[]){"stat", "lstat", "fstat", "fstatat/nofollow"})[which]);
            return 1;
        }
    }
    CHECK(probe_directory());
    f = fopen("data/blood-wrote", "rb");
    CHECK(f != NULL);
    char buf[16] = {0};
    CHECK(fread(buf, 1, sizeof(buf), f) == 10 && fclose(f) == 0 && strcmp(buf, "from Blood") == 0);
    struct timespec begin, end;
    CHECK(clock_gettime(CLOCK_MONOTONIC, &begin) == 0);
    CHECK(probe_timeout());
    CHECK(clock_gettime(CLOCK_MONOTONIC, &end) == 0);
    CHECK(ns(end) - ns(begin) >= INT64_C(15000000));
    CHECK(clock_gettime(CLOCK_MONOTONIC, &begin) == 0);
    CHECK(probe_concurrent());
    CHECK(clock_gettime(CLOCK_MONOTONIC, &end) == 0);
    // If notify failed and the waiter slept through its 5s timeout, checking
    // just the final value would falsely pass. Allow generous scheduling slack.
    CHECK(ns(end) - ns(begin) < INT64_C(4500000000));
    alarm(0);
    puts("PASS: native filesystem layout/links/list/write; timed wait, concurrent wake and payload visibility");
    return 0;
}
