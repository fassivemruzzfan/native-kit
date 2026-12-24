#include <stdarg.h>
typedef unsigned long long U;
extern int blood_dev_run(int,char **,char **,const void *,const void *);
extern const unsigned char _mh_execute_header, e_entries[];
/* Same actual five-argument ABI that the LC_MAIN stub uses. */
int main(int argc,char **argv,char **envp) {
  return blood_dev_run(argc,argv,envp,&_mh_execute_header,e_entries);
}
U e_checksum(int n,...) {
  va_list va; va_start(va,n); U sum=0;
  for(int i=0;i<n;++i){ sum+=(U)va_arg(va,int); sum+=(U)va_arg(va,double); }
  va_end(va); return sum;
}
__asm__(".text\n.p2align 4\n.globl _e_entries\n_e_entries:\njmp _e_checksum\n");
