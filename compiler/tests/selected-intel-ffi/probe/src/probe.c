#include <stdio.h>
#include "control_path.h"

static unsigned long long marker;

/* No loader calls from the harness: the sole writer is the real package initializer. */
__attribute__((constructor)) static void mark_real_load(void) {
    FILE *f = fopen(BNK_CONTROL_PATH, "ab");
    if (f == NULL) return;
    int wrote = fputs("init\n", f) >= 0;
    if (fclose(f) == 0 && wrote) marker = 21864;
}

unsigned long long bnk_ctor_value(void) { return marker; }
