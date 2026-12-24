/* Small ordinary compiler provider for exercising only the fixed Stage C fixtures. */
#include <stdint.h>
#include <signal.h>
#include <string.h>
#include <unistd.h>
#include <stdio.h>
#ifdef __APPLE__
#include <mach/mach.h>
#include <mach/mach_vm.h>
static int region(const unsigned char *p) {
 mach_vm_address_t a=(mach_vm_address_t)(uintptr_t)p;
 mach_vm_size_t n=0; vm_region_basic_info_data_64_t info; mach_msg_type_number_t cnt=VM_REGION_BASIC_INFO_COUNT_64;
 mach_port_t object=MACH_PORT_NULL;
 kern_return_t k=mach_vm_region(mach_task_self(),&a,&n,VM_REGION_BASIC_INFO_64,(vm_region_info_t)&info,&cnt,&object);
 if(object!=MACH_PORT_NULL)mach_port_deallocate(mach_task_self(),object);
 return k==KERN_SUCCESS && a<=(uintptr_t)p && (uintptr_t)p-a<n?(int)info.protection:-1;
}
#else
static int region(const unsigned char *p) {
 FILE *f=fopen("/proc/self/maps","r"); if(!f)return -1;
 char line[1024]; while(fgets(line,sizeof(line),f)) {
  unsigned long lo,hi; char perms[5];
  if(sscanf(line,"%lx-%lx %4s",&lo,&hi,perms)==3 && (uintptr_t)p>=lo && (uintptr_t)p<hi) {
   fclose(f); if(perms[3]!='p'||!strstr(line,"blood-intel-jit"))return -2;
   return (perms[0]=='r')+2*(perms[1]=='w')+4*(perms[2]=='x');
  }
 } fclose(f);return -1;
}
#endif
static uint32_t u32(const unsigned char*p){uint32_t x;memcpy(&x,p,4);return x;}
static uint64_t u64(const unsigned char*p){uint64_t x;memcpy(&x,p,8);return x;}
static int check_map(const unsigned char*h){
 const unsigned char*c=h+32;const char* names[4]={"__TEXT","__DATA_CONST","__DATA","__LINKEDIT"};int wants[4]={5,1,3,1},seen=0;
 for(unsigned n=0;n<u32(h+16);n++){if(u32(c)==0x19)for(int i=0;i<4;i++)if(!strcmp((const char*)c+8,names[i])){
  if(region(h+u64(c+40))!=wants[i])return 0;seen|=1<<i;
 }c+=u32(c+4);}return seen==15;
}
typedef int (*body)(void);
static int touched;
int blood_dev_run(int ac,char **av,char **ep,const unsigned char *h,unsigned char *e){
 if(ac!=2||!av||!av[1]||!ep||!h||h[0]!=0xcf||h[4]!=7||!e||touched++) return 11;
 if(!check_map(h))return 16;
 if(!strcmp(av[1],"fail")){(void)write(2,"case failed",11);return 1;}
 if(!strcmp(av[1],"signal")){raise(SIGTERM);return 101;}
 if(!strcmp(av[1],"timeout")){sleep(3);return 102;}
 int warm=!strcmp(av[1],"warm"),want=warm?42:41;
 if(((body)(e+0))()!=want||((body)(e+48))()!=want)return 12;
 body cap=((body (*)(void))(e+32))();if(cap!=(body)(e+16)||cap()!=want)return 13;
 if(((body)(e+64))()!=77||((body)(e+80))()!=99||((int(*)(int))(e+96))(-9)!=9)return 14;
 if(warm&&((body)(e+112))()!=42)return 15;
 unsigned char bytes[3]={want,0,255};(void)write(1,bytes,3);return 0;
}
