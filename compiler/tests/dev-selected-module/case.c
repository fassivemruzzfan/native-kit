extern long write(int, const void *, unsigned long);
extern char *getenv(const char *);
extern int usleep(unsigned int);
extern int raise(int);
static int started;
unsigned long _cold_provider(unsigned long a,unsigned long b,unsigned long c,unsigned long d,unsigned long e,unsigned long f,unsigned long g) {
    return a + 2*b + 3*c + 4*d + 5*e + 6*f + 7*g;
}
#ifdef PORTABLE_ELF_CONTROL
/* Only the labelled Linux ELF fork/capture control, never the Mach-O. */
static unsigned long cold_entry(void) { return _cold_provider(1,2,3,4,5,6,7); }
#else
/* The real Stage B directly lowered BIR objects supply this symbol. */
extern unsigned long cold_entry(void);
#endif
int blood_dev_selected_main(int argc, char **argv, char **envp) {
    const char *e = getenv("STAGE_D_SELECTED");
    if (argc != 2 || !envp || !e || e[0] != 'y' || e[1] != 'e' || e[2] != 's' || e[3] || ++started != 1) return 71;
    if (cold_entry()!=140) return 73;
    if (argv[1][0]=='F') { (void)write(2,"failed case",11); return 1; }
    if (argv[1][0]=='S') { (void)raise(15); return 74; }
    if (argv[1][0]=='T') { (void)usleep(2000000U); return 75; }
    unsigned char ch=(unsigned char)argv[1][0], row[3]={ch,0,255}, lower=(unsigned char)(ch+32);
    if ((ch!='A' && ch!='B') || write(1,row,3)!=3 || write(2,&lower,1)!=1) return 72;
    return ch=='A' ? 17 : 29;
}
