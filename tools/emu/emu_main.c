#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
void plat_log(const char* fmt, ...);
int plat_run_c_init(void);
int plat_run_static_init(int,int);
int plat_run_unit_ctors(int,int);
void plat_run_boot(void);
int main(int argc,char**argv){
  setvbuf(stdout,NULL,_IOLBF,0);
  plat_log("emu: stage 0 boot\n"); plat_run_boot();
  plat_log("emu: stage 1a\n"); plat_run_c_init();
  plat_log("emu: stage 1b\n"); plat_run_static_init(0,-1);
  plat_log("emu: stage 2\n"); plat_run_unit_ctors(0,-1);
  plat_log("emu: stage 3 LoadDataFiles\n");
  extern void* __fnv_D_011c3f2c; extern int __fnv_F_00463070(void*, int);
  extern void* __fnv_F_0044fb20(void*, const char*, int, void*, void*, int);
  { void* w = calloc(1, 0x400); plat_log("WorldInit new = %p\n", w);
    __fnv_F_0044fb20(w, "DATA\\", 0, 0, 0, 0); plat_log("WorldInit ctor done\n"); }
  plat_log("handler = %p\n", __fnv_D_011c3f2c);
  int r = __fnv_F_00463070(__fnv_D_011c3f2c, 1);
  plat_log("LoadDataFiles returned %d\n", r);
  plat_log("emu: done\n"); _exit(0); }
