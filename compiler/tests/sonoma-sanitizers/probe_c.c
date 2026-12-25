/* Valid inputs only. A signed, dynamic add leaves a real UBSan handler in the object. */
__attribute__((noinline)) int nk_san_c(const unsigned char *p, __SIZE_TYPE__ n, int base) {
    return n == 3 ? base + ((const volatile unsigned char *)p)[0] : 0;
}
#include "probe_mode.h"
int nk_san_c_mode(void) { return NK_MODE; }
