#pragma once
#include <stdlib.h>
void *_alloca(size_t);
extern "C" size_t _msize(void *);
#define _alloca(n) __builtin_alloca(n)
#define alloca(n) __builtin_alloca(n)
