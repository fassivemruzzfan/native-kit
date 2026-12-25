/* Only a canary wrapper around the real Darwin-produced demo.main's hidden sret destination.
 * The host std and real host entry still provide I/O and render errors, never fake callbacks. */
#include <stdint.h>
#include <string.h>
#include <unistd.h>
extern void *original_main(void*) __asm__("__real_blood$demo_demo.main$7d204cdde68f948af75a794a55799e8d");
void *main_canary(void*) __asm__("__wrap_blood$demo_demo.main$7d204cdde68f948af75a794a55799e8d");
void *main_canary(void *caller) {
    _Alignas(16) unsigned char a[104];memset(a,0xA5,sizeof a); unsigned char *p=a+32;
    memset(p,0xD5,40);void *returned=original_main(p);
    if(returned!=p||p[0]>1)_exit(95);
    for(unsigned i=0;i<32;i++)if(a[i]!=0xA5||a[72+i]!=0xA5)_exit(96);
    const char rec[2]={(char)('0'+p[0]),'\n'};if(write(3,rec,sizeof rec)!=(ssize_t)sizeof rec)_exit(97);
    memcpy(caller,p,40);return caller;
}
