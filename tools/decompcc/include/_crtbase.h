/* Minimal MSVC-flavoured CRT declarations for compiling fnv_decomp units under ARM (our shim, not MSVC's). */
#pragma once
#include <stddef.h>
#ifdef __cplusplus
#define _CRT_BEGIN extern "C" {
#define _CRT_END }
#else
#define _CRT_BEGIN
#define _CRT_END
#endif
#ifndef __cdecl
#define __cdecl
#endif
