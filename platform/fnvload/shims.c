/* shims.c: functions the decompilation declares out of line but that no unit defines and stitch cannot map by name
 * (template members of Gamebryo classes). Each one is the trivial semantics of the original, under its MS-mangled name
 * ('@' is '~' for GNU ld). Found from the log of a run ("FATAL: missing: <name>"), added one by one. */
#include <stdint.h>

/* NiRefObject: vtable at +0, reference count at +4 */
static inline void niref_inc(void* o) { __atomic_add_fetch((volatile int32_t*)((char*)o + 4), 1, __ATOMIC_SEQ_CST); }

/* NiPointer<T>::NiPointer(T*): store, add a reference (MSVC constructors return this) */
#define NIPOINTER_CTOR(fn, name) \
    void* fn(void** self, void* obj) __asm__("\"" name "\""); \
    void* fn(void** self, void* obj) { *self = obj; if (obj) niref_inc(obj); return self; }

NIPOINTER_CTOR(shim_NiPointer_QueuedFile_ctor, "??0?$NiPointer~VQueuedFile~~~~QAA~PAVQueuedFile~~~Z")
NIPOINTER_CTOR(shim_NiPointer_LoadedFile_ctor, "??0?$NiPointer~ULoadedFile~fnv_00447a40~~~~QAA~PAULoadedFile~fnv_00447a40~~~Z")
