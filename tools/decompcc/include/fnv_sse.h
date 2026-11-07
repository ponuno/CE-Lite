/* SSE/SSE2/MMX intrinsics as used by fnv_decomp, in plain C++ for ARM (our implementation, MSVC-compatible
   types and names). The types are MSVC's unions, so code that reads .m128_f32[i] and friends keeps working.
   Only the intrinsics the decompilation uses are provided. Lane semantics follow the Intel definitions;
   rcp/rsqrt are exact (Intel's are ~12-bit approximations). */
#pragma once
#include <stdint.h>
#include <math.h>

typedef union __declspec(align(16)) __m128 {
    float m128_f32[4];
    unsigned __int64 m128_u64[2];
    signed char m128_i8[16];
    short m128_i16[8];
    int m128_i32[4];
    __int64 m128_i64[2];
    unsigned char m128_u8[16];
    unsigned short m128_u16[8];
    unsigned int m128_u32[4];
    float f[4];
    struct { float x, y, z, w; };
    struct { float x, y, z, w; } lanes;
} __m128;

typedef union __declspec(align(16)) __m128i {
    signed char m128i_i8[16];
    short m128i_i16[8];
    int m128i_i32[4];
    __int64 m128i_i64[2];
    unsigned char m128i_u8[16];
    unsigned short m128i_u16[8];
    unsigned int m128i_u32[4];
    unsigned __int64 m128i_u64[2];
    unsigned __int64 q[2];
} __m128i;

typedef union __declspec(align(8)) __m64 {
    unsigned __int64 m64_u64;
    float m64_f32[2];
    signed char m64_i8[8];
    short m64_i16[4];
    int m64_i32[2];
    __int64 m64_i64;
    unsigned char m64_u8[8];
    unsigned short m64_u16[4];
    unsigned int m64_u32[2];
} __m64;

#define _MM_SHUFFLE(z, y, x, w) (((z) << 6) | ((y) << 4) | ((x) << 2) | (w))
#define _MM_HINT_T0 1
#define _MM_HINT_T1 2
#define _MM_HINT_T2 3
#define _MM_HINT_NTA 0

#define _FNV_SSE inline __attribute__((always_inline))
#define _FNV_V4(e) __m128 r; for (int i = 0; i < 4; ++i) { r.m128_f32[i] = (e); } return r
#define _FNV_SS(e) __m128 r = a; { const int i = 0; r.m128_f32[0] = (e); } return r
#define _FNV_MASK(c) ((c) ? 0xFFFFFFFFu : 0u)

