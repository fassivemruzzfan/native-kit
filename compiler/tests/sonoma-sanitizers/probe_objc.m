#ifndef __OBJC__
#error Objective-C frontend required
#endif
#include "probe_mode.h"
#if defined(__APPLE__)
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Inspect this process's actually loaded images, not a linker dry run or a supplied name. */
static int live_mode(int print) {
    const char *names[] = { "", "libclang_rt.asan_osx_dynamic.dylib",
                            "libclang_rt.tsan_osx_dynamic.dylib", "libclang_rt.ubsan_osx_dynamic.dylib" };
    int mode = 0;
    uint32_t count = _dyld_image_count();
    for (uint32_t i = 0; i < count; ++i) {
        const char *p = _dyld_get_image_name(i);
        if (!p) continue;
        const char *leaf = strrchr(p, '/');
        leaf = leaf ? leaf + 1 : p;
        for (int j = 1; j <= 3; ++j) {
            if (!strcmp(leaf, names[j])) {
                if (mode) return -1;
                mode = j;
                if (print) printf("NK_SAN_IMAGE\t%s\n", p);
            }
        }
    }
    return mode;
}
#endif

__attribute__((noinline)) int nk_san_objc(const unsigned char *p, __SIZE_TYPE__ n, int base) {
#if defined(__APPLE__)
    if (live_mode(getenv("NK_PRINT_SAN_IMAGE") != NULL) != NK_MODE) return -1;
#endif
    return n == 3 ? base + ((const volatile unsigned char *)p)[2] : 0;
}

int nk_san_objc_mode(void) { return NK_MODE; }
