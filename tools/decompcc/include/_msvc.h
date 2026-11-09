/* Force-included into every unit: what MSVC provides without any header (SAL annotations, a few intrinsics). */
#ifndef _CRT_ALIGN
#define _CRT_ALIGN(x) __declspec(align(x))
#endif
#pragma once
#define _In_
#define _In_opt_
#define _In_z_
#define _Out_
#define _Out_opt_
#define _Inout_
#define _Inout_opt_
#define _In_reads_(n)
#define _Out_writes_(n)
#define __in
#define __out
#define __inout
#define __in_opt
#define __out_opt
#define __checkReturn
#ifdef __cplusplus
extern "C" {
#endif
inline unsigned short _byteswap_ushort(unsigned short v) { return __builtin_bswap16(v); }
inline unsigned long _byteswap_ulong(unsigned long v) { return __builtin_bswap32(v); }
inline unsigned long long _byteswap_uint64(unsigned long long v) { return __builtin_bswap64(v); }
long _InterlockedIncrement(long volatile*); long _InterlockedDecrement(long volatile*);
long _InterlockedExchange(long volatile*, long); long _InterlockedCompareExchange(long volatile*, long, long);
long _InterlockedExchangeAdd(long volatile*, long);
unsigned long long __fnv_read_ticks64(void);
inline unsigned long long __rdtsc(void) { return __fnv_read_ticks64(); }
/* x86 segment reads: fs:[0x2c] is the thread's TLS array, fs:[0x18] the TEB (platform layer) */
unsigned long __fnv_readfsdword(unsigned long offset);
inline unsigned long __readfsdword(unsigned long offset) { return __fnv_readfsdword(offset); }
#ifdef __cplusplus
}
/* MSVC C++ exception internals some units call directly; on the 3DS a throw of this kind ends the program */
struct _ThrowInfo;
extern "C" void __stdcall _CxxThrowException(void* pObject, _ThrowInfo* pThrowInfo);
/* MSVC binds temporaries to non-const references and casts rvalues to references (errfix.py) */
template <class R, class T> inline R __fnv_rcast(T&& v) { return reinterpret_cast<R>(v); }
template <class T> inline T& __fnv_lv(T&& v) { return v; }
/* srcfilter R12: a literal Win32 address of the exe's data -> the address of __fnv_D_<address> (resolved by the linker) */
#define __fnv_RA_(h, n) ({ extern char __fnv_ra##n[] __asm__("__fnv_D_" #h); (unsigned)(__fnv_ra##n); })
/* srcfilter R13: a vtable the decompilation wrote as a 3-character string: the exe table that starts with function <h> */
#define __fnv_VT_(h, t, n) ({ extern char __fnv_vt##n[] __asm__("__fnv_VT_" #h "_" #t); (char*)(__fnv_vt##n); })
#define __fnv_VT2_(h, t, n) __fnv_VT_(h, t, n)
#define __fnv_VT(h, t) __fnv_VT2_(h, t, __COUNTER__)
#define __fnv_RA2_(h, n) __fnv_RA_(h, n)
#define __fnv_RA(h) __fnv_RA2_(h, __COUNTER__)
#include <new>
template <class F> inline F __fnv_opaque(F f) { return f; }  /* errfix.opaque_fncasts */
/* p->T::T() used as an expression (errfix): run the constructor in place, the result is the object */
template <class T> inline T* __fnv_ctorcall(T* p) { ::new ((void*)p) T(); return p; }
#endif
/* MSVC 2008 checked-iterator machinery: the decompilation only calls these sanity checks, which do nothing here. */
#define _SCL_SECURE_VALIDATE(x) ((void)0)
#define _SCL_SECURE_VALIDATE_RANGE(x) ((void)0)
#define _SCL_SECURE_ALWAYS_VALIDATE(x) ((void)0)