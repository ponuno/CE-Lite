__declspec(dllimport) void __stdcall Sleep(unsigned);
__declspec(dllimport) unsigned __stdcall GetTickCount(void);
int f1(int x){return x+1;}
int f2(int x){return x*2;}
int f3(int x){return x-3;}           /* not compiled on the ARM side -> trap */
int counter;                          /* bss merged into .data */
int big_bss[1000];
int table_data[4] = {1,2,3,4};
int (*const fptrs[4])(int) = {f1, f2, f3, 0};
int *pcounter = &counter;
int *pbss_end = &big_bss[999];
int *pmid = &table_data[2];
const char *names[] = {"alpha","beta"};
const char *const cnames[] = {"gamma"};
struct Obj { int a; int b[8]; } decomp_obj = {7};   /* defined by the "decompilation" */
int *pobj = &decomp_obj.b[3];
void *pmidcode = (char*)f1 + 3;
void *pimp = (void*)Sleep;            /* pointer to the IAT thunk/slot */
#pragma section(".tls$", read, write)
__declspec(allocate(".tls$")) int *tlsvar[2] = {&counter, (int*)&table_data[1]};
int entry(void){  Sleep(1); return f1(f2(f3(GetTickCount()))) + *pcounter + (int)(long)tlsvar[0]; }