extern "C" {
/* ---- arithmetic */
_FNV_SSE __m128 _mm_add_ps(__m128 a, __m128 b) { _FNV_V4(a.m128_f32[i] + b.m128_f32[i]); }
_FNV_SSE __m128 _mm_sub_ps(__m128 a, __m128 b) { _FNV_V4(a.m128_f32[i] - b.m128_f32[i]); }
_FNV_SSE __m128 _mm_mul_ps(__m128 a, __m128 b) { _FNV_V4(a.m128_f32[i] * b.m128_f32[i]); }
_FNV_SSE __m128 _mm_div_ps(__m128 a, __m128 b) { _FNV_V4(a.m128_f32[i] / b.m128_f32[i]); }
_FNV_SSE __m128 _mm_sqrt_ps(__m128 a) { _FNV_V4(sqrtf(a.m128_f32[i])); }
_FNV_SSE __m128 _mm_rsqrt_ps(__m128 a) { _FNV_V4(1.0f / sqrtf(a.m128_f32[i])); }
_FNV_SSE __m128 _mm_rcp_ps(__m128 a) { _FNV_V4(1.0f / a.m128_f32[i]); }
_FNV_SSE __m128 _mm_max_ps(__m128 a, __m128 b) { _FNV_V4(a.m128_f32[i] > b.m128_f32[i] ? a.m128_f32[i] : b.m128_f32[i]); }
_FNV_SSE __m128 _mm_min_ps(__m128 a, __m128 b) { _FNV_V4(a.m128_f32[i] < b.m128_f32[i] ? a.m128_f32[i] : b.m128_f32[i]); }
_FNV_SSE __m128 _mm_add_ss(__m128 a, __m128 b) { _FNV_SS(a.m128_f32[0] + b.m128_f32[0]); }
_FNV_SSE __m128 _mm_sub_ss(__m128 a, __m128 b) { _FNV_SS(a.m128_f32[0] - b.m128_f32[0]); }
_FNV_SSE __m128 _mm_mul_ss(__m128 a, __m128 b) { _FNV_SS(a.m128_f32[0] * b.m128_f32[0]); }
_FNV_SSE __m128 _mm_div_ss(__m128 a, __m128 b) { _FNV_SS(a.m128_f32[0] / b.m128_f32[0]); }
_FNV_SSE __m128 _mm_sqrt_ss(__m128 a) { _FNV_SS(sqrtf(a.m128_f32[0])); }
_FNV_SSE __m128 _mm_rsqrt_ss(__m128 a) { _FNV_SS(1.0f / sqrtf(a.m128_f32[0])); }
_FNV_SSE __m128 _mm_rcp_ss(__m128 a) { _FNV_SS(1.0f / a.m128_f32[0]); }
_FNV_SSE __m128 _mm_max_ss(__m128 a, __m128 b) { _FNV_SS(a.m128_f32[0] > b.m128_f32[0] ? a.m128_f32[0] : b.m128_f32[0]); }
_FNV_SSE __m128 _mm_min_ss(__m128 a, __m128 b) { _FNV_SS(a.m128_f32[0] < b.m128_f32[0] ? a.m128_f32[0] : b.m128_f32[0]); }

/* ---- comparisons (all-ones lanes) */
#define _FNV_CMP(name, op) \
    _FNV_SSE __m128 _mm_##name##_ps(__m128 a, __m128 b) { __m128 r; for (int i = 0; i < 4; ++i) r.m128_u32[i] = _FNV_MASK(a.m128_f32[i] op b.m128_f32[i]); return r; } \
    _FNV_SSE __m128 _mm_##name##_ss(__m128 a, __m128 b) { __m128 r = a; r.m128_u32[0] = _FNV_MASK(a.m128_f32[0] op b.m128_f32[0]); return r; }
_FNV_CMP(cmpeq, ==)
_FNV_CMP(cmplt, <)
_FNV_CMP(cmple, <=)
_FNV_CMP(cmpgt, >)
_FNV_CMP(cmpge, >=)
#undef _FNV_CMP
_FNV_SSE __m128 _mm_cmpneq_ps(__m128 a, __m128 b) { __m128 r; for (int i = 0; i < 4; ++i) r.m128_u32[i] = _FNV_MASK(!(a.m128_f32[i] == b.m128_f32[i])); return r; }
_FNV_SSE int _mm_movemask_ps(__m128 a) { return (int)((a.m128_u32[0] >> 31) | ((a.m128_u32[1] >> 31) << 1) | ((a.m128_u32[2] >> 31) << 2) | ((a.m128_u32[3] >> 31) << 3)); }

/* ---- bitwise */
#define _FNV_BITS(name, e) _FNV_SSE __m128 _mm_##name##_ps(__m128 a, __m128 b) { __m128 r; for (int i = 0; i < 4; ++i) r.m128_u32[i] = (e); return r; }
_FNV_BITS(and, a.m128_u32[i] & b.m128_u32[i])
_FNV_BITS(or, a.m128_u32[i] | b.m128_u32[i])
_FNV_BITS(xor, a.m128_u32[i] ^ b.m128_u32[i])
_FNV_BITS(andnot, ~a.m128_u32[i] & b.m128_u32[i])
#undef _FNV_BITS

/* ---- shuffles */
_FNV_SSE __m128 _fnv_mm_shuffle_ps(__m128 a, __m128 b, unsigned imm) {
    __m128 r;
    r.m128_f32[0] = a.m128_f32[imm & 3]; r.m128_f32[1] = a.m128_f32[(imm >> 2) & 3];
    r.m128_f32[2] = b.m128_f32[(imm >> 4) & 3]; r.m128_f32[3] = b.m128_f32[(imm >> 6) & 3];
    return r;
}
_FNV_SSE __m128 _mm_shuffle_ps(__m128 a, __m128 b, unsigned int imm) { return _fnv_mm_shuffle_ps(a, b, imm); }
_FNV_SSE __m128 _mm_unpacklo_ps(__m128 a, __m128 b) { __m128 r; r.m128_f32[0] = a.m128_f32[0]; r.m128_f32[1] = b.m128_f32[0]; r.m128_f32[2] = a.m128_f32[1]; r.m128_f32[3] = b.m128_f32[1]; return r; }
_FNV_SSE __m128 _mm_unpackhi_ps(__m128 a, __m128 b) { __m128 r; r.m128_f32[0] = a.m128_f32[2]; r.m128_f32[1] = b.m128_f32[2]; r.m128_f32[2] = a.m128_f32[3]; r.m128_f32[3] = b.m128_f32[3]; return r; }
_FNV_SSE __m128 _mm_movelh_ps(__m128 a, __m128 b) { __m128 r; r.m128_f32[0] = a.m128_f32[0]; r.m128_f32[1] = a.m128_f32[1]; r.m128_f32[2] = b.m128_f32[0]; r.m128_f32[3] = b.m128_f32[1]; return r; }
_FNV_SSE __m128 _mm_movehl_ps(__m128 a, __m128 b) { __m128 r; r.m128_f32[0] = b.m128_f32[2]; r.m128_f32[1] = b.m128_f32[3]; r.m128_f32[2] = a.m128_f32[2]; r.m128_f32[3] = a.m128_f32[3]; return r; }
_FNV_SSE __m128 _mm_move_ss(__m128 a, __m128 b) { __m128 r = a; r.m128_f32[0] = b.m128_f32[0]; return r; }

/* ---- set / load / store */
_FNV_SSE __m128 _mm_setzero_ps(void) { __m128 r; r.m128_u64[0] = r.m128_u64[1] = 0; return r; }
_FNV_SSE __m128 _mm_set_ss(float x) { __m128 r = _mm_setzero_ps(); r.m128_f32[0] = x; return r; }
_FNV_SSE __m128 _mm_set1_ps(float x) { _FNV_V4(x); }
_FNV_SSE __m128 _mm_set_ps1(float x) { _FNV_V4(x); }
_FNV_SSE __m128 _mm_set_ps(float z, float y, float x, float w) { __m128 r; r.m128_f32[0] = w; r.m128_f32[1] = x; r.m128_f32[2] = y; r.m128_f32[3] = z; return r; }
_FNV_SSE __m128 _mm_setr_ps(float a, float b, float c, float d) { __m128 r; r.m128_f32[0] = a; r.m128_f32[1] = b; r.m128_f32[2] = c; r.m128_f32[3] = d; return r; }
_FNV_SSE __m128 _mm_load_ss(const float* p) { return _mm_set_ss(*p); }
_FNV_SSE __m128 _mm_load1_ps(const float* p) { return _mm_set1_ps(*p); }
_FNV_SSE __m128 _mm_load_ps1(const float* p) { return _mm_set1_ps(*p); }
_FNV_SSE __m128 _mm_load_ps(const float* p) { __m128 r; __builtin_memcpy(&r, p, 16); return r; }
_FNV_SSE __m128 _mm_loadu_ps(const float* p) { __m128 r; __builtin_memcpy(&r, p, 16); return r; }
_FNV_SSE void _mm_store_ss(float* p, __m128 a) { *p = a.m128_f32[0]; }
_FNV_SSE void _mm_store_ps(float* p, __m128 a) { __builtin_memcpy(p, &a, 16); }
_FNV_SSE void _mm_storeu_ps(float* p, __m128 a) { __builtin_memcpy(p, &a, 16); }
_FNV_SSE void _mm_stream_ps(float* p, __m128 a) { __builtin_memcpy(p, &a, 16); }
_FNV_SSE void _mm_store1_ps(float* p, __m128 a) { for (int i = 0; i < 4; ++i) p[i] = a.m128_f32[0]; }
_FNV_SSE float _mm_cvtss_f32(__m128 a) { return a.m128_f32[0]; }
_FNV_SSE int _mm_cvtss_si32(__m128 a) { return (int)__builtin_rintf(a.m128_f32[0]); }
_FNV_SSE int _mm_cvttss_si32(__m128 a) { return (int)a.m128_f32[0]; }
_FNV_SSE void _mm_prefetch(const char* p, int hint) { (void)p; (void)hint; }
extern unsigned int __fnv_mxcsr;
_FNV_SSE void _mm_setcsr(unsigned int v) { __fnv_mxcsr = v; }
_FNV_SSE unsigned int _mm_getcsr(void) { return __fnv_mxcsr; }
_FNV_SSE void _mm_sfence(void) { __atomic_thread_fence(__ATOMIC_SEQ_CST); }

/* ---- SSE2 integer */
_FNV_SSE __m128i _mm_setzero_si128(void) { __m128i r; r.m128i_u64[0] = r.m128i_u64[1] = 0; return r; }
_FNV_SSE __m128i _mm_cvtsi32_si128(int x) { __m128i r = _mm_setzero_si128(); r.m128i_i32[0] = x; return r; }
_FNV_SSE int _mm_cvtsi128_si32(__m128i a) { return a.m128i_i32[0]; }
_FNV_SSE __m128i _mm_load_si128(const __m128i* p) { __m128i r; __builtin_memcpy(&r, p, 16); return r; }
_FNV_SSE __m128i _mm_loadu_si128(const __m128i* p) { __m128i r; __builtin_memcpy(&r, p, 16); return r; }
_FNV_SSE void _mm_store_si128(__m128i* p, __m128i a) { __builtin_memcpy(p, &a, 16); }
_FNV_SSE void _mm_storeu_si128(__m128i* p, __m128i a) { __builtin_memcpy(p, &a, 16); }
_FNV_SSE __m128 _mm_castsi128_ps(__m128i a) { __m128 r; __builtin_memcpy(&r, &a, 16); return r; }
_FNV_SSE __m128i _mm_castps_si128(__m128 a) { __m128i r; __builtin_memcpy(&r, &a, 16); return r; }
_FNV_SSE __m128 _mm_cvtepi32_ps(__m128i a) { _FNV_V4((float)a.m128i_i32[i]); }
_FNV_SSE __m128i _mm_cvtps_epi32(__m128 a) { __m128i r; for (int i = 0; i < 4; ++i) r.m128i_i32[i] = (int)__builtin_rintf(a.m128_f32[i]); return r; }
_FNV_SSE __m128i _mm_cvttps_epi32(__m128 a) { __m128i r; for (int i = 0; i < 4; ++i) r.m128i_i32[i] = (int)a.m128_f32[i]; return r; }
_FNV_SSE __m128i _mm_srli_epi32(__m128i a, int n) { __m128i r; for (int i = 0; i < 4; ++i) r.m128i_u32[i] = (unsigned)n > 31 ? 0 : a.m128i_u32[i] >> n; return r; }
_FNV_SSE __m128i _mm_slli_epi32(__m128i a, int n) { __m128i r; for (int i = 0; i < 4; ++i) r.m128i_u32[i] = (unsigned)n > 31 ? 0 : a.m128i_u32[i] << n; return r; }
_FNV_SSE __m128i _mm_set1_epi16(short x) { __m128i r; for (int i = 0; i < 8; ++i) r.m128i_i16[i] = x; return r; }
_FNV_SSE __m128i _mm_set1_epi32(int x) { __m128i r; for (int i = 0; i < 4; ++i) r.m128i_i32[i] = x; return r; }
_FNV_SSE __m128i _mm_unpacklo_epi16(__m128i a, __m128i b) { __m128i r; for (int i = 0; i < 4; ++i) { r.m128i_i16[2 * i] = a.m128i_i16[i]; r.m128i_i16[2 * i + 1] = b.m128i_i16[i]; } return r; }
_FNV_SSE __m128i _mm_unpackhi_epi16(__m128i a, __m128i b) { __m128i r; for (int i = 0; i < 4; ++i) { r.m128i_i16[2 * i] = a.m128i_i16[4 + i]; r.m128i_i16[2 * i + 1] = b.m128i_i16[4 + i]; } return r; }
_FNV_SSE __m128i _mm_adds_epu16(__m128i a, __m128i b) { __m128i r; for (int i = 0; i < 8; ++i) { unsigned s = (unsigned)a.m128i_u16[i] + b.m128i_u16[i]; r.m128i_u16[i] = (unsigned short)(s > 0xFFFF ? 0xFFFF : s); } return r; }
_FNV_SSE __m128i _mm_and_si128(__m128i a, __m128i b) { __m128i r; r.m128i_u64[0] = a.m128i_u64[0] & b.m128i_u64[0]; r.m128i_u64[1] = a.m128i_u64[1] & b.m128i_u64[1]; return r; }
_FNV_SSE __m128i _mm_or_si128(__m128i a, __m128i b) { __m128i r; r.m128i_u64[0] = a.m128i_u64[0] | b.m128i_u64[0]; r.m128i_u64[1] = a.m128i_u64[1] | b.m128i_u64[1]; return r; }

/* ---- MMX */
_FNV_SSE __m64 _mm_setzero_si64(void) { __m64 r; r.m64_u64 = 0; return r; }
_FNV_SSE __m64 _mm_set_pi32(int i1, int i0) { __m64 r; r.m64_i32[0] = i0; r.m64_i32[1] = i1; return r; }
_FNV_SSE __m64 _mm_add_pi16(__m64 a, __m64 b) { __m64 r; for (int i = 0; i < 4; ++i) r.m64_i16[i] = (short)(a.m64_i16[i] + b.m64_i16[i]); return r; }
_FNV_SSE __m64 _mm_sub_pi16(__m64 a, __m64 b) { __m64 r; for (int i = 0; i < 4; ++i) r.m64_i16[i] = (short)(a.m64_i16[i] - b.m64_i16[i]); return r; }
_FNV_SSE __m64 _mm_cmpgt_pi16(__m64 a, __m64 b) { __m64 r; for (int i = 0; i < 4; ++i) r.m64_i16[i] = a.m64_i16[i] > b.m64_i16[i] ? -1 : 0; return r; }
_FNV_SSE __m64 _mm_cmpeq_pi16(__m64 a, __m64 b) { __m64 r; for (int i = 0; i < 4; ++i) r.m64_i16[i] = a.m64_i16[i] == b.m64_i16[i] ? -1 : 0; return r; }
_FNV_SSE __m64 _mm_and_si64(__m64 a, __m64 b) { __m64 r; r.m64_u64 = a.m64_u64 & b.m64_u64; return r; }
_FNV_SSE __m64 _mm_or_si64(__m64 a, __m64 b) { __m64 r; r.m64_u64 = a.m64_u64 | b.m64_u64; return r; }
_FNV_SSE __m64 _mm_srli_si64(__m64 a, int n) { __m64 r; r.m64_u64 = (unsigned)n > 63 ? 0 : a.m64_u64 >> n; return r; }
_FNV_SSE __m64 _mm_srli_pi16(__m64 a, int n) { __m64 r; for (int i = 0; i < 4; ++i) r.m64_u16[i] = (unsigned)n > 15 ? 0 : (unsigned short)(a.m64_u16[i] >> n); return r; }
_FNV_SSE __m64 _mm_slli_pi16(__m64 a, int n) { __m64 r; for (int i = 0; i < 4; ++i) r.m64_u16[i] = (unsigned)n > 15 ? 0 : (unsigned short)(a.m64_u16[i] << n); return r; }
_FNV_SSE __m64 _mm_unpacklo_pi32(__m64 a, __m64 b) { __m64 r; r.m64_i32[0] = a.m64_i32[0]; r.m64_i32[1] = b.m64_i32[0]; return r; }
_FNV_SSE __m64 _mm_unpacklo_pi16(__m64 a, __m64 b) { __m64 r; r.m64_i16[0] = a.m64_i16[0]; r.m64_i16[1] = b.m64_i16[0]; r.m64_i16[2] = a.m64_i16[1]; r.m64_i16[3] = b.m64_i16[1]; return r; }
_FNV_SSE void _mm_empty(void) {}
}

#undef _FNV_V4
#undef _FNV_SS
#undef _FNV_MASK
