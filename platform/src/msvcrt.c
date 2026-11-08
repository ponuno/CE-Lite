/* msvcrt.c: the MSVC C++ runtime the compiled code calls: throw, dynamic_cast, pure calls. */
#include <string.h>
#include "plat.h"
#include <math.h>

/* MSVC RTTI (32-bit: absolute pointers; clang emits the same for armv6k-windows-msvc) */
typedef struct { void* vftable; void* spare; char name[1]; } TypeDescriptor;
typedef struct { int32_t mdisp, pdisp, vdisp; } PMD;
typedef struct ClassHierarchyDescriptor ClassHierarchyDescriptor;
typedef struct {
    TypeDescriptor* pTypeDescriptor;
    DWORD numContainedBases;
    PMD where;
    DWORD attributes;
} BaseClassDescriptor;
struct ClassHierarchyDescriptor {
    DWORD signature;
    DWORD attributes;               /* 1 = multiple inheritance, 2 = virtual inheritance */
    DWORD numBaseClasses;           /* the class itself first, then all bases depth-first */
    BaseClassDescriptor** pBaseClassArray;
};
typedef struct {
    DWORD signature;
    DWORD offset;                   /* of this vfptr in the complete object */
    DWORD cdOffset;                 /* constructor displacement (virtual bases) */
    TypeDescriptor* pTypeDescriptor;
    ClassHierarchyDescriptor* pClassDescriptor;
} CompleteObjectLocator;

#define CHD_MULTINH  1
#define CHD_VIRTINH  2
#define BCD_NOTVISIBLE 0x1
#define BCD_AMBIGUOUS  0x2

/* The same class can have a type descriptor in the exe's data and one in a compiled unit:
 * compare the decorated names. */
static int same_type(const TypeDescriptor* a, const TypeDescriptor* b)
{
    return a == b || (a && b && !strcmp(a->name, b->name));
}

static const char* type_name(const TypeDescriptor* t) { return t ? t->name : "(null)"; }

static CompleteObjectLocator* col_of(void* obj) { return (*(CompleteObjectLocator***)obj)[-1]; }

static char* complete_object(void* obj)
{
    CompleteObjectLocator* col = col_of(obj);
    char* p = (char*)obj - col->offset;
    if (col->cdOffset) p -= *(int32_t*)((char*)obj - col->cdOffset);
    return p;
}

static ptrdiff_t pmd_offset(char* complete, const PMD* w)
{
    ptrdiff_t off = w->mdisp;
    if (w->pdisp >= 0)
        off += w->pdisp + *(int32_t*)(*(char**)(complete + w->pdisp) + w->vdisp);
    return off;
}

/* the base class descriptor of TargetType inside the complete object, as MSVC's runtime picks it:
 * single inheritance: the one match; otherwise prefer the target that contains the source subobject
 * (a down-cast), else the only public unambiguous one (a cross-cast). */
static BaseClassDescriptor* find_target(char* complete, CompleteObjectLocator* col, const TypeDescriptor* src,
                                        ptrdiff_t src_off, const TypeDescriptor* target)
{
    ClassHierarchyDescriptor* chd = col->pClassDescriptor;
    BaseClassDescriptor** b = chd->pBaseClassArray;
    DWORD n = chd->numBaseClasses;
    if (!(chd->attributes & (CHD_MULTINH | CHD_VIRTINH)))
    {
        for (DWORD i = 0; i < n; ++i)
            if (same_type(b[i]->pTypeDescriptor, target) && !(b[i]->attributes & BCD_NOTVISIBLE)) return b[i];
        return NULL;
    }
    /* the source subobject */
    long s = -1;
    for (DWORD i = 0; i < n; ++i)
        if (same_type(b[i]->pTypeDescriptor, src) && pmd_offset(complete, &b[i]->where) == src_off) { s = (long)i; break; }
    BaseClassDescriptor* containing = NULL;
    BaseClassDescriptor* only = NULL;
    int publics = 0;
    for (DWORD i = 0; i < n; ++i)
    {
        if (!same_type(b[i]->pTypeDescriptor, target)) continue;
        if (s >= 0 && (long)i <= s && s <= (long)(i + b[i]->numContainedBases) && !(b[i]->attributes & BCD_NOTVISIBLE))
        {
            if (!containing) containing = b[i];
        }
        if (!(b[i]->attributes & (BCD_NOTVISIBLE | BCD_AMBIGUOUS))) { only = b[i]; ++publics; }
    }
    if (containing) return containing;
    return publics == 1 ? only : NULL;
}

