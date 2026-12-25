/* Local Linux x86 CPU oracle only. Image must be the freshly linked, dependency-free, PIC
   MH_EXECUTE containing *only* our compiled original greet; no dyld or OS is emulated. */
#define _POSIX_C_SOURCE 200809L
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
struct result { uintptr_t p, n, owner; };
extern void capture_greet(void *,struct result *);
__asm__(".text\n.globl capture_greet\ncapture_greet:\n"
        "pushq %rbx\nmovq %rsi,%rbx\ncall *%rdi\nmovq %rax,0(%rbx)\n"
        "movq %rdx,8(%rbx)\nmovq %rcx,16(%rbx)\npopq %rbx\nretq\n");
int main(int argc,char **argv) {
  struct result r = {0}; struct stat st;
  if(argc!=3)return 2;
  char *end=NULL; unsigned long off=strtoul(argv[2],&end,10);
  int fd=open(argv[1],O_RDONLY);
  if(fd<0 || *end || fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_size<32 ||
     st.st_size>10485760 || off>=(unsigned long)st.st_size)return 2;
  const unsigned char *p=mmap(NULL,st.st_size,PROT_READ|PROT_EXEC,MAP_PRIVATE,fd,0);
  close(fd); if(p==MAP_FAILED)return 2;
  if(memcmp(p,"\xcf\xfa\xed\xfe\x07\x00\x00\x01",8) || p[12]!=2)return 2;
  capture_greet((void *)(p+off),&r);
  static const char msg[]="hello from demo\n";
  if(r.n!=sizeof(msg)-1 || r.owner!=0 || r.p<(uintptr_t)p ||
     r.p-(uintptr_t)p>(uintptr_t)st.st_size-r.n || memcmp((const void *)r.p,msg,r.n))return 1;
  printf("PASS x86 CPU only: original read-only image +0x%lx, RAX=image+0x%lx, RDX=%lu, RCX=%lu, exact greeting bytes; no Darwin execution\n",off,(unsigned long)(r.p-(uintptr_t)p),(unsigned long)r.n,(unsigned long)r.owner);
  return 0;
}
