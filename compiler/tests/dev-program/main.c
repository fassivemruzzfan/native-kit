/* A real main linked with the generated Program runtime. This only drives the
 * actual direct bodies; it defines none of their trap, allocation or TLS hooks. */
typedef unsigned long long U;
extern U e_math(U,U), e_site(void), e_heap(void), e_blame(void);
extern int e_unwind(void);
extern U e_body(int, ...),e_empty(void),e_retain(U),e_drop(U),e_park(U);
extern void *malloc(__SIZE_TYPE__);
extern void *blood_dev_rt_tls_address(void), *blood_dev_buf_empty_address(void);
extern void *blood_dev_arena_wm_address(void), *blood_dev_heap_allocs_address(void);
extern int blood_dev_park_wait(volatile unsigned *, unsigned);
extern int blood_dev_park_wake_one(volatile unsigned *), blood_dev_park_wake_all(volatile unsigned *);
#ifdef CROSS_LINK_INTERFACE_ONLY
/* Cross-link proof only. The native acceptance build always uses Apple headers. */
typedef void *pthread_t;
extern int strcmp(const char *,const char *);
extern int pthread_create(pthread_t *,const void *,void *(*)(void *),void *);
extern int pthread_join(pthread_t,void **);
#else
#include <string.h>
#include <pthread.h>
#endif
struct seen { void *tls, *arena, *heap; };
static void *observe(void *arg) {
  struct seen *o=(struct seen *)arg;
  o->tls=blood_dev_rt_tls_address(); o->arena=blood_dev_arena_wm_address(); o->heap=blood_dev_heap_allocs_address();
  return o;
}
int main(int argc, char **argv, char **envp) {
  (void)envp;
  if(argc>1 && !strcmp(argv[1],"zero")) { (void)e_math(7,0); return 80; }
  if(argc>1 && !strcmp(argv[1],"overflow")) { (void)e_math((U)-1,1); return 81; }
  if(argc>1 && !strcmp(argv[1],"blame")) { (void)e_blame(); return 82; }
  if(e_math(12,3)!=7 || !e_site() || e_unwind()!=0) return 64;
  if(!blood_dev_buf_empty_address() || ((U)blood_dev_buf_empty_address() & 63)) return 65;
  struct seen here={0}, other={0}; observe(&here);
  if(!here.tls || !here.arena || !here.heap) return 66;
  pthread_t th; void *result=0;
  if(pthread_create(&th,0,observe,&other) || pthread_join(th,&result) || result!=&other) return 67;
  if(!other.tls || !other.arena || !other.heap || here.tls==other.tls || here.arena==other.arena || here.heap==other.heap) return 68;
  if(e_heap()!=0 || (void *)e_empty()!=blood_dev_buf_empty_address()) return 69;
  U *rc=(U *)malloc(16); if(!rc) return 71; *rc=1; void *handle=rc;
  if(e_retain((U)&handle) || *rc!=2 || e_drop((U)&handle) || *rc!=1) return 72;
  if(e_drop((U)&handle)) return 73; /* real typed final release calls free; do not reuse rc. */
  volatile unsigned sync=2;
  /* Mismatch must not block, even on macOS 14.0 before optional os_sync exists. */
  if (e_park((U)&sync)) return 74;
  (void)blood_dev_park_wait(&sync,3); (void)blood_dev_park_wake_one(&sync); (void)blood_dev_park_wake_all(&sync);
  /* This tail call crosses the provider/image ABI with integer, XMM, AL and stack arguments. */
  return e_body(8,1,1.,2,2.,3,3.,4,4.,5,5.,6,6.,7,7.,8,8.) == 72 ? 0 : 70;
}