#if defined(__3DS__)
#define RT_CODE_LO 0x00100000u
#define RT_CODE_HI 0x00a00000u
#define RT_VT_LO   0x00100000u
#define RT_VT_HI   0x00d00000u
#else
#define RT_CODE_LO 0x00010000u
#define RT_CODE_HI 0x00a5d000u
#define RT_VT_LO   0x00a00000u
#define RT_VT_HI   0x00e78000u
#endif

void* __RTDynamicCast(void* inptr, int32_t VfDelta, void* SrcType, void* TargetType, BOOL isReference)
{
    if (!inptr) return NULL;
    /* A raw form ID (e.g. 0x00134C13) or any other value below the writable image is exe code/rodata, not a C++
     * object: there is no vtable to walk. Forms created by the loader are in .data/.bss or the game heap. */
    extern char __data_start[];
    uintptr_t obj = (uintptr_t)inptr;
    if (obj < 0x10000 || obj < (uintptr_t)__data_start || obj >= 0x40000000 || (obj & 3)) return NULL;
    /* A corrupted object can have a pointer to a data object (e.g. libctru's defaultConsole) where its vtable
     * belongs. Walking that as RTTI ends in an undefined-instruction jump; return null instead. */
    uintptr_t vt = *(uintptr_t*)inptr;
    if (vt < RT_VT_LO || vt >= RT_VT_HI || (vt & 3)) return NULL;
    uintptr_t first = *(uintptr_t*)vt;
    if (first < RT_CODE_LO || first >= RT_CODE_HI)
    {
        static int logged;
        if (logged++ < 8)
            plat_log("dynamic_cast: object %p has vt %p (first %p, not code), returning null\n", inptr, (void*)vt, (void*)first);
        return NULL;
    }
    char* complete = complete_object(inptr);
    CompleteObjectLocator* col = col_of(inptr);
    char* src = (char*)inptr - VfDelta;
    BaseClassDescriptor* t = find_target(complete, col, (TypeDescriptor*)SrcType, src - complete, (TypeDescriptor*)TargetType);
    if (t) return complete + pmd_offset(complete, &t->where);
    if (isReference)
        plat_fatal("dynamic_cast<%s&> of a %s failed (std::bad_cast)", type_name((TypeDescriptor*)TargetType), type_name(col->pTypeDescriptor));
    return NULL;
}

/* dynamic_cast<void*>: the complete object */
void* __RTCastToVoid(void* inptr) { return inptr ? complete_object(inptr) : NULL; }

/* typeid(*p) */
void* __RTtypeid(void* inptr)
{
    if (!inptr) plat_fatal("typeid of a null pointer (std::bad_typeid)");
    return col_of(inptr)->pTypeDescriptor;
}

/* the same, under the names some units and the exe use */
void* _FNV_DynamicCast(void* p, int d, const void* s, const void* t, int r) { return __RTDynamicCast(p, d, (void*)s, (void*)t, r); }
void* __fnv_F_00ec43fb(void* p, int d, void* s, void* t, int r) { return __RTDynamicCast(p, d, s, t, r); }

/* ---------------- throw ----------------
 * The units are built without exception handlers (decompcc: -fcxx-exceptions, no -fexceptions),
 * so a throw cannot be caught: report what was thrown and stop. */
