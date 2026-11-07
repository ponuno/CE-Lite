#pragma once
#include "fnv_sse.h"
#include <stdlib.h>
extern "C" unsigned long long __fnv_read_ticks64(void);
extern "C" {
inline void _mm_pause(void) {}
inline void _ReadWriteBarrier(void) { __atomic_signal_fence(__ATOMIC_SEQ_CST); }
}
