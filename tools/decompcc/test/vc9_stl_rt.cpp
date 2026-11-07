#include <stdlib.h>
#include <stddef.h>
void* operator new(size_t n) { return malloc(n ? n : 1); }
void operator delete(void* p) noexcept { free(p); }