typedef struct { DWORD properties; TypeDescriptor* pType; PMD thisDisplacement; int32_t sizeOrOffset; void* copyFunction; } CatchableType;
typedef struct { int32_t n; CatchableType* types[1]; } CatchableTypeArray;
typedef struct { DWORD attributes; void* pmfnUnwind; void* pForwardCompat; CatchableTypeArray* pCatchableTypeArray; } ThrowInfo;

void _CxxThrowException(void* obj, ThrowInfo* ti)
{
    if (!obj && !ti) plat_fatal("throw; (rethrow) outside a handler");
    const char* name = "?";
    const char* what = NULL;
    if (ti && ti->pCatchableTypeArray && ti->pCatchableTypeArray->n > 0)
    {
        CatchableTypeArray* a = ti->pCatchableTypeArray;
        name = type_name(a->types[0]->pType);
        for (int32_t i = 0; i < a->n; ++i)
            if (!strcmp(type_name(a->types[i]->pType), ".?AVexception@std@@"))
            {   /* std::exception: vftable[1] is what() */
                char* sub = (char*)obj + a->types[i]->thisDisplacement.mdisp;
                const char* (*fn)(void*) = (const char* (*)(void*))(*(void***)sub)[1];
                what = fn(sub);
                break;
            }
    }
    plat_fatal("C++ exception thrown: %s%s%s", name, what ? ": " : "", what ? what : "");
}

void _purecall(void) { plat_fatal("pure virtual function call"); }
int _purecall_handler_stub(void) { plat_fatal("pure virtual function call"); }

void RaiseException(DWORD code, DWORD flags, DWORD n, const uintptr_t* args)
{
    (void)flags;
    if (code == 0x406D1388 && n >= 3 && args)   /* MSVC "set thread name" */
    {
        const char* nm = (const char*)args[1];
        plat_log("thread name: %s\n", nm ? nm : "(null)");
        return;
    }
    plat_fatal("RaiseException(%#x)", (unsigned)code);
}

void RtlUnwind(void* frame, void* ip, void* rec, void* ret)
{
    (void)frame; (void)ip; (void)rec; (void)ret;
    plat_fatal("RtlUnwind (SEH) is not supported");
}

void _invalid_parameter_noinfo(void) { plat_fatal("CRT: invalid parameter"); }

/* /GS: the exe's __security_check_cookie (cookie in ecx on x86); nothing to check here */
void __fnv_F_00ec408c(uintptr_t cookie) { (void)cookie; }

/* The exe's FUN_00ec6054, double(double): the decompilation normalises vectors with 1/FUN_00ec6054(x*x+y*y+z*z), so it is
 * sqrt (an x87 fsqrt wrapper in the exe's CRT). Static constructors call it too: returning 0 there gave zero constants. */
double __fnv_F_00ec6054(double x) { return sqrt(x); }

/* NiMalloc/NiFree: the decompilation declares them as plain extern functions without a definition
 * (the real ones are 0x00aa1070 and 0x00aa10f0 in nimemorydefines/nicontrollersequence). An undefined
 * stub returned its argument: _NiMalloc(size) "returned" the size and the caller then wrote to it. */
extern void* __fnv_F_00aa1070(unsigned int);
extern void __fnv_F_00aa10f0(void*);
void* _NiMalloc(unsigned int n) { return __fnv_F_00aa1070(n); }
void _NiFree(void* p) { __fnv_F_00aa10f0(p); }
void _NiFreeAlias(void* p) { __fnv_F_00aa10f0(p); }
void _NiFreeC30(void* p) { __fnv_F_00aa10f0(p); }
void _NiFreeE81(void* p) { __fnv_F_00aa10f0(p); }

/* InterlockedIncrement declared inside a decompilation namespace (nicolorinterpolator.cpp, NiColorInterpolator ctor):
 * the soft stub returned its argument, which is harmless, but the reference count was never incremented. */
