/* Consumer uses only the header emitted by Blood and resolves Blood's C imports.
 * No hand-written declarations for the functions under test. */
#include "fixture.h"
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

_Static_assert(sizeof(void *) == 8, "must test a 64-bit consumer");
_Static_assert(offsetof(intelabi_Mixed, value) == 8, "mixed field offset");
_Static_assert(offsetof(intelabi_Wide, tail) == 16, "wide field offset");

intelabi_Mixed probe_c_mixed(intelabi_Mixed m) {
    return (intelabi_Mixed){m.tag * 2, m.value + 0.5};
}

intelabi_Wide probe_c_wide(intelabi_Wide w) {
    return (intelabi_Wide){w.tag + 101, w.value - 1.25, w.tail + 7};
}

int32_t probe_c_variadic(int32_t cookie, ...) {
    va_list ap;
    va_start(ap, cookie);
    int a = va_arg(ap, int);
    int b = va_arg(ap, int);
    double c = va_arg(ap, double);
    double d = va_arg(ap, double);
    va_end(ap);
    return cookie == 731 && a == -117 && b == 61013 && c == -2.25 && d == 27.125 ? 43 : -1;
}

typedef intelabi_Mixed (*callback)(intelabi_Mixed, int32_t);
intelabi_Mixed probe_c_call(callback cb, intelabi_Mixed m, int32_t k) {
    return cb(m, k);
}

#define EXPECT(condition, label) do { \
    if (!(condition)) { fprintf(stderr, "FAIL: %s (trap=%d)\n", (label), blood_last_trap_code()); return 1; } \
} while (0)

int check_host_runtime(void);

int main(void) {
    const int64_t neg = -INT64_C(0x1357945ABC);
    intelabi_Mixed m = probe_mixed((intelabi_Mixed){neg, -12.75});
    EXPECT(m.tag == neg * 2 + 19 && m.value == -36.75, "mixed integer/SSE argument and return");
    const uint64_t tail = UINT64_C(0xBA9876543210FEDC);
    intelabi_Wide w = probe_wide((intelabi_Wide){neg, 7.5, tail});
    EXPECT(w.tag == neg + 78 && w.value == 25 && w.tail == ((tail + 7) ^ 0xABCD), "24-byte byval/sret argument and return");
    uint64_t spill = probe_spill(1, 2, 3, 4, 5, (intelabi_Words){7, 11}, 13);
    EXPECT(spill == 510, "two-word register exhaustion and trailing integer");
    EXPECT(probe_variadic(-117, 61013, -2.25f, 27.125) == 43, "promoted integers plus floating-point varargs");
    m = probe_callback((intelabi_Mixed){neg, 53.5}, -17);
    EXPECT(m.tag == neg - 17 && m.value == 70.5, "C invokes Blood callback with mixed aggregate");
    EXPECT(blood_last_trap_code() == 0, "clean embedding-runtime trap state");
    EXPECT(probe_index(8) == 0, "bounds failure returned the documented zero sentinel");
    const char *err = blood_last_trap_msg();
    EXPECT(blood_last_trap_code() > 0 && err && strstr(err, "bounds") && strstr(err, "indexed"),
           "recoverable failure retains the actual owner name");
    EXPECT(probe_index(1) == 29 && blood_last_trap_code() == 0, "recovered call clears its thread-local trap");
    puts("PASS: native static archive, generated C header, aggregates, spill, C varargs and callback");
    return check_host_runtime();
}
