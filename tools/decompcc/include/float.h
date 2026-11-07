#pragma once
#include_next <float.h>
#include "_crtbase.h"
_CRT_BEGIN
int _finite(double); int _isnan(double); unsigned int _controlfp(unsigned int, unsigned int); unsigned int _clearfp(void);
_CRT_END
#ifndef _MCW_PC
#define _MCW_PC 0x00030000
#define _PC_24 0x00020000
#define _PC_53 0x00010000
#define _MCW_RC 0x00000300
#define _RC_NEAR 0x00000000
#endif
