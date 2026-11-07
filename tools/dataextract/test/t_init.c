int counter;
typedef void (*initfn)(void);
void init_a(void){ ++counter; }
void init_b(void){ counter += 2; }
initfn xc_a[1] = {0};                         /* like __xc_a */
initfn xc_tab[4] = {0, init_a, 0, init_b};
initfn xc_z[1] = {0};
__declspec(noinline) void initterm(initfn *b, initfn *e){ for(; b < e; ++b) if(*b) (**b)(); }
int entry(void){ initterm(xc_tab, xc_tab + 4); return counter; }
