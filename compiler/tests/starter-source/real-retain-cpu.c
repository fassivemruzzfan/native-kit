/* CPU-only, local source test for one exact no-I/O path. No Apple loader/library emulation.
 * Require the linker's original, non-slid target and real retain function to occupy the
 * actual encoded data cell. Refuse relocs, different layout, or any writable cross-image page.
 * Only newly produced test artifacts are passed here, never a downloaded binary. */
#define _GNU_SOURCE
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/mman.h>
#include <string.h>
#include <unistd.h>
#include <stdlib.h>
struct result { uintptr_t p,n,owner; };
extern void cap_regs(void *,struct result *);
__asm__(".text\n.globl cap_regs\ncap_regs:\npushq %rbx\nmovq %rsi,%rbx\ncall *%rdi\nmovq %rax,(%rbx)\nmovq %rdx,8(%rbx)\nmovq %rcx,16(%rbx)\npopq %rbx\nretq\n");
static uint32_t u32(const uint8_t *p){uint32_t a;memcpy(&a,p,4);return a;}
static uint64_t u64(const uint8_t *p){uint64_t a;memcpy(&a,p,8);return a;}
static int num(const char *s,uintptr_t *v){char*e;errno=0;*v=strtoull(s,&e,0);return !errno&&*s&&!*e;}
int main(int argc,char**argv) {
 const uintptr_t base=0x100000000ULL; uintptr_t g,ng,retain,lit;
 if(argc!=6 || !num(argv[2],&g)||!num(argv[3],&ng)||!num(argv[4],&retain)||!num(argv[5],&lit))return 2;
 int fd=open(argv[1],O_RDONLY|O_NOFOLLOW);struct stat st;
 if(fd<0||fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_size<256||st.st_size>64*1024*1024)return 2;
 size_t n=st.st_size;const uint8_t *p=mmap((void*)base,n,PROT_READ,MAP_PRIVATE|MAP_FIXED_NOREPLACE,fd,0);close(fd);
 if((uintptr_t)p!=base){perror("map at unused canonical image base");return 2;}
 if(u32(p)!=0xfeedfacf||u32(p+4)!=0x1000007||(u32(p+8)&0x7fffffffu)!=3||u32(p+12)!=2||(u32(p+24)&0x200000))return 2;
 uint32_t cmd=u32(p+16),bytes=u32(p+20);if(cmd>48||bytes>n-32)return 2;
 size_t at=32,code=0;uintptr_t mr=0;int info=0,text=0,mainc=0;
 for(unsigned i=0;i<cmd;i++){
  if(at>32u+bytes||32u+bytes-at<8)return 2;
  unsigned t=u32(p+at),l=u32(p+at+4);if(l<8||l>32u+bytes-at)return 2;const uint8_t*c=p+at;
  if(t==0x19){
   if(l<72)return 2;uint64_t vm=u64(c+24),vs=u64(c+32),off=u64(c+40),fs=u64(c+48);
   if(vm==0){if(fs||vs!=base)return 2;}
   else if(vm<base||vm-base!=off||fs>vs||off>n||fs>n-off)return 2;
   if(!memcmp(c+8,"__TEXT\0",7)){if(vm!=base||off||fs==0||fs!=vs||vm%4096||fs%4096||u32(c+60)!=5)return 2;code=fs;text++;}
  } else if(t==0x80000028u){if(l!=24)return 2;mr=base+u64(c+8);mainc++;}
  else if(t==0x80000022u){if(l!=48||u32(c+12))return 2;info++;}
  else if(t==0x80000034u)return 2;
  at+=l;
 }
 if(at!=32u+bytes||text!=1||mainc!=1||info!=1||mr!=g||g<base||g>=base+code||ng<8||ng>2048||ng>base+code-g||retain<base||retain>=base+code||lit<base||lit+17>base+code)return 2;
 uintptr_t cell=0;unsigned calls=0;
 for(size_t j=0;j+6<=ng;j++){const uint8_t*q=(const uint8_t*)g+j;if(q[0]!=0xff||q[1]!=0x15)continue;
  int32_t d;memcpy(&d,q+2,4);cell=(uintptr_t)(q+6)+d;calls++; }
 if(calls!=1||cell<base+code||cell+8>base+n||u64((const uint8_t*)cell)!=retain)return 2;
 if(mprotect((void*)base,code,PROT_READ|PROT_EXEC))return 2;
 struct result r={0};
 cap_regs((void*)g,&r);
 if(r.p!=lit||r.n!=16||r.owner!=0||memcmp((const void*)r.p,"hello from demo\n\0",17))return 1;
 printf("PASS x86 CPU only: actual direct greet (%lu text bytes), linked cell %p -> genuine emitted typed retain %p, RAX=%p original literal, RDX=%lu, RCX=%lu; no Apple loader, bind emulation, or Darwin OS call.\n",(unsigned long)ng,(void*)cell,(void*)retain,(void*)r.p,(unsigned long)r.n,(unsigned long)r.owner);
 return 0;
}