long fnv_ii_00a3bd10(long* p) __asm__("\"?InterlockedIncrement~fnv_00a3bd10~~YAJPAJ~Z\"");
long fnv_ii_00a3bd10(long* p) { return __atomic_add_fetch(p, 1, __ATOMIC_SEQ_CST); }

/* __ehvec_ctor (MSVC eh_vector_constructor_iterator): constructs `count` elements of `size` bytes with a thiscall constructor.
 * Not compiled from the decompilation (it was a compiler helper, 0x00ec782f), so every `new T[n]`/static T a[n] of a class with a
 * constructor left its elements unconstructed. On an exception the real one runs the destructor over the finished elements;
 * there are no exceptions here. */
void __fnv_F_00ec782f(void* arr, unsigned size, int count, void (*ctor)(void*), void (*dtor)(void*))
{
    (void)dtor;
    for (int i = 0; i < count; ++i) ctor((char*)arr + (unsigned)i * size);
}

/* ---- Havok memory router shim (до замены на Jolt) ----
 * 0xc85750 = hkMemoryRouter::getInstance(); +16 = heap allocator (hkMemoryAllocator).
 * vtbl: 0 dtor, 1 blockAlloc(n), 2 blockFree(p,n), 3 bufAlloc(int&), 4 bufFree(p,n), 5 bufRealloc */
#include <stdlib.h>
typedef struct hk_alloc { void **vt; } hk_alloc;
static void  hk_nop(hk_alloc *s) { (void)s; }
static void *hk_balloc(hk_alloc *s, int n) { (void)s; return malloc(n > 0 ? n : 1); }
static void  hk_bfree(hk_alloc *s, void *p, int n) { (void)s; (void)n; free(p); }
static void *hk_bufalloc(hk_alloc *s, int *n) { (void)s; return malloc(*n > 0 ? *n : 1); }
static void *hk_bufrealloc(hk_alloc *s, void *p, int old, int *n) { (void)s; (void)old; return realloc(p, *n > 0 ? *n : 1); }
static void *hk_vt[16] = { (void*)hk_nop, (void*)hk_balloc, (void*)hk_bfree, (void*)hk_bufalloc,
                           (void*)hk_bfree, (void*)hk_bufrealloc, (void*)hk_nop, (void*)hk_nop,
                           (void*)hk_nop, (void*)hk_nop, (void*)hk_nop, (void*)hk_nop,
                           (void*)hk_nop, (void*)hk_nop, (void*)hk_nop, (void*)hk_nop };
static hk_alloc hk_heap = { hk_vt };
static int hk_router[16];
void *__fnv_F_00c85750(void)
{
    if (!hk_router[4]) { hk_router[0]=hk_router[1]=hk_router[2]=hk_router[3]=hk_router[5]=hk_router[6]=(int)(long)&hk_heap; hk_router[4]=(int)(long)&hk_heap; }
    return hk_router;
}

/* hkMemorySystem shim: DAT_01268418 = hkMemorySystem::s_instance.
 * vtbl slot 3 (+12) = threadInit(router, name, flags): point every allocator of the router at our heap. */
static void *hk_ms_threadinit(void *self, int *router, const char *name, int flags)
{
    (void)self; (void)name; (void)flags;
    for (int i = 0; i < 9; i++) router[i] = (int)(long)&hk_heap;
    return 0;
}
static void *hk_ms_vt[24] = { (void*)hk_nop, (void*)hk_nop, (void*)hk_nop, (void*)hk_ms_threadinit,
                              (void*)hk_nop, (void*)hk_nop, (void*)hk_nop, (void*)hk_nop };
static void *hk_ms_obj[4] = { hk_ms_vt };
extern void *__fnv_D_01268418;
extern void *__fnv_D_012681d4;
void fnv_hkshim_init(void)
{
    static int hkst[16];
    __fnv_D_01268418 = hk_ms_obj;
    __fnv_D_012681d4 = hkst;
}
