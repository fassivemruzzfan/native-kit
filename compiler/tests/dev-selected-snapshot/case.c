/* No Apple SDK copied. Native builds use the real SDK, cross builds use a minimal
   two-symbol text stub only to inspect the load commands and signed snapshot. */
extern long write(int, const void *, unsigned long);
extern char *getenv(const char *);
static int started;
int main(int argc, char **argv) {
    const char *e = getenv("STAGE_D_SELECTED");
    if (argc != 2 || !e || e[0] != 'y' || e[1] != 'e' || e[2] != 's' || e[3] || ++started != 1) return 71;
    unsigned char ch = (unsigned char)argv[1][0], row[3] = {ch, 0, 255};
    unsigned char lower = (unsigned char)(ch + 32);
    if ((ch != 'A' && ch != 'B') || write(1, row, sizeof row) != 3 || write(2, &lower, 1) != 1) return 72;
    return ch == 'A' ? 17 : 29;
}
