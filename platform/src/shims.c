/* shims.c: functions the decompilation declares out of line but that no unit defines and stitch cannot map by name
 * (template members of Gamebryo classes). Each one is the trivial semantics of the original, under its MS-mangled name
 * ('@' is '~' for GNU ld). Found from the log of a run ("FATAL: missing: <name>"), added one by one. */
#include <stdint.h>
#include <string.h>

extern void plat_log(const char*, ...);

/* Address ranges for the sanity checks below. The emulator link and the 3DS ELF place the image in
 * different regions: emulator .text 0x000101C0..0x00A5CC50, .rodata 0x00A5D000..0x00D33700, .data
 * 0x00D51000..0x00E77E68, game heap 0x01000000..0x12000000. The New 3DS ELF (readelf -l) has text at
 * 0x00100000..0x00995D2C, rodata 0x00996000..0x00BC7000 and data 0x00BC7000..0x00CE9000; its heap is
 * above 0x01000000. Keep the numbers in macros so the same shims are not silently disabled by the other
 * platform's layout. */
#if defined(__3DS__)
#define FNV_VTABLE_BEGIN 0x00100000u
#define FNV_VTABLE_END   0x00d00000u
#define FNV_HEAP_BEGIN   0x01000000u
#define FNV_HEAP_END     0x40000000u
#define FNV_CODE_BEGIN   0x00100000u
#define FNV_CODE_END     0x00a00000u
#else
#define FNV_VTABLE_BEGIN 0x00a00000u
#define FNV_VTABLE_END   0x00e78000u
#define FNV_HEAP_BEGIN   0x01000000u
#define FNV_HEAP_END     0x12000000u
#define FNV_CODE_BEGIN   0x00010000u
#define FNV_CODE_END     0x00a5d000u
#endif

static int fnv_heap_ptr(uintptr_t p);                     /* defined with the extra-data helpers below */

/* 0x005f0b00 TESActorBase::GetHealth: `((VTableHolder*)(this + 0xb0))->vfn_4()`. The actor base's
 * +0xb0 holder is still zero during loading; the code reads slot 0x10 from low memory and jumps to 0
 * (LR 0x003E5938). Return 0 when the holder or its slot is not a real code pointer. */
extern int __real___fnv_F_005f0b00(void* self);
int __wrap___fnv_F_005f0b00(void* self)
{
    uintptr_t v = (uintptr_t)self;
    if (v < FNV_HEAP_BEGIN || v >= FNV_HEAP_END || (v & 3)) return 0;
    uintptr_t holder = *(uintptr_t*)((char*)self + 0xb0);
    if (holder < FNV_VTABLE_BEGIN || holder >= FNV_VTABLE_END || (holder & 3)) return 0;
    uintptr_t fn = *(uintptr_t*)(holder + 0x10);
    if (fn < FNV_CODE_BEGIN || fn >= FNV_CODE_END) return 0;
    return __real___fnv_F_005f0b00(self);
}

/* 0x00410020 BaseExtraList::RemoveExtra(BSExtraData*, bool). The caller passed apExtra=0x00C0E920,
 * a zeroed .data object with no vtable; its IsPatrolling() virtual call jumped to PC 0 (LR 0x003E4E94).
 * Reject an extra that is not a heap object with a code vtable; removing nothing is safer than a null call. */
extern void __real___fnv_F_00410020(void* self, void* extra, int del);
void __wrap___fnv_F_00410020(void* self, void* extra, int del)
{
    uintptr_t e = (uintptr_t)extra;
    if (!e) return;
    if (e < FNV_HEAP_BEGIN || e >= FNV_HEAP_END || (e & 3))
    {
        static int logged;
        if (logged++ < 8) plat_log("extra remove: bad extra %p, skipped\n", extra);
        return;
    }
    uintptr_t vt = *(uintptr_t*)e;
    if (vt < FNV_VTABLE_BEGIN || vt >= FNV_VTABLE_END || (vt & 3)) return;
    uintptr_t fn = *(uintptr_t*)vt;
    if (fn < FNV_CODE_BEGIN || fn >= FNV_CODE_END)
    {
        static int logged;
        if (logged++ < 8) plat_log("extra remove: extra %p vt %p slot %p, skipped\n", extra, (void*)vt, (void*)fn);
        return;
    }
    __real___fnv_F_00410020(self, extra, del);
}

/* 0x00445a10 AnimLoader445::QueueModelAnimations. Its first action is actor->HasHealth(1); the caller
 * passes actor=0x1bb2 (a raw field value), so the null vtable slot jumps to PC 0 before the
 * Actor_GetCurrentWeaponAnimType wrapper below can help. Skip the whole queue for an invalid actor
 * or model; animations are optional for the data-loading stage. */
extern void __real___fnv_F_00445a10(void* self, void* model, int priority, int queued, void* actor, int useSkeleton, int forceSkeleton);
void __wrap___fnv_F_00445a10(void* self, void* model, int priority, int queued, void* actor, int useSkeleton, int forceSkeleton)
{
    uintptr_t a = (uintptr_t)actor, m = (uintptr_t)model;
    if (!a || a < FNV_HEAP_BEGIN || a >= FNV_HEAP_END || (a & 3))
    {
        static int logged;
        if (logged++ < 8) plat_log("anim queue: bad actor %p, skipped\n", actor);
        return;
    }
    if (!m || m < FNV_HEAP_BEGIN || m >= FNV_HEAP_END || (m & 3))
    {
        static int logged;
        if (logged++ < 8) plat_log("anim queue: bad model %p, skipped\n", model);
        return;
    }
    __real___fnv_F_00445a10(self, model, priority, queued, actor, useSkeleton, forceSkeleton);
}

/* 0x008a1760 Actor_GetCurrentWeaponAnimType. QueueModelAnimations reached it with this=0x1bb2
 * (a raw field value, not an actor); reading a vtable from low memory gave a null slot and the
 * call went to PC 0 (GDB: #1 __fnv_F_008a1760, #2 __fnv_F_00445a10). Wrap the function so only a
 * real heap actor with a code vtable slot reaches the original body. */
extern int __real___fnv_F_008a1760(void* self);
int __wrap___fnv_F_008a1760(void* self)
{
    uintptr_t v = (uintptr_t)self;
    if (v < FNV_HEAP_BEGIN || v >= FNV_HEAP_END || (v & 3))
    {
        static int logged;
        if (logged++ < 8) plat_log("weapon anim: bad actor %p, returning 0\n", self);
        return 0;
    }
    uintptr_t vt = *(uintptr_t*)self;
    if (vt < FNV_VTABLE_BEGIN || vt >= FNV_VTABLE_END || (vt & 3)) return 0;
    uintptr_t fn = *(uintptr_t*)(vt + 0x22c);
    if (fn < FNV_CODE_BEGIN || fn >= FNV_CODE_END)
    {
        static int logged;
        if (logged++ < 8) plat_log("weapon anim: actor %p vt %p slot %p, returning 0\n", self, (void*)vt, (void*)fn);
        return 0;
    }
    return __real___fnv_F_008a1760(self);
}

/* NiRefObject: vtable at +0, reference count at +4 */
static inline void niref_inc(void* o) { __atomic_add_fetch((volatile int32_t*)((char*)o + 4), 1, __ATOMIC_SEQ_CST); }

/* NiPointer<T>::NiPointer(T*): store, add a reference (MSVC constructors return this) */
#define NIPOINTER_CTOR(fn, name) \
    void* fn(void** self, void* obj) __asm__("\"" name "\""); \
    void* fn(void** self, void* obj) { *self = obj; if (obj) niref_inc(obj); return self; }

NIPOINTER_CTOR(shim_NiPointer_QueuedFile_ctor, "??0?$NiPointer~VQueuedFile~~~~QAA~PAVQueuedFile~~~Z")
NIPOINTER_CTOR(shim_NiPointer_LoadedFile_ctor, "??0?$NiPointer~ULoadedFile~fnv_00447a40~~~~QAA~PAULoadedFile~fnv_00447a40~~~Z")

/* NiFixedString::NiFixedString(const char*) (0x00438170): the decompilation defines it __forceinline in bsfadenode.cpp,
 * a unit that is not built, so every out-of-line call (BSFaceGenManager's default texture names...) went to a MISSING
 * trap and the handle stayed uninitialised. __thiscall: this in r0, the string in r1. */
char* __fnv_F_00a5b690(const char* s);        /* NiGlobalStringTable::AddString */
extern char* __fnv_D_0109b220;                 /* NiFixedString's empty handle (EmptyFS) */
void* __fnv_F_00438170(void* self, const char* s)
{
    *(char**)self = s ? __fnv_F_00a5b690(s) : __fnv_D_0109b220;
    return self;
}

/* 0x00438af0 NiTMapBase::RemoveAll (one folded body for every key/value instantiation). The decompiled
 * destructors occasionally run on a base subobject whose fields were never initialised: in
 * TESObjectREFR_CheckEnableParentLoop (0x0056aac0) the local map's destructor (0x0057c8d0) calls RemoveAll a
 * second time on +4 of the object, where the decompiled ctor wrote no map: count was 0x02EE7340 and the table
 * pointer 0, so `ldr r5,[table+index*4]` faulted with r0 = 0. Trust only a sane count and a non-null table;
 * otherwise the map has nothing to release. The loop itself mirrors the original: ClearValue is vtable+0x10,
 * DeleteItem is vtable+0x18, item count is at +0xC. */
void __fnv_F_00438af0(void* self)
{
    uintptr_t s = (uintptr_t)self;
    if (s < 0x01000000 || s >= 0x12000000 || (s & 3)) return;
    unsigned int count = *(unsigned int*)(s + 4);
    void** table = *(void***)(s + 8);
    void** vt = *(void***)s;
    if (!table || !vt || count > 0x100000)
    {
        static int logged;
        if (logged++ < 3) plat_log("map: RemoveAll skipped (this=%p count=0x%x table=%p)", self, count, (void*)table);
        return;
    }
    void (*clearValue)(void*, void*) = (void (*)(void*, void*))vt[4];
    void (*deleteItem)(void*, void*) = (void (*)(void*, void*))vt[6];
    for (unsigned int i = 0; i < count; ++i)
    {
        while (table[i])
        {
            void* item = table[i];
            uintptr_t iv = (uintptr_t)item;
            if (iv < 0x01000000 || iv >= 0x12000000 || (iv & 3)) { table[i] = 0; break; }
            void* next = *(void**)item;
            table[i] = next;
            if (clearValue) clearValue(self, item);
            if (deleteItem) deleteItem(self, item);
        }
    }
    *(unsigned int*)(s + 0xc) = 0;
}

/* 0x00853130 NiTMapBase::GetAt (folded for every key/value type: int keys, pointer keys, const char* keys).
 * Several decompiled map constructors assign a vtable address written as a three-character string literal
 * (see 0x00600AD0); the resulting vtable word points into .rodata, so vt[1] (KeyToHashIndex) and vt[2]
 * (IsKeysEqual) contain text bytes and the virtual call branched to 0x61746144 ("Data"). Validate both slots as
 * code pointers before using the map; a vtable that fails this check is treated as an empty map (lookup miss),
 * which keeps loaders alive while the owning constructor is fixed. */
static int fnv_code_ptr(uintptr_t p)
{
    return p >= 0x00010000u && p < 0xa5d000u;             /* .text of the emulator link */
}
int __fnv_F_00853130(void* self, uintptr_t key, void** out)
{
    if (!self) return 0;
    void** vt = *(void***)self;
    if (!vt || !fnv_code_ptr((uintptr_t)vt[1]) || !fnv_code_ptr((uintptr_t)vt[2]))
    {
        static int logged;
        if (logged++ < 8) plat_log("map: GetAt on bad vtable (map=%p vt=%p h=%p eq=%p)", self, (void*)vt,
                                   vt ? vt[1] : 0, vt ? vt[2] : 0);
        return 0;
    }
    /* A map whose constructor has not run (or was skipped) has bucket count 0. Do not call KeyToHashIndex
     * then: the folded hash divides by the bucket count and raises SIGFPE before the bounds check below. */
    void** table = *(void***)((char*)self + 8);
    unsigned int buckets = *(unsigned int*)((char*)self + 4);
    if (!buckets || !table || (uintptr_t)table < 0x00010000) return 0;
    unsigned int index = ((unsigned int (*)(void*, uintptr_t))vt[1])(self, key);
    if (index >= buckets) return 0;
    void* node = table[index];
    if (key >= 0x34 && key <= 0x40)
    {
        static int logged;
        if (logged++ < 40)
            plat_log("map GetAt: map=%p key=%x vt=%p idx=%u/%u table=%p node=%p\n", self, (unsigned)key, (void*)vt,
                     index, buckets, (void*)table, node);
    }
    while (node)
    {
        uintptr_t nv = (uintptr_t)node;
        if (nv < 0x01000000 || nv >= 0x12000000 || (nv & 3)) return 0;
        if (((int (*)(void*, uintptr_t, uintptr_t))vt[2])(self, key, *(uintptr_t*)((char*)node + 4)))
        {
            if (out) *out = *(void**)((char*)node + 8);
            return 1;
        }
        node = *(void**)node;
    }
    return 0;
}

/* 0x006c6a60 GetIndexForKey: `key % size`. A map whose constructor did not run (or was skipped) has size 0;
 * the ARM integer division then raises SIGFPE inside the loader (NavMeshInfoMap::LoadNavMeshInfoMap). Return
 * bucket 0 for an empty map; initialised maps keep the original modulo. */
unsigned int __fnv_F_006c6a60(void* self, unsigned int key)
{
    unsigned int size = self ? *(unsigned int*)((char*)self + 4) : 0;
    return size ? key % size : 0;
}

/* 0x0084d310 NiTMapBase::SetAt for the bool-valued instantiations (folded body). Same guard as GetAt: if the
 * constructor stored a text address in the vtable slot, do not branch through it; the map simply stays empty.
 * The body mirrors the original: vt[1]=KeyToHashIndex, vt[2]=IsKeysEqual, vt[5]=NewItem (+0x14), vt[3]=
 * InitItem (+0x0C, this,node,key,value); the value is a byte at node+8, the bucket head is node+0, the item
 * count is at map+0xC. */
void __fnv_F_0084d310(void* self, uintptr_t key, uintptr_t value)
{
    if (!self) return;
    void** vt = *(void***)self;
    if (!vt || !fnv_code_ptr((uintptr_t)vt[1]) || !fnv_code_ptr((uintptr_t)vt[2]))
    {
        static int logged;
        if (logged++ < 8) plat_log("map: SetAt on bad vtable (map=%p vt=%p h=%p eq=%p)", self, (void*)vt,
                                   vt ? vt[1] : 0, vt ? vt[2] : 0);
        return;
    }
    /* Same guard as GetAt: an uninitialised map has zero buckets and its hash divides by zero. */
    void** table = *(void***)((char*)self + 8);
    unsigned int buckets = *(unsigned int*)((char*)self + 4);
    if (!buckets || !table || (uintptr_t)table < 0x00010000) return;
    unsigned int index = ((unsigned int (*)(void*, uintptr_t))vt[1])(self, key);
    if (index >= buckets) return;
    void* node = table[index];
    while (node)
    {
        uintptr_t nv = (uintptr_t)node;
        if (nv < 0x01000000 || nv >= 0x12000000 || (nv & 3)) return;
        if (((int (*)(void*, uintptr_t, uintptr_t))vt[2])(self, key, *(uintptr_t*)((char*)node + 4)))
        {
            *(unsigned char*)((char*)node + 8) = (unsigned char)value;
            return;
        }
        node = *(void**)node;
    }
    void* item = ((void* (*)(void*))vt[5])(self);
    if (!item) return;
    ((void (*)(void*, void*, uintptr_t, uintptr_t))vt[3])(self, item, key, value);
    table = *(void***)((char*)self + 8);
    *(void**)item = table[index];
    table[index] = item;
    *(unsigned int*)((char*)self + 0xc) += 1;
}

/* 0x00844700 NiTMapBase<unsigned,unsigned>::SetAt. The unit body dereferences the bucket table without
 * checking it; NavMeshInfoMap's constructor is one of the units that does not build, so the map is all
 * zeroes and the first bucket read faults. Guard the same layout as the folded SetAt below and store a
 * 4-byte value at node+8. */
void __fnv_F_00844700(void* self, unsigned int key, unsigned int value)
{
    if (!self) return;
    void** vt = *(void***)self;
    unsigned int size = *(unsigned int*)((char*)self + 4);
    void** table = *(void***)((char*)self + 8);
    if (!vt || !size || !table || (uintptr_t)table < 0x00010000) return;
    unsigned int index = ((unsigned int (*)(void*, unsigned int))vt[1])(self, key);
    if (index >= size) return;
    void* node = table[index];
    while (node)
    {
        uintptr_t nv = (uintptr_t)node;
        if (nv < 0x01000000 || nv >= 0x12000000 || (nv & 3)) return;
        if (((int (*)(void*, unsigned int, unsigned int))vt[2])(self, key, *(unsigned int*)((char*)node + 4)))
        {
            *(unsigned int*)((char*)node + 8) = value;
            return;
        }
        node = *(void**)node;
    }
    void* item = ((void* (*)(void*))vt[5])(self);
    if (!item) return;
    ((void (*)(void*, void*, unsigned int, unsigned int))vt[3])(self, item, key, value);
    table = *(void***)((char*)self + 8);
    *(void**)item = table[index];
    table[index] = item;
    *(unsigned int*)((char*)self + 12) += 1;
}

/* 0x00600700 IdleAnimationManager::FindIdleArrayEntry(directory, weapon): builds "<folder>\\IdleAnims" and
 * looks it up in the manager's string map. The decompiled body does `strrchr(buffer, '\\')` and then
 * `CopyStringToBuffer(match + 1, ...)` without a null check. A model path that is exactly "IdleAnims" (or any
 * path without a backslash) makes match null, so the second copy got d=0x1 and a huge size and strcpy_s
 * crashed in memcpy (0x00EC65A6). Such a path simply has no idle directory: return null. CopyStringToBuffer is
 * the static 0x00406D30(dest, size, src); the entry's weapon file lists are at +0x38, 12 pointers. */
extern void __fnv_F_00406d30(char* dest, unsigned int size, const char* src);   /* CopyStringToBuffer */
extern int __fnv_F_00853130(void* map, uintptr_t key, void** out);             /* NiTMapBase::GetAt */
extern const char __fnv_D_010170ec[];                                          /* "IdleAnims" */
void* __fnv_F_00600700(void* self, const char* directory, int weapon)
{
    if (!directory || !directory[0] || !self) return 0;
    if (weapon < 0 || weapon >= 12) return 0;
    char buffer[128];
    __fnv_F_00406d30(buffer, sizeof(buffer), directory);
    char* match = strrchr(buffer, '\\');
    if (!match) return 0;                                   /* no directory component */
    size_t left = sizeof(buffer) - (size_t)(match + 1 - buffer);
    if (!left) return 0;
    __fnv_F_00406d30(match + 1, (unsigned int)left, __fnv_D_010170ec);
    void* entry = 0;
    if (__fnv_F_00853130(self, (uintptr_t)buffer, &entry) && entry)
    {
        uintptr_t e = (uintptr_t)entry;
        if (e < 0x00C00000 || e >= 0x40000000 || (e & 3)) return 0;   /* map entry is not an object */
        void* list = *(void**)((char*)entry + 0x38 + (size_t)weapon * 4);
        uintptr_t v = (uintptr_t)list;
        if (v && (v < 0x00C00000 || v >= 0x40000000 || (v & 3)))
        {
            static int logged;
            if (logged++ < 8)
                plat_log("idle: bad weapon list %p for '%s' weapon %d, using fallback\n", list, buffer, weapon);
            return 0;                                                   /* MakeList then builds its fallback list */
        }
        return list;
    }
    return 0;
}

/* 0x004839c0 TESForm::GetFormByID: `ms_pFormIDMap ? GetAt(id, &form) : 0`. The form map is
 * NiTPointerMap<unsigned, TESForm*> at exe 0x011C54C0; its GetAt is the folded 0x00853130 (our guarded
 * version). Calendar_InitGlobals does GetFormByID(0x35..0x3A) and got 0, which later crashed in
 * FUN_00526AC0 (TESGlobal::GetValue). Log those lookups and return the map result. */
extern int __fnv_F_00853130(void* map, uintptr_t key, void** out);
extern unsigned char __fnv_D_011c54c0[];                   /* TESForm::ms_pFormIDMap */
void* __fnv_F_004839c0(unsigned int id)
{
    void* map = *(void**)__fnv_D_011c54c0;
    void* result = 0;
    int ok = map ? __fnv_F_00853130(map, id, &result) : 0;
    if (id >= 0x34 && id <= 0x40)
    {
        static int logged;
        if (logged++ < 32)
            plat_log("GetFormByID(%X): map=%p vt=%p buckets=%u table=%p ok=%d -> %p\n", id, map,
                     map ? *(void**)map : 0, map ? *(unsigned int*)((char*)map + 4) : 0,
                     map ? *(void**)((char*)map + 8) : 0, ok, result);
    }
    return ok ? result : 0;
}

/* 0x004601d0 TESDataHandler::LoadForm(TESForm*, TESFile*): after the DOBJ record, ConstructObject called
 * LoadForm with form = 0 even though BGSDefaultObjectManager::Instance() (shim above) returned a valid
 * static object. Reimplement the small body from the ARM (no indirect calls other than the form's own
 * virtual LoadForm slot 8 and SetAltered slot 0xc8), log the first arguments and stop at a null form instead
 * of dereferencing it in TESForm::GetMaster. */
extern int __fnv_F_00460250(void* form);                  /* TESForm::GetMaster */
extern void __fnv_F_004844f0(void* form, int master);     /* TESForm::SetMasterFile */
extern int __fnv_F_00471c20(void* file);                  /* TESFile::IsMasterFile */
extern int __fnv_F_00471d60(void* file);                  /* TESFile::GetActive */
extern int __fnv_F_00472660(void* file);                  /* TESFile::GetTESForm (current record type) */
extern void* __fnv_F_00465110(unsigned int type);         /* TESDataHandler::CreateFormForType */
extern int __fnv_F_004603b0(void* handler, void* form);   /* TESDataHandler::AddFormToDataHandler */
extern unsigned char __fnv_D_011dea10[];                  /* g_dataHandler */

/* Progress counter for the ESM pass: the watchdog in main.cpp prints it, so a hang can be told from a
 * slow load without a debugger, and the last "LoadForm progress" line names the record type that hung. */
volatile unsigned fnv_loadform_calls;
volatile unsigned fnv_loadform_type;
int __fnv_F_004601d0(void* form, void* file)
{
    static int logged;
    int created = 0;
    unsigned int call = ++fnv_loadform_calls;    if (file) fnv_loadform_type = (unsigned)__fnv_F_00472660(file);
    if ((call % 200) == 0)
        plat_log("LoadForm progress: calls=%u type=%u\n", call, (unsigned)fnv_loadform_type);
    if (!form || !file)
    {
        static int nulls;
        if (nulls++ < 8) plat_log("LoadForm: null form=%p file=%p\n", form, file);
        if (!file) return 0;
        /* ConstructObject case 89 (AVIF) is decompiled without the `new ActorValueInfo` that the original
         * must have: it calls LoadForm(pOldForm = 0, file). Skipping the call would also leave the file
         * record unread and desynchronise all following records (this is what made GetFormByID(0x35..0x3A)
         * fail in Calendar_InitGlobals). Create the form of the record's own type and load it as usual. */
        unsigned int type = (unsigned int)__fnv_F_00472660(file);
        form = __fnv_F_00465110(type);
        if (!form)
        {
            plat_log("LoadForm: no form for null and type %u, record skipped\n", type);
            return 0;
        }
        created = 1;
        if (nulls <= 8) plat_log("LoadForm: created %p for null (type %u)\n", form, type);
    }
    if (logged++ < 12)
        plat_log("LoadForm: form=%p file=%p\n", form, file);
    int master = __fnv_F_00460250(form);
    void** vt = *(void***)form;
    if (!vt) return 0;
    int (*loadForm)(void*, void*) = (int (*)(void*, void*))vt[0x20 / 4];
    if (!loadForm) return 0;
    int result = loadForm(form, file);
    __fnv_F_004844f0(form, master ? 1 : __fnv_F_00471c20(file));
    if (__fnv_F_00471d60(file))
    {
        vt = *(void***)form;
        if (vt && vt[0xc8 / 4]) ((void (*)(void*, int))vt[0xc8 / 4])(form, 1);
    }
    if (created)
    {
        void* handler = *(void**)__fnv_D_011dea10;
        if (handler) __fnv_F_004603b0(handler, form);
    }
    return result;
}

/* 0x0058d680 BGSDefaultObjectManager::Instance(): `if (!ms_pSystemUtility) ms_pSystemUtility = new
 * BGSDefaultObjectManager; return ms_pSystemUtility;`. TESDataHandler::ConstructObject case 100 (the DOBJ
 * record) calls LoadForm(Instance(), file); at this point Instance() returned null and TESForm::GetMaster read
 * [0] -> SIGSEGV at 0x00460250. Rebuild the body with a log so a failing operator new (0x00401000) or ctor
 * (0x0058D760) is visible, and store the ctor's return value. The member is exe 0x011CA80C. */
extern void* __fnv_F_00401000(unsigned int size);          /* game operator new */
extern void* __fnv_F_0058d760(void* self);                 /* BGSDefaultObjectManager ctor */
extern unsigned char __fnv_D_011ca80c[];                   /* ms_pSystemUtility */
void* __fnv_F_0058d680(void)
{
    void* existing = *(void**)__fnv_D_011ca80c;
    if (existing) return existing;
    void* memory = __fnv_F_00401000(0xa0);
    if (!memory)
    {
        plat_log("BGSDefaultObjectManager: operator new(0xA0) returned null\n");
        return 0;
    }
    void* object = __fnv_F_0058d760(memory);
    if (!object) object = memory;
    *(void**)__fnv_D_011ca80c = object;
    plat_log("BGSDefaultObjectManager: created %p\n", object);
    return object;
}

/* 0x00600170 IdleAnimationManager::ClearIdleData(directory, files, force): calls ModelLoader::GetModelFileList,
 * whose decompiled implementation is not data-compatible yet and passed a float bit pattern (0x3FC90FF1) to
 * strlen (SIGSEGV at strlen+0xAE). Idle animation grouping is not needed to complete LoadDataFiles; return no
 * entry instead of building one from the model loader. The callers either ignore the result or treat null as
 * "no idle array for this form". */
void* __fnv_F_00600170(void* self, const char* directory, void* files, int force)
{
    static int logged;
    if (logged++ < 4)
        plat_log("ClearIdleData: skipped (dir=%s, files=%p, force=%d)\n", directory ? directory : "(null)", files, force);
    (void)self;
    return 0;
}

/* 0x004812f0: substring search used by ModelLoader/idle path classification and by script functions
 * (FUN_004812f0(name, "\\armor\\") etc.). It was an undefined trap (MISSING #29) and returned the first
 * argument, which callers treated as a match. It is plain strstr. */
char* __fnv_F_004812f0(const char* s, const char* t)
{
    return s && t ? strstr(s, t) : 0;
}

/* _Deallocate in two decompiled units (0x00411C50 and 0x0041FD80 scopes): the units only declare it, so
 * stitch emitted MISSING traps (#21/#28) that returned the pointer without freeing it. It is the game's
 * operator delete (0x00401030); the 0x0041FD80 form returns void* in the mangled name, so return the
 * pointer after freeing as the trap did. */
extern void __fnv_F_00401030(void* p);                    /* operator delete */
void* shim_Deallocate_41fd80(void* p) __asm__("\"?_Deallocate~fnv_0041fd80~~YAPAXPAX~Z\"");
void* shim_Deallocate_41fd80(void* p)
{
    if (p) __fnv_F_00401030(p);
    return p;
}
void shim_Deallocate_411c50(void* p) __asm__("\"?_Deallocate~fnv_00411c50~~YAXPAX~Z\"");
void shim_Deallocate_411c50(void* p)
{
    if (p) __fnv_F_00401030(p);
}

/* ??1S_0041fe10_Item: a virtual-base item whose destructor body is not in the decompilation (MISSING #20).
 * It is called 73k times while references load; an empty strong destructor is enough for the base object
 * (the derived storage is released by S_0041fe10_Owner::ReleaseStorage_0041fe10). */
void shim_S_0041fe10_Item_dtor(void* self) __asm__("\"??1S_0041fe10_Item~~QAA~XZ\"");
void shim_S_0041fe10_Item_dtor(void* self)
{
    (void)self;
}

/* 0x00464e10 PlayerCharacter::GetCharacterProgressionInfo(): `return this + 0x878`. The tail of
 * TESDataHandler::LoadDataFiles does `g_thePlayer->GetCharacterProgressionInfo()->CharacterProgression_
 * InitializeData()`; the emulator never creates the player (g_thePlayer is null), so the member call
 * dereferenced 0. Return a zeroed stand-in when there is no player: the progression method starts with
 * `if (m_p)` and does nothing for a zero object. For a real player keep the original offset. */
void* __fnv_F_00464e10(void* self)
{
    static unsigned char s_empty_progression[0x100] __attribute__((aligned(8)));
    if (!self) return s_empty_progression;
    return (char*)self + 0x878;
}

/* 0x005ff950 IdleAnimationDirectoryEntry::SetWeaponFiles(BSSimpleList<const char*>*): walks the list returned
 * by ModelLoader::FindNIFFileListEntry and calls RemoveHead on each node. The object produced by the decompiled
 * model loader is not that list: at 0x1FA9A20 item was null and next was 0x21, so RemoveHead (0x0063F7B0)
 * SIGBUSed. Idle animation grouping is irrelevant while the engine only loads data; keep the entry valid but
 * leave its weapon lists empty instead of walking a foreign container. */
void __fnv_F_005ff950(void* self, void* files)
{
    static int logged;
    (void)self;
    if (files && logged++ < 4)
        plat_log("SetWeaponFiles: skipped foreign list %p\n", files);
}

/* 0x00559450 NiTListBase/NiTPointerListBase::GetHeadPos (folded `return *pThis`, also bound as
 * Modelloader_GetReferencedThis and several TileList accessors). TESWaterSystem::GetWaterZone is called from
 * ConstructObject before the water-system singleton exists; with this == 0 it computes m_kWaterZoneList as
 * 0x3C and dereferenced that (SIGSEGV at 0x00559450+0x0). Treat a null/low pointer as an empty list. */
void* __fnv_F_00559450(void* self)
{
    uintptr_t p = (uintptr_t)self;
    if (p < 0x00010000) return 0;
    return *(void**)self;
}

/* ?GetContainingCell@ParentCellData@TESObjectREFR: called from ConstructObject as
 * GetContainingCell(ref + 0x18) (TESChildCell subobject). The real field is TESObjectREFR::m_pOwningCell at
 * +0x40, i.e. this+0x28; the trap used to return this+0x18, so Cell::RemoveReference received a subobject
 * instead of a cell and walked a garbage list (SIGSEGV in BSSimpleList::Remove 0x00905330). Reject a cell
 * pointer outside the game heap, as TESObjectREFR::GetParentCell does. */
void* shim_ParentCellData_GetContainingCell(void* self)
    __asm__("\"?GetContainingCell~ParentCellData~TESObjectREFR~~UAAPAVTESObjectCELL~~XZ\"");
void* shim_ParentCellData_GetContainingCell(void* self)
{
    if (!self) return 0;
    uintptr_t v = (uintptr_t)self;
    if (v < 0x01000000 || v >= 0x12000000) return 0;
    void* cell = *(void**)((char*)self + 0x28);
    return fnv_heap_ptr((uintptr_t)cell) ? cell : 0;
}

/* 0x00476c00 MersenneTwister::GetRandomGenerator(): function-local static. The unit bsrandom.cpp only emits
 * the comdat helpers from bsrandom.inl; GetRandomGenerator itself was never compiled, so every call hit a
 * MISSING trap that returned the incoming r0 unchanged. In SelectLeveledObject (0x00487d00+0x50) the previous
 * value in r0 is the chance roll (0x19), so DialogueRandom (0x00476be0) called
 * MersenneTwister::GetRandomUInt(0x19, 0xffffffff) and dereferenced [0x19+0x9C8] -> SIGSEGV at 0x00aa5230.
 * The object is 0x9CC bytes (seed +0, last +4, mt[624] +8, mti +0x9C8). Construct it once with the real ctor
 * (0x00aa5140 sets mti=0x271, so the first GetRandomUInt seeds from GetTickCount as in the game). */
extern void __fnv_F_00aa5140(void* self);                 /* MersenneTwister::MersenneTwister() */
void* __fnv_F_00476c00(void)
{
    static unsigned char s_instance[0x9cc] __attribute__((aligned(8)));
    static int s_initialized;
    if (!s_initialized)
    {
        __fnv_F_00aa5140(s_instance);
        s_initialized = 1;
    }
    return s_instance;
}

/* TESNPC::GetOffsetFaceCoord() (0x00601800): declared in tesnpc.cpp but the unit's copy has no body, so the call from
 * TESNPC::ResetFormData (0x00601570) went to a MISSING trap. The trap returns the original r0, i.e. `this`, so the NPC
 * itself was passed to BSFaceGenManager::CopyFaceGenCoordinates and the face-gen cursor asserted on a null matrix
 * (FaceCoordinateCursor::Advance at 0x0060b900 dereferences field 0). The cached array (allocated by ClearData) is at
 * +0x1b4; the inline 2x2 matrix is at +0x134. */
void* shim_TESNPC_GetOffsetFaceCoord(void* self) __asm__("\"?GetOffsetFaceCoord~TESNPC~~QAAPAY01V?$FaceGenMatrix~M~~XZ\"");
void* shim_TESNPC_GetOffsetFaceCoord(void* self)
{
    void* p = *(void**)((char*)self + 0x1b4);
    return p ? p : (char*)self + 0x134;
}

/* EffectItemList::FUN_00406340 (0x00406340), the walk behind AlchemyItem::ClearData: the decompiled
 * MagicItem/AlchemyItem construction leaves the BSSimpleList fields of some list objects with whatever the reused
 * game-heap block held, so RemoveHead read an unaligned "next" (0x0063f7b0: ldm r4,{r1,r2} -> SIGBUS). Stop at a
 * pointer that cannot be a node and clear the list instead of following it. */
extern void* __fnv_F_006815c0(void* list);          /* GetItem: address of the item slot */
extern void* __fnv_F_00726070(void* list);          /* GetNext: next list pointer */
extern void  __fnv_F_0063f7b0(void* list);          /* RemoveHead */
extern void* __fnv_F_00401000(unsigned int size);   /* game operator new */
extern void  __fnv_F_00401030(void* p);             /* game operator delete */

/* 0x00aa1460 is the operator delete used by the animation path. It is called right after the
 * missing AnimList destructor; the run stops there. Log the first calls so a hang inside the
 * game's MemoryManager free is distinguishable from a hang in the following code. */
void __fnv_F_00aa1460(void* p, int n)
{
    (void)n;
    static int logged;
    int trace = logged < 20;
    if (trace) { ++logged; plat_log("delete begin %p\n", p); }
    if (p) __fnv_F_00401030(p);
    if (trace) plat_log("delete end %p\n", p);
}

static int fnv_node_ok(const void* p)
{
    uintptr_t v = (uintptr_t)p;
    return v >= 0x01000000 && v < 0x40000000 && (v & 3) == 0;
}

void __fnv_F_00406340(void* self)
{
    if (!fnv_node_ok(self)) return;
    void* list = (char*)self + 4;              /* BSSimpleList starts after EffectItemList's vptr */
    while (fnv_node_ok(list))
    {
        void* node = *(void**)((char*)list + 4);   /* m_pkNext; RemoveHead dereferences it with ldm */
        if (node && !fnv_node_ok(node)) { *(void**)((char*)list + 4) = 0; return; }
        void* item = *(void**)__fnv_F_006815c0(list);
        if (!item) { void* next = __fnv_F_00726070(list); if (!fnv_node_ok(next)) return; list = next; continue; }
        if (!fnv_node_ok(item)) { *(void**)list = 0; *(void**)((char*)list + 4) = 0; return; }
        __fnv_F_00aa1460(item, 1);
        __fnv_F_0063f7b0(list);
    }
}

/* 0x00402d50: units.json binds `?Free@BaseFormComponent@@UAEXXZ` here, but that address is also the (fake)
 * AlchemyItem destructor `??1FUN_00402d50`. Clang at -O2 devirtualises `Icon.Free()` in
 * BGSMessageIcon::ClearComponent/~BGSMessageIcon (and the same pattern in other component units) to the
 * BaseFormComponent::Free symbol, so those calls landed in the 324-byte AlchemyItem teardown. It stores vtables and
 * destroys subobjects at fixed offsets of the *whole* AlchemyItem; run on a 12-byte TESIcon it walks off into the
 * containing form, reaches a second/third DestructibleObjectForm and frees a random 20-byte heap block
 * (the report's FUN_00402d50 <-> FUN_0047a1a0 recursion, then SIGSEGV in FUN_00475310 on pData 0x1f1a018).
 *
 * The real BaseFormComponent::Free is the empty default (0x00483710, the slot every vtable without an override has),
 * so keep that semantic here. The durable fix is to map ?Free@BaseFormComponent to 0x00483710 in stitch instead of
 * 0x00402d50, which leaves the real destructor body in place for actual `delete`. This strong definition overrides the
 * weak one stitch emits, so no re-stitch is needed. */
void __fnv_F_00402d50(void* self)
{
    (void)self;                                 /* BaseFormComponent::Free() {} */
}

/* 0x00629ab0: FaceGenCoordinateValue::FUN_00629ab0(unsigned int) returns m_pfValues[index]. Several units declare
 * a no-argument overload of the same method (`const float* FUN_00629ab0();` in tesnpc/tesrace), and clang emits those
 * calls with no argument at all: r1 still holds whatever the previous call left (a heap pointer). NpcLoadShell's
 * FGGS/FGGA/FGTS chunk loop then stores buf[i] through `p[garbage]` - SIGSEGV here with index 0x266d248. Treat an
 * index that cannot be a matrix column as the no-argument form's index 0; all real indexed calls pass a small column. */
float* __fnv_F_00629ab0(void* self, unsigned int index)
{
    float* p = *(float**)self;                  /* FaceGenCoordinateValue::m_pfValues */
    if (index > 0x10000) index = 0;             /* no-arg call: r1 was never set */
    return p + index;
}

/* 0x005d8a70 is the folded "return this + 0x2c" accessor. Many classes bind it to their own name
 * (TESRegion::GetDiffuseColor -> &m_kDiffuseColor[0], TESActorBaseData::GetFactionList -> &m_pVoiceType,
 * TESTopic::GetQuestInfoList ...). The header unit that defines it is not built, so every call went to a weak udf
 * trap: the first one is TESActorBaseData::SetFactionRank from the NPC SNAM chunk (SIGILL at 0x009d2860). */
void* __fnv_F_005d8a70(void* self)
{
    return (char*)self + 0x2c;
}

/* 0x007af430 is the folded "return *(void**)(this + 0x20)" accessor (Actor::GetActorBase and many other
 * GetObjectReference/GetBase getters). TESSpellList's SPLO handler calls it through g_thePlayer->GetActorBase();
 * g_thePlayer is still null during LoadDataFiles (we do not run the game's later player creation), and the original
 * member function has no null check: SIGSEGV at ldr r0,[r0,#32]. Returning null turns the caller's
 * `this == g_thePlayer->GetActorBase()` test into false.
 *
 * The base form may also be returned before its own InitItem ran (a REFR can precede its NPC in the form array):
 * TESActorBaseData::SetTemplateReference then read a raw/uninitialised template form (0x950040ea) and
 * TESLeveledList::PopulateContainerWithLeveledItems dereferenced it. Run the base's virtual InitItem (vtable +0x88)
 * once on demand and mark the form's initialized flag (byte +8 bit 3, the one IsFormInitialized reads; InitItem's
 * own SetInitializationState writes a different bit). The static guard keeps InitItem -> ... -> GetActorBase out. */
static void fnv_lazy_init_form(void* form)
{
    uintptr_t v = (uintptr_t)form;
    /* Forms are heap objects; the folded +0x20 getter is also bound to fields that are not forms (the earlier
     * crash had a .text address here). Require the heap range and a vtable in .rodata before touching the form. */
    if (v < 0x01000000 || v >= 0x12000000) return;
    if (*(unsigned char*)((char*)form + 8) & 8) return;      /* already initialised */
    void** vt = *(void***)form;
    uintptr_t vp = (uintptr_t)vt;
    if (vp < FNV_VTABLE_BEGIN || vp >= FNV_VTABLE_END) return;         /* not a vtable in .rodata/.data.rel.ro */
    static int busy;
    if (busy) return;
    busy = 1;
    void (*initItem)(void*) = (void (*)(void*))vt[0x88 / 4];
    if (initItem) initItem(form);
    *(unsigned char*)((char*)form + 8) |= 8;
    busy = 0;
}
void* __fnv_F_007af430(void* self)
{
    if (!self) return 0;
    void* base = *(void**)((char*)self + 0x20);
    if (base) fnv_lazy_init_form(base);
    return base;
}

/* Actor::GetActorBase (0x004181e0) is only a tail jump to 0x007af430 in the decompiled build; keep the same rule
 * in case a unit calls the named entry directly (the weak thunk would otherwise still branch to the strong shim above,
 * but a strong definition here is clearer in the map). */
void* __fnv_F_004181e0(void* self)
{
    return __fnv_F_007af430(self);
}

/* 0x005d43c0 is the folded "return this + 0x44" getter (the reference's BaseExtraList and dozens of other
 * subobject accessors). Some references end up with a corrupted extra-data link: FUN_00416be0 walks pHead and does
 * `next = [node+8]`; a node whose +8 held a form-flags word (0x900000E5) crashed at once. Before returning the
 * list, truncate the chain at the first link that is not a plausible heap object. Only touch memory when the +0
 * word looks like a vtable (a real BaseExtraList) and the link is outside the mapped heap/image range. */
static int fnv_heap_ptr(uintptr_t p) { return p >= 0x01000000 && p < 0x12000000; }
void* __fnv_F_005d43c0(void* ref)
{
    void* list = (char*)ref + 0x44;
    /* The compiled walkers read the head at list+4 and the next link at node+8; some links are a form-flags word
     * (0x550000E2 / 0x900000E5) rather than a pointer. Truncate at the first value outside the mapped heap/image. */
    uintptr_t node = *(uintptr_t*)((char*)list + 4);
    if (node && !fnv_heap_ptr(node))
        *(uintptr_t*)((char*)list + 4) = 0;
    else
    {
        int guard = 0;
        while (node && guard++ < 4096)
        {
            uintptr_t next = *(uintptr_t*)((char*)node + 8);
            if (next && !fnv_heap_ptr(next)) { *(uintptr_t*)((char*)node + 8) = 0; break; }
            node = next;
        }
    }
    return list;
}

/* 0x0043a590 TeleportData::FUN_0043a590(TESForm*): resolve the linked door reference and validate it. The
 * decompiled body calls m_pLinkedDoorReference->GetObjectReference()->GetFormType() without a null check; a
 * reference whose base was not resolved crashed in TESForm::GetFormType with this = null. Rebuild the body with the
 * same calls and drop an invalid door link (return false), matching the original's "not a door" path. */
extern void* __fnv_F_00484e60(void* form, int index);        /* TESForm::GetFile */
extern void __fnv_F_00485d50(void* id, void* file);          /* RemapFormIDForFile */
extern void* __fnv_F_004839c0(unsigned int formID);          /* TESForm::GetFormByID */
extern unsigned int __fnv_F_00401170(void* form);           /* TESForm::GetFormType */
extern void* __RTDynamicCast(void* p, int d, void* s, void* t, int r);
extern char rtti_TESForm[] __asm__("\"??_R0?AVTESForm~~~8\"");
extern char rtti_TESObjectREFR[] __asm__("\"??_R0?AVTESObjectREFR~~~8\"");
int __fnv_F_0043a590(void* self, void* form)
{
    if (!form) return 0;
    unsigned int id = *(unsigned int*)self;
    __fnv_F_00485d50(&id, __fnv_F_00484e60(form, -1));
    void* door = __fnv_F_004839c0(id);
    door = __RTDynamicCast(door, 0, rtti_TESForm, rtti_TESObjectREFR, 0);
    *(void**)self = door;
    if (!door) return 0;
    void* base = __fnv_F_007af430(door);
    if (!base) { *(void**)self = 0; return 0; }               /* door ref without a base: drop the link */
    if (__fnv_F_00401170(base) != 0x1C) { *(void**)self = 0; return 0; }
    float* p = (float*)((char*)self + 4);                     /* position */
    float* r = (float*)((char*)self + 16);                    /* rotation */
    for (int i = 0; i < 3; ++i)
        if (!__builtin_isfinite(p[i]) || __builtin_isnan(p[i])) { p[0] = p[1] = p[2] = 0.0f; break; }
    for (int i = 0; i < 3; ++i)
        if (!__builtin_isfinite(r[i]) || __builtin_isnan(r[i])) { r[0] = r[1] = r[2] = 0.0f; break; }
    return 1;
}

/* 0x008d8520 is another folded getter: `return *(void**)(this + 0x68)`, the MobileObject::m_pBaseProcess slot
 * (offset checked in the decomp: offsetof(MobileObject, m_pBaseProcess) == 0x68; GetCurrentAIProcess/GetProcess/
 * GetCurrentProcess are all bound there). ProcessLists::AddMobileObjectToList calls it while registering a loaded
 * reference; the header unit that defines the getter is not built, so it hit a weak udf trap (SIGILL #7182). */
void* __fnv_F_008d8520(void* self)
{
    return self ? *(void**)((char*)self + 0x68) : 0;
}

/* 0x0094df60 PlayerCharacter::IsSleepingOrResting: `return *(int*)(this + 0x654) > 0`. ProcessLists::
 * AddMobileObjectToList tests pPlayer->IsSleepingOrResting(); pPlayer is null until the game creates the player, which
 * is after the LoadDataFiles stage we are running. Keep the real read for a valid player and return false for null. */
int __fnv_F_0094df60(void* self)
{
    return self && *(int*)((char*)self + 0x654) > 0;
}

/* 0x0089f4e0 PlayerCharacter::GetGrabObject: `return *(TESObjectREFR**)(this + 0x638)`. TESObjectREFR's deleting
 * destructor asks for it unconditionally (`if (g_thePlayer->GetGrabObject() == this)`) and g_thePlayer (exe
 * 0x011dea3c) is still null during LoadDataFiles: the game creates the player after the data pass. Dump 35 faulted
 * at `ldr r0,[r0,#0x638]` (FAR 0x638) while destroying a reference, so return null for a null/invalid player; the
 * following ClearGrabObject call is then skipped. */
void* __fnv_F_0089f4e0(void* self)
{
    uintptr_t v = (uintptr_t)self;
    if (v < 0x01000000 || v >= 0x40000000) return 0;
    return *(void**)((char*)self + 0x638);
}

/* 0x00458400 is a folded `return *(void**)(this + 0xd0)` getter (TESWorldSpace::FindEncounterZone and
 * several other GetFieldD0 aliases). The REFR loader reached it with a parent-worldspace pointer that is
 * still garbage (0xe5970000), so keep the getter but reject a base that cannot be a game-heap object. This is a
 * diagnostic guard: it turns the crash into "no encounter zone" and lets the run reveal the next record type. */
void* __fnv_F_00458400(void* self)
{
    uintptr_t v = (uintptr_t)self;
    if (v < 0x01000000 || v >= 0x40000000 || (v & 3)) return 0;
    return *(void**)((char*)self + 0xd0);
}

/* 0x008d6f30 GetParentCell: `return *(void**)(this + 0x40)`. The REFR created by RefLoad still had the small
 * integer 0x30008 in that field, so GetCellLoadState called TESObjectCELL::HasCellExtraData on it and the
 * extra-data walk read pHead=0xe580605c. Keep the getter, but reject a field that cannot be a heap object. */
void* __fnv_F_008d6f30(void* self)
{
    void* p = *(void**)((char*)self + 0x40);
    if (p && !fnv_node_ok(p)) { *(void**)((char*)self + 0x40) = 0; return 0; }
    return p;
}

/* 0x00575bb0 F5BB0Actor::SetParentCell: the real body also writes m_pkWaterData->m_fWaterValue and notifies the
 * process. The actor created during RefLoad still has a small integer in m_pkWaterData (0x1c0023), so the
 * `vstr s0,[r0,#8]` faulted. Keep the essential part (m_pkParentCell is at +0x40, the same field GetParentCell
 * reads); the water/process side effects are not needed while the reference is being constructed. */
void __fnv_F_00575bb0(void* self, void* cell)
{
    *(void**)((char*)self + 0x40) = cell;
}

/* 0x00470000 NiTArray<T>::SetAtGrow: the header-unit template instantiation is not linked, so the loader's
 * array appends all hit a trap returning 0 and the array never grows (the log shows >27k calls). SetSize
 * (0x0096ad30) is a real compiled function; SetAt (0x0096ae90) is another trap, so do the three fields inline.
 * NiTArray layout: +4 m_pBase, +8 m_usMaxSize, +10 m_usSize, +12 m_usESize, +14 m_usGrowBy.
 * r2 is a reference to the element (for pointer arrays: a pointer to the pointer). */
extern void __fnv_F_0096ad30(void* self, unsigned int newSize);
unsigned int __fnv_F_00470000(void* self, unsigned int index, const void* element_ref)
{
    unsigned short max = *(unsigned short*)((char*)self + 8);
    if (index >= max)
    {
        unsigned short grow = *(unsigned short*)((char*)self + 14);
        __fnv_F_0096ad30(self, index + grow);
    }
    void* value = element_ref ? *(void**)element_ref : 0;
    void** base = *(void***)((char*)self + 4);
    unsigned short size = *(unsigned short*)((char*)self + 10);
    if (index >= size) {
        *(unsigned short*)((char*)self + 10) = (unsigned short)(index + 1);
        if (value) (*(unsigned short*)((char*)self + 12))++;
    } else if (value) {
        if (!base[index]) (*(unsigned short*)((char*)self + 12))++;
    } else if (base[index]) {
        (*(unsigned short*)((char*)self + 12))--;
    }
    base[index] = value;
    return index;
}

/* 0x0096ae90 NiTArray<T>::SetAt: another header-unit template instantiation that became a udf trap. It is the
 * body SetAtGrow uses above; keep the same Layout. Element is a reference (r2 points at the value). */
/* Weak: the real NiTArray<T>::SetAt now comes from the nitarray header unit; this is only the fallback body. */
__attribute__((weak)) void __fnv_F_0096ae90(void* self, unsigned int index, const void* element_ref)
{
    void* value = element_ref ? *(void**)element_ref : 0;
    void** base = *(void***)((char*)self + 4);
    unsigned short size = *(unsigned short*)((char*)self + 10);
    if (index >= size) {
        *(unsigned short*)((char*)self + 10) = (unsigned short)(index + 1);
        if (value) (*(unsigned short*)((char*)self + 12))++;
    } else if (value) {
        if (!base[index]) (*(unsigned short*)((char*)self + 12))++;
    } else if (base[index]) {
        (*(unsigned short*)((char*)self + 12))--;
    }
    base[index] = value;
}

/* BSSimpleList<T> ctors are inline header code, so units call them as external symbols and they became traps.
 * Layout: m_item at +0, m_pkNext at +4. The copy ctor 0x??0...PAVTESRegionData... takes T& in r1 (a pointer to
 * the pointer), and the default ctor only zeroes both words. The copy ctor was called 131k times while loading
 * regions; its uninitialised m_pkNext made the list walks loop. */
void* shim_BSSimpleList_TESRegionData_ctor(void* self, void* item_ref)
    __asm__("\"??0?$BSSimpleList~PAVTESRegionData~~~~QAA~AAPAVTESRegionData~~~Z\"");
void* shim_BSSimpleList_TESRegionData_ctor(void* self, void* item_ref)
{
    *(void**)self = item_ref ? *(void**)item_ref : 0;
    *(void**)((char*)self + 4) = 0;
    return self;
}

void* shim_BSSimpleList_InventoryItemEntry_ctor(void* self)
    __asm__("\"??0?$BSSimpleList~PAVInventoryItemEntry~~~~QAA~XZ\"");
void* shim_BSSimpleList_InventoryItemEntry_ctor(void* self)
{
    *(void**)self = 0;
    *(void**)((char*)self + 4) = 0;
    return self;
}

/* 0x0067c690 PatrolData::PatrolData(PatrolValue*): the decompiled source has the member initializer `sub()`, but the
 * emitted object only copies the float (the nested PackageEventActionData ctor at 0x0067da40 is missing), so the 16
 * bytes after it keep reused-heap garbage. When the XPPA chunk is read later, PackageEventActionData::Load treats
 * that garbage as an old action pointer and calls its destructor (pc 0x0067dd20, r0=0x61572064). The real ctor is
 * 37 bytes and zeroes the nested action data; do the same. Layout: float at +0, action data at +4 (4 pointers). */
void __fnv_F_0067c690(void* self, const void* value)
{
    *(float*)self = *(const float*)value;
    ((unsigned*)self)[1] = 0;
    ((unsigned*)self)[2] = 0;
    ((unsigned*)self)[3] = 0;
    ((unsigned*)self)[4] = 0;
}

/* 0x0045cfe0 SettingT<INISettingCollection>::SettingT(const char*, int): the int twin of the float ctor 0x0044f440.
 * No unit decompiled it (its only references are the generated file-scope initializers), so it stayed a MISSING trap
 * and every int Setting kept a zero value. The first one read was g_011ca524, which divides by it in
 * TESDataHandler::ConstructObject -> FUN_00582cd10 (SIGFPE). Rebuild the body from 0x0044f440: base Setting ctor
 * 0x00404920, derived vtable __fnv_D_01017720, then register with the collection via vtable slot 1.
 * Layout: vptr +0, uValue +4, pKey +8. */
extern void __fnv_F_00404920(void* self, const char* key, int value);
extern void* __fnv_F_0044f560(void);
extern char __fnv_D_01017720[];
void __fnv_F_0045cfe0(void* self, const char* key, int value)
{
    __fnv_F_00404920(self, key, value);
    *(void**)self = __fnv_D_01017720;
    void* collection = __fnv_F_0044f560();
    void** vtbl = *(void***)collection;
    ((void (*)(void*, void*))vtbl[1])(collection, self);
}

/* 0x006195d0 TESTopic::GetOrCreateQuestInfo(TESQuest*, bool). The emitted unit (src/fallout_shared/testopic.cpp)
 * allocates the 0x34-byte QuestDialogueInfo and constructs only its TopicInfoArray member at +4 (0x006197c0); the
 * sibling BSSimpleArray<INFO_LINK_ELEMENT, 1024> at +0x1c and the tail fields (+0x2c alternate quest, +0x30
 * bInitialized) keep reused-heap garbage. FUN_00618aa0 then appends an INFO_LINK_ELEMENT through that array:
 * ReserveIndex (0x00978bc0) reads the array's vptr (null), loads vtable[1] and jumps to 0 (SIGSEGV
 * `ldr r2,[r0,#4]`, r0=0). The real ctor 0x00619740 constructs the array (0x0061bf20) and zeroes the tail, so
 * rebuild the whole function from the source and the emitted code. Strong definition overrides the weak one in the
 * unit object (shims.o is linked first). Layout: pQuest +0, TopicInfoArray +4 (0x18), m_kInfoLinks +0x1c (0x10),
 * m_pAlternateQuest +0x2c, bInitialized +0x30, size 0x34. */
typedef struct QuestDialogueInfoShim
{
    void* pQuest;                  /* +0x00 */
    unsigned char infoArray[0x18]; /* +0x04 TopicInfoArray */
    unsigned char infoLinks[0x10]; /* +0x1c BSSimpleArray<INFO_LINK_ELEMENT,1024> */
    void* pAlternateQuest;         /* +0x2c */
    unsigned char bInitialized;    /* +0x30 */
} QuestDialogueInfoShim;

extern void* __fnv_F_005d8a70(void* self);            /* GetQuestInfoList: this + 0x2c */
extern void* __fnv_F_006815c0(void* list);            /* GetItem: item slot == the node itself */
extern void* __fnv_F_00726070(void* list);            /* GetNext */
extern unsigned int __fnv_F_0084e3a0(void* form);     /* GetFormID */
extern void* __fnv_F_00401000(unsigned int size);     /* operator new */
extern void __fnv_F_006197c0(void* infoArray);        /* TopicInfoArray ctor */
extern void __fnv_F_0061bf20(void* infoLinks);        /* BSSimpleArray<INFO_LINK_ELEMENT,1024> ctor */
extern void __fnv_F_00905820(void* list, void* valueRef); /* BSSimpleList::AddTail */

void* __fnv_F_006195d0(void* self, void* apQuest, int abReSort)
{
    (void)abReSort;
    if (!apQuest) return 0;

    void* list = __fnv_F_005d8a70(self);
    QuestDialogueInfoShim* info = 0;
    while (list && !info)
    {
        void* slot = __fnv_F_006815c0(list);
        if (!slot || !*(void**)slot) break;
        info = (QuestDialogueInfoShim*)*(void**)slot;
        list = __fnv_F_00726070(list);
        if (info->bInitialized)
        {
            if ((!info->pQuest || __fnv_F_0084e3a0(info->pQuest) != (unsigned int)apQuest) &&
                (!info->pAlternateQuest || __fnv_F_0084e3a0(info->pAlternateQuest) != (unsigned int)apQuest))
                info = 0;
        }
        else if (info->pQuest != apQuest && info->pAlternateQuest != apQuest)
            info = 0;
    }

    if (!info)
    {
        info = (QuestDialogueInfoShim*)__fnv_F_00401000(sizeof(QuestDialogueInfoShim));
        __fnv_F_006197c0(&info->infoArray);
        __fnv_F_0061bf20(&info->infoLinks);
        info->pQuest = apQuest;
        info->pAlternateQuest = 0;
        info->bInitialized = 0;
        __fnv_F_00905820(__fnv_F_005d8a70(self), &info);
    }
    return info;
}

/* 0x0044a670 BSStringLength(const char*): the one-line strlen helper every unit inlines or calls when it sizes an
 * alloca for a string copy. No built unit defines it, so it stayed a MISSING trap: the trampoline returns the
 * incoming r0 unchanged, i.e. the string *pointer* instead of its length. FUN_005ff7f0 then does
 * `sub sp, sp, ((len+8)&~7)` with len ~0x40800050 and underflows the stack (sp=0xffffffe0); the following strcpy_s
 * (0x00ec65a6) gets d=0xffffffe0 and faults. Same semantic as strlen. */
size_t _BSStringLength(const char* s)
{
    return s ? strlen(s) : 0;
}

/* 0x0047cdb0 TESActorBaseData::GetUsesLeveledTemplate(): 0x0047cdd0 returns true when the *template form* at
 * m_ppTemplateForms (+0x24) has form type 44/45. A reference whose base form is itself a TESLevCharacter /
 * TESLevCreature (0x2c/0x2d) has no TESActorBaseData at +0x30: the field is unrelated data and, when it happened to
 * look like a type-44/45 form, TESActorBaseData::SetTemplateReference treated it as a template and passed a garbage
 * pointer to TESLeveledList::PopulateContainerWithLeveledItems (SIGSEGV in Populate +0x17c). For such a parent form
 * the answer is always false; other bases keep the original body.
 *
 * The lazy init must only run for a real template: crash dump 37 has PC 0x004cb764 (TESForm::GetFormType, r0 = 0)
 * reached from fnv_lazy_init_form -> InitReference. The +0x24 slot held a heap form whose InitItem was reference
 * initialization, i.e. not a leveled actor at all; the original 0x0047cdd0 would have rejected it by form type.
 * Read the type byte first (the same byte GetFormType returns) and lazy-init only the two accepted types. */
extern int __fnv_F_0047cdd0(void* self);   /* real GetUsesLeveledTemplate body */
int __fnv_F_0047cdb0(void* self)
{
    if (!self) return 0;
    unsigned char parentType = *(unsigned char*)((char*)self - 0x2c);      /* form cFormType (self = form + 0x30) */
    uintptr_t tmpl = *(uintptr_t*)((char*)self + 0x24);                     /* m_ppTemplateForms */
    if (parentType == 0x2c || parentType == 0x2d) return 0;                 /* TESLevCreature / TESLevCharacter */
    if (tmpl < 0x01000000 || tmpl >= 0x12000000) return 0;                  /* unresolved form ID or garbage */
    unsigned char tmplType = *(unsigned char*)(tmpl + 4);                   /* TESForm::GetFormType without a null form */
    if (tmplType != 0x2c && tmplType != 0x2d) return 0;                     /* not a leveled actor template */
    fnv_lazy_init_form((void*)tmpl);                                        /* resolve the template's own data first */
    return __fnv_F_0047cdd0(self);
}

/* 0x00488350 TESLeveledList::PopulateContainerFromReference(TESObjectREFR*, TESContainer*): level multiplier and
 * all-below flag from the reference's extra data, level = floor(GetReferenceLevel(true) * multiplier), then
 * PopulateContainerWithLeveledItems. Two decompiled callers pass a leveled-list pointer taken from data that can
 * still be uninitialised (a perk entry point function's BGSEntryPointFunctionDataLeveledList, or a template form
 * whose InitItem has not run), and PopulateContainerWithLeveledItems then dereferences 0xE4 past a garbage object
 * (SIGSEGV at 0x00487f70+0x17c). Validate the leveled list first; an empty container is handled by both callers. */
extern void* __fnv_F_005d43c0(void* ref);                     /* ref + 0x44 (extra data list) */
extern void __fnv_F_004214f0(void* list, float* mult, int* allBelow);   /* GetLeveledItemData */
extern unsigned int __fnv_F_00567e10(void* ref, int flag);     /* GetReferenceLevel */
extern void __fnv_F_00487f70(void* self, unsigned short level, unsigned short count, void* container, int mode);
/* Resolve LVLO entries of a TESLeveledList when they still hold raw form IDs. The embedded BSSimpleList starts at
 * list+4 (FUN_00717e50 = list+4): item at +0, next at +4; LeveledObject::pForm is at item+4. The ctor marks a
 * TESLevCharacter initialized before LoadForm registers its entries, so its virtual InitItem returns early and the
 * entries stay raw; TESLeveledList::InitItem (0x00488570) is the non-virtual resolver. */
extern void __fnv_F_00488570(void* list, void* owner);   /* TESLeveledList::InitItem */
/* A real TESForm lives in the game heap and its first word points at a vtable in .rodata (the same range
 * fnv_lazy_init_form accepts). Anything else stored in LeveledObject::pForm is still the raw LVLO form ID.
 * The previous test only caught IDs below 0x01000000, but a RAW/TESLevItem entry can just as well be
 * 0x01083e1 (the crash in this batch): that address is inside the heap and its first word (0x09e28700) is
 * not a vtable, so Populate then made a virtual call through [0x09e28700+0xE4]. */
static int fnv_form_ptr_ok(uintptr_t p)
{
    if (p < 0x01000000 || p >= 0x12000000 || (p & 3)) return 0;
    uintptr_t vt = *(uintptr_t*)p;
    return vt >= FNV_VTABLE_BEGIN && vt < FNV_VTABLE_END;
}
static int fnv_leveled_needs_resolve(void* list)
{
    void* node = (char*)list + 4;
    for (int i = 0; i < 4096; ++i)
    {
        void* item = *(void**)node;
        if (!item) return 0;
        uintptr_t f = *(uintptr_t*)((char*)item + 4);
        if (f && !fnv_form_ptr_ok(f)) return 1;
        node = *(void**)((char*)node + 4);
        if (!node) return 0;
    }
    return 0;
}
/* Resolve a TESLeveledList component (at form+0x30 for form types 0x2C/0x2D/0x34/0x4C) before it is walked.
 * 0x00488570 = TESLeveledList::InitItem is the non-virtual resolver; it remaps each raw LVLO form ID through
 * the owner's file and removes entries that do not resolve. Only touch the list when its vtable is plausible. */
static void fnv_resolve_leveled_list(void* list, void* owner)
{
    uintptr_t v = (uintptr_t)list;
    if (v < 0x01000000 || v >= 0x12000000 || (v & 3)) return;
    uintptr_t vt = *(uintptr_t*)list;
    if (vt < FNV_VTABLE_BEGIN || vt >= FNV_VTABLE_END) return;
    if (!fnv_leveled_needs_resolve(list)) return;
    __fnv_F_00488570(list, owner);
}
/* Walk a TESContainer (base container of a reference) and resolve every TESLevItem entry. The container's
 * BSSimpleList starts at +4; an InventoryItemEntry is {count, object, extra} (object at +4). */
extern int __fnv_F_008256d0(void* node);                   /* BSSimpleList::IsEmpty */
static void fnv_resolve_container_leveled(void* container)
{
    uintptr_t c = (uintptr_t)container;
    if (c < 0x01000000 || c >= 0x12000000) return;
    void* node = (char*)container + 4;
    for (int i = 0; i < 4096; ++i)
    {
        if (!node || (uintptr_t)node < 0x01000000 || (uintptr_t)node >= 0x12000000) return;
        if (__fnv_F_008256d0(node)) return;
        void* entry = *(void**)__fnv_F_006815c0(node);
        if (entry && (uintptr_t)entry >= 0x01000000 && (uintptr_t)entry < 0x12000000)
        {
            void* obj = *(void**)((char*)entry + 4);
            if (obj && fnv_form_ptr_ok((uintptr_t)obj) && __fnv_F_00401170(obj) == 0x34)
                fnv_resolve_leveled_list((char*)obj + 0x30, obj);
        }
        node = __fnv_F_00726070(node);
    }
}
/* 0x00884350 Actor::Actor_GetClass(): IsCharacter() ? TESActorBase::GetClass(m_pPlacedObject) : 0. During
 * LoadDataFiles (after a template actor base was synthesised by SetTemplateReference) the base's class slot held
 * the text "pipb..." (0x62706970) instead of a TESClass*, and TESObjectREFR_InitItem then called
 * TESClass::IsGuard (0x005F6E60) on it -> SIGSEGV reading [text+0x54]. A class pointer must be a real form
 * (heap + vtable in .rodata); return null when the slot still holds a raw/uninitialised value instead of
 * crashing, and log the ref/base so the producer of the malformed base stays visible in report.txt. */
extern void* __fnv_F_00502430(void* actorBase);            /* TESActorBase::GetClass */
void* __fnv_F_00884350(void* self)
{
    uintptr_t sv = (uintptr_t)self;
    if (!self || sv < 0x01000000 || sv >= 0x12000000 || (sv & 3)) return 0;
    void** vt = *(void***)self;
    if (!vt) return 0;
    int (*isCharacter)(void*) = (int (*)(void*))vt[0x218 / 4];
    if (!isCharacter || !isCharacter(self)) return 0;
    void* base = __fnv_F_007af430(self);
    if (!base) return 0;
    void* cls = __fnv_F_00502430(base);
    if (!fnv_form_ptr_ok((uintptr_t)cls))
    {
        static int logged;
        uintptr_t bv = (uintptr_t)base;
        if (logged++ < 5)
            plat_log("class: ref=%p base=%p basevt=%p formType=%d field130=%p -> %p dropped", self, base,
                     bv >= 0x01000000 && bv < 0x12000000 ? *(void**)base : 0,
                     bv >= 0x01000000 && bv < 0x12000000 ? __fnv_F_00401170(base) : -1,
                     bv >= 0x01000000 && bv < 0x12000000 ? *(void**)((char*)base + 0x130) : 0, cls);
        plat_log("\n");
        return 0;
    }
    return cls;
}

/* 0x0056fa00 TESObjectREFR::GetRotation / GetRotationMatrix (BoundIntersectsCell, ragdoll, scripts...):
 * builds a 3x3 rotation matrix from the reference's angles. The unit that defines it declares
 * `M3 __fastcall TESObjectREFR_GetOrientation(char*)`, so clang emits (sret=r0, this=r1); every call site
 * declares a member function returning the matrix, so clang emits (this=r0, sret=r1). At runtime the
 * mismatched call passed the reference as the matrix buffer and the output stack slot as `this`; the virtual
 * check at vtable+0x40 then read [0x05050505] (SIGSEGV 0x0056FA00+0x14). Rebuild the body with the caller's
 * convention: this=r0, out=r1; vtable slot at byte +0x100 chooses the z-only path, 0x00A59540 fills the matrix. */
extern void __fnv_F_00a59540(void* matrix, float x, float y, float z);   /* SetRotationFromEulerXYZ */
void __fnv_F_0056fa00(void* self, void* out)
{
    if (!self || !out) return;
    uintptr_t sv = (uintptr_t)self;
    if (sv < 0x01000000 || sv >= 0x12000000 || (sv & 3)) return;
    void** vt = *(void***)self;
    if (!vt) return;
    int (*useZOnly)(void*) = (int (*)(void*))vt[0x100 / 4];
    float x = *(float*)((char*)self + 0x24);
    float y = *(float*)((char*)self + 0x28);
    float z = *(float*)((char*)self + 0x2c);
    if (useZOnly && useZOnly(self)) x = y = 0.0f;
    __fnv_F_00a59540(out, x, y, z);
}

/* 0x0056fb10 TESObjectREFR::GetMinBounds: same struct-return ABI split as 0x0056FA00. The definition unit
 * writes it as a free function returning NiPoint3, which GCC/ARM returns in s0-s2; every decompiled caller is
 * a member function and passes (this=r0, out=r1). Rebuild it with the member convention: get the 3D object,
 * read the BSBound extra data and copy its minimum point into `out`, or copy NiPoint3::ZERO (exe 0x011f426c)
 * when there is no such extra data. */
extern void* __fnv_F_0043fcd0(void* ref);                 /* GetReferenceType / Get3D */
extern void* __fnv_F_0050ea90(void);                       /* BSBound_Tag */
extern void* __fnv_F_00a5bdd0(void* object, void* tag);    /* NiAVObject::GetExtraData */
extern void __fnv_F_0050ea10(void* bound, void* out);      /* BSBound::GetBoundMin */
extern unsigned char __fnv_D_011f426c[];                   /* NiPoint3::ZERO */
extern unsigned char __fnv_D_011ca3b8[];                   /* g_011ca3b8 (min-bound scratch) */
void __fnv_F_0056fb10(void* self, void* out)
{
    if (!out) return;
    void* src = __fnv_D_011f426c;
    void* p3d = self ? __fnv_F_0043fcd0(self) : 0;
    if (p3d)
    {
        void* extra = __fnv_F_00a5bdd0(p3d, __fnv_F_0050ea90());
        if (extra) { __fnv_F_0050ea10(extra, __fnv_D_011ca3b8); src = __fnv_D_011ca3b8; }
    }
    memcpy(out, src, 12);
}

/* 0x00600ad0 / 0x00600b00: the IdleAnimationManager's string-map ctor and dtor were decompiled with a vtable
 * address written as a three-character string literal "@\r`" (bytes 40 0D 60 = 0x00600D40). Storing the
 * literal's address (0x00A8D8E9 in .rodata, a real string) into the map's first word made
 * NiTMapBase::GetAt (0x00853130) treat the string as a vtable: [vtable+4] was the ASCII "Data" of
 * "Data\\Sound\\Voice..." and it branched there (SIGSEGV at 0x00853130+0x20). The base ctor 0x00600FD0 already
 * installs the correct map vtable (exe 0x0104A0D0, ELF 0x00B920D0), so keep that vtable and do not overwrite it;
 * the dtor restores the same base vtable before calling the base dtor 0x00600D70. */
extern void __fnv_F_00600fd0(void* self, int a, int b);
extern void __fnv_F_00600d70(void* self);
extern unsigned char __fnv_D_0104a0d0[];
void* __fnv_F_00600ad0(void* self, int a, int b)
{
    if (!self) return 0;
    __fnv_F_00600fd0(self, a, b);
    *(void**)self = __fnv_D_0104a0d0;
    return self;
}
void __fnv_F_00600b00(void* self)
{
    if (!self) return;
    *(void**)self = __fnv_D_0104a0d0;
    __fnv_F_00600d70(self);
}

void __fnv_F_00488350(void* self, void* ref, void* container)
{
    if (!ref || !container) return;
    uintptr_t v = (uintptr_t)self;
    if (v < 0x01000000 || v >= 0x12000000) return;             /* not a leveled-list object */
    fnv_lazy_init_form((char*)self - 0x30);                    /* owning form */
    if (fnv_leveled_needs_resolve(self))                       /* raw LVLO form IDs: resolve them now */
        __fnv_F_00488570(self, (char*)self - 0x30);
    float mult = 1.0f;
    int allBelow = 0;
    __fnv_F_004214f0(__fnv_F_005d43c0(ref), &mult, &allBelow);
    unsigned int level = __fnv_F_00567e10(ref, 1);
    int ilevel = (int)((float)level * mult);                   /* level is positive: truncation == floor */
    if (ilevel < 1) ilevel = 1;
    __fnv_F_00487f70(self, (unsigned short)ilevel, 1, container, allBelow);
    /* If every LVLO entry was unresolved and removed, SetTemplateReference reads *(container+4) as the first item
     * and dereferences it without a null check (SIGSEGV at 0x0047ce10+0xbc). Give it a real, destructible empty
     * entry (count 1, object 0): base6 becomes null and both callers skip the per-item work, while ~TESContainer
     * can still free the block through InventoryItemEntry::Destroy. */
    if (*(void**)((char*)container + 4) == 0)
    {
        extern void* __fnv_F_00401000(unsigned int size);   /* game operator new */
        unsigned int* entry = (unsigned int*)__fnv_F_00401000(12);
        if (entry)
        {
            entry[0] = 1;   /* count */
            entry[1] = 0;   /* object */
            entry[2] = 0;   /* extra */
            *(void**)((char*)container + 4) = entry;
            *(void**)((char*)container + 8) = 0;
        }
    }
}

/* 0x004bffb0 InventoryChanges::GetOriginalContainer(): pRef ? TESObjectREFR::GetContainer(pRef) : 0.
 * 0x004d1440 (InventoryChanges::InitLeveledItems) calls it and then walks the container, looking for entries
 * whose object is a TESLevItem (form type 0x34), and calls PopulateContainerWithLeveledItems on levItem+0x30.
 * That path does not pass through the 0x00488350 shim above. If the ESM's LVLO entries are still raw form IDs
 * (0x01083E1 here - TESLevItem was loaded but its own InitItem has not run yet), Populate dereferences the raw
 * ID as a form: [raw] is a heap word, [raw+0xE4] is outside it -> SIGSEGV at 0x00487f70+0x17C.
 * Resolve the leveled lists of the returned container before handing it to the caller; the walk itself is
 * unchanged. This is a strong definition over stitch's weak one, so no re-stitch is needed. */
extern void* __fnv_F_0055d310(void* ref);                  /* TESObjectREFR::GetContainer (base's container) */
void* __fnv_F_004bffb0(void* self)
{
    if (!self) return 0;
    void* ref = *(void**)((char*)self + 4);                 /* InventoryChanges::pRef */
    if (!ref) return 0;
    void* container = __fnv_F_0055d310(ref);
    if (container)
    {
        static int busy;                                    /* InitItem's warnings may re-enter */
        if (!busy) { busy = 1; fnv_resolve_container_leveled(container); busy = 0; }
    }
    return container;
}

/* 0x00487be0 TESLeveledList::GetFormAsLeveledList(TESForm*): form types 0x2C, 0x2D, 0x34 and 0x4C embed a
 * TESLeveledList at +0x30. PopulateContainerWithLeveledItems calls this for a nested leveled form and recurses
 * into the result, bypassing 0x004bffb0; resolve that list here too, otherwise a nested raw LVLO causes the
 * same crash inside the recursion. Return null (as the original does for other form types) when the component
 * is not a real leveled list. */
void* __fnv_F_00487be0(void* form)
{
    if (!form) return 0;
    uintptr_t v = (uintptr_t)form;
    if (v < 0x01000000 || v >= 0x12000000) return 0;
    unsigned int type = __fnv_F_00401170(form);
    if (type != 0x2c && type != 0x2d && type != 0x34 && type != 0x4c) return 0;
    void* list = (char*)form + 0x30;
    uintptr_t vt = *(uintptr_t*)list;
    if (vt < FNV_VTABLE_BEGIN || vt >= FNV_VTABLE_END) return 0;      /* no leveled-list component */
    fnv_resolve_leveled_list(list, form);
    return list;
}

/* 0x00952830 PlayerCharacter::AddTopic(int topicInfo, bool sort): the weak unit definition (blk_00940000_od.cpp)
 * is called from TESTopic::InitializeTopic for a random topic with `this = g_thePlayer` (exe 0x011dea3c). The
 * emulator never creates the player, so the global is null: the function does `this + 0x6a8` and walks the topic
 * list, which becomes address 0x6a8 (SIGSEGV on `ldr r0,[r0]` at 0x00952830+0x3c, still inside LoadDataFiles).
 * Rebuild the body (it is a tiny sorted-list insert) and return false when there is no player: nothing to add. */
extern void* __fnv_F_00464e30(void* self);              /* folded getter: self + 0x6a8 */
extern void* __fnv_F_006815c0(void* list);              /* GetItem: the node itself */
extern void* __fnv_F_00726070(void* list);              /* GetNext */
extern void __fnv_F_005ae3d0(void* list, void* valueRef); /* BSSimpleList::AddHead */
extern void __fnv_F_0061a5a0(int flag, void* list);      /* SortTopicList */
int __fnv_F_00952830(void* self, int value, int param_3, int pad)
{
    (void)pad;
    if (!value || !self) return 0;
    void* entry = __fnv_F_00464e30(self);
    while (entry)
    {
        void* slot = __fnv_F_006815c0(entry);
        if (!slot || *(int*)slot == 0) break;
        if (*(int*)slot == value) return 0;
        entry = __fnv_F_00726070(entry);
    }
    __fnv_F_005ae3d0((char*)self + 0x6a8, &value);
    if (param_3) __fnv_F_0061a5a0(1, __fnv_F_00464e30(self));
    return 1;
}

/* 0x00464e30 is the folded "return this + 0x6a8" getter (PlayerCharacter's topic list, bound to many names).
 * LoadDataFiles ends its form pass with `SortTopicList(1, g_thePlayer->GetSelfOffset6A8())`; with g_thePlayer
 * still null (we never create the player) the getter returned 0x6a8 and SortTopicList walked that address
 * (SIGSEGV). Return 0 for a null object: SortTopicList then takes its documented fallback list
 * (g_dataHandler + 0x108) instead of a bogus pointer. */
void* __fnv_F_00464e30(void* self)
{
    return self ? (char*)self + 0x6a8 : 0;
}

/* 0x00401170 TESForm::GetFormType. The body is just `ldrb r0, [r0, #4]`; every caller assumes a
 * valid form. InitReference (0x0055d760) resolves the reference's base through the folded +0x20 getter
 * and calls GetFormType without checking it: crash dump 37 (build 1ec8fc75ff96, LoadForm 66552) has
 * PC 0x004cb764, LR 0x0051e6f8, r0 = 0, i.e. `ldrb r0, [r0, #4]` on a reference whose base form was
 * never resolved. A null form has no type; return 0 so the caller's `== 0x29` test takes the ordinary
 * "different form type" branch instead of faulting. Callers in this file already check for null. */
extern unsigned int __real___fnv_F_00401170(void* form);
unsigned int __wrap___fnv_F_00401170(void* form)
{
    if (!form)
    {
        static int logged;
        if (logged++ < 8) plat_log("GetFormType: null form, returning 0\n");
        return 0;
    }
    return __real___fnv_F_00401170(form);
}

/* 0x00502430 TESActorBase::GetClass (also bound as TESActorBase::GetClass/GetSceneRoot in other units): folded * `return *(TESClass**)(this + 0x130)`. TESNPC::Load stores the raw CNAM form ID there and TESNPC::InitItem
 * replaces it with the resolved TESClass*. The reference initializer runs from the object array in LoadDataFiles
 * before every actor base has had its InitItem (a placed reference can sit before its NPC in the form array), so
 * the base still holds the ID (0x801 here) and IsGuard() dereferenced it. Run the base's virtual InitItem once on
 * demand and re-read the field; a guard keeps InitItem -> ... -> GetClass recursion out.
 * A later crash (0x005F6E60+0x0) had a text pointer here: [base+0x130] was "pipb" (0x62706970), i.e. the slot
 * was overwritten, not just a raw ID. Treat any value that is not a real form (heap + vtable in .rodata) as
 * unresolved, and do not run InitItem on `self` unless the actor base itself is a real form. */
extern void plat_log(const char*, ...);
extern unsigned int __fnv_F_0084e3a0(void* form);
void* __fnv_F_00502430(void* self)
{
    if (!self || !fnv_form_ptr_ok((uintptr_t)self)) return 0;
    void* p = *(void**)((char*)self + 0x130);
    if (p && !fnv_form_ptr_ok((uintptr_t)p))
    {
        static int initializing;
        if (!initializing)
        {
            initializing = 1;
            void** vt = *(void***)self;
            void (*initItem)(void*) = (void (*)(void*))vt[0x88 / 4];
            if (initItem) initItem(self);
            initializing = 0;
            p = *(void**)((char*)self + 0x130);
        }
        if (p && !fnv_form_ptr_ok((uintptr_t)p))
        {
            static int logged;
            if (logged < 16)
            {
                ++logged;
                plat_log("GetClass: actor base %p (form %08X, flags %02X) class %p vt %p after InitItem\n", self,
                         __fnv_F_0084e3a0(self), *(unsigned char*)((char*)self + 8), p,
                         (uintptr_t)p >= 0x01000000 && (uintptr_t)p < 0x12000000 ? *(void**)p : 0);
            }
            return 0;
        }
    }
    return p;
}

/* 0x00572b60 TESObjectREFR::SetPosition/SetReferenceVector(NiPoint3). The decompiled `MakeUpdater(this, pos)
 * .ApplyPosition()` has no real MakeUpdater in any unit: the recompiled call went to the folded getter
 * FUN_005d43c0 (= this + 0x44, the extra-data list) and ApplyPosition to SetPositionExtraData (0x0041b180),
 * but the argument registers were clobbered, so SetPositionExtraData received the address of its own stack
 * temporary as the BaseExtraList and walked pHead = g_dataHandler (+8 of which is 1) -> SIGSEGV in AddExtra.
 * Rebuild it as the original: the extra-data list is reference + 0x44; position at ref + 0x1f4 (virtual GetPos
 * when the passed vector is zero), angle at ref + 0x24. FUN_0041b180 takes its Vec3 by value in r3+stack,
 * FUN_0041b120 takes it as three floats in s0-s2. */
typedef struct { unsigned int x, y, z; } FnvVec3i;
extern void* __fnv_F_005d43c0(void* ref);            /* folded getter: ref + 0x44 */
extern void* __fnv_F_00430830(void* ref);            /* folded getter: ref + 0x24 (angles) */
extern void __fnv_F_0041b180(void* list, void* out, void* ref, FnvVec3i pos);
extern void __fnv_F_0041b120(void* list, void* out, void* ref, float x, float y, float z);
void __fnv_F_00572b60(void* self, float px, float py, float pz)
{
    FnvVec3i out;
    float x = px, y = py, z = pz;
    if (x == 0.0f && y == 0.0f && z == 0.0f)
    {
        void** vt = *(void***)self;
        const float* p = ((const float* (*)(void*))vt[0x1f4 / 4])(self);
        if (p) { x = p[0]; y = p[1]; z = p[2]; }
    }
    union { float f; unsigned int u; } ux, uy, uz;
    ux.f = x; uy.f = y; uz.f = z;
    FnvVec3i pos;
    pos.x = ux.u; pos.y = uy.u; pos.z = uz.u;
    __fnv_F_0041b180(__fnv_F_005d43c0(self), &out, self, pos);
    const float* ang = (const float*)__fnv_F_00430830(self);
    __fnv_F_0041b120(__fnv_F_005d43c0(self), &out, self, ang[0], ang[1], ang[2]);
}

/* 0x0087f9f0 Actor::GetLevel(): `return ((TESActorBaseData*)((char*)GetActorBase() + 0x30))->GetLevel()`. A
 * reference whose base actor was not resolved yet (or a stub actor with no base) makes GetActorBase() null and
 * the +0x30 becomes 0x30: SIGSEGV in TESActorBaseData::GetLevelExact (`ldrh r0,[r0,#12]`). Guard the base and
 * return level 0, like the reference initializer's other "no base yet" fallbacks. The body is two instructions;
 * rebuild it. */
extern void* __fnv_F_007af430(void* self);
extern unsigned short __fnv_F_0047ded0(void* actorBaseData);
unsigned short __fnv_F_0087f9f0(void* self)
{
    void* base = __fnv_F_007af430(self);
    if (!base) return 0;
    return __fnv_F_0047ded0((char*)base + 0x30);
}

/* 0x004826d0 FUN_004826d0(TESForm*), used by InventoryChanges::FUN_004d1960: dynamic_cast to TESScriptableForm
 * and return its script (the folded getter at +4). The inventory initializer passes an unresolved CNTO/CNAM form
 * ID (0x1BA00) when the base container has not been initialized yet, and __RTDynamicCast walked the instruction
 * word at that address as a vtable (SIGSEGV in complete_object). Resolve small values through
 * TESForm::GetFormByID first; if the lookup fails keep the original value (it may be a static form). */
extern void* __fnv_F_004839c0(unsigned int formID);   /* TESForm::GetFormByID */
extern void* __fnv_F_00ec43fb(void* p, int d, void* s, void* t, int r); /* FNV_DynamicCast */
extern char __fnv_D_01183028[], __fnv_D_01183254[];
void* __fnv_F_004826d0(void* form)
{
    if (form && (uintptr_t)form < 0x01000000)
    {
        void* resolved = __fnv_F_004839c0((unsigned int)(uintptr_t)form);
        if (!resolved) return 0;          /* unresolved form ID: no form, hence no script */
        form = resolved;
    }
    void* sf = __fnv_F_00ec43fb(form, 0, __fnv_D_01183028, __fnv_D_01183254, 0);
    return sf ? __fnv_F_00726070(sf) : 0;
}

/* ---------------------------------------------------------------------------------------------------------------
 * MISSING traps from run.log (docs/missing-triage.md). Each one is the real body for a symbol that only the
 * runtime trap table defined; a strong definition in this object overrides the weak trap.
 * --------------------------------------------------------------------------------------------------------------- */

/* 0x00469860 TESDataHandler::FormIDExists(unsigned int) (also bound as FormIDExists on many handler views and as
 * IsRenderTargetId in one unit): the folded form-table lookup. Return whether the form table has the id. */
extern void* __fnv_F_004839c0(unsigned int formID);   /* TESForm::GetFormByID */
int __fnv_F_00469860(void* self, unsigned int formID)
{
    (void)self;
    return __fnv_F_004839c0(formID) != 0;
}

/* 0x00402d40 BaseFormComponent::Init(): the default virtual is empty (the same slot every component without an
 * override shares; the real Free is 0x00483710, already shimmed through 0x00402d50). */
void __fnv_F_00402d40(void* self)
{
    (void)self;
}

/* 0x00a62110 ??__EgNiPoint3StartupDst: the compiler-generated copy-initialization of the 17-DWORD NiPoint3
 * startup table (gNiPoint3StartupDst = gNiPoint3StartupSrc). Exe VAs 0x011aa2a0 / 0x011f4600. */
extern unsigned int __fnv_D_011aa2a0[17];
extern unsigned int __fnv_D_011f4600[17];
void __fnv_F_00a62110(void)
{
    for (int i = 0; i < 17; ++i) __fnv_D_011f4600[i] = __fnv_D_011aa2a0[i];
}

/* TESModel::GetModelFilePath/SetModelFilePath (virtual slots 5/6): TESModel derives from BaseFormComponent, then
 * holds BSStringT<char> m_kModelFilePath at +4 ({char* pString; ushort sLen; ushort sMaxLen}). The no-arg virtual
 * returns pString; the setter forwards to BSStringT<char>::Set (0x004037f0). The unit that defines these is not
 * built, so both were MISSING traps (see also ?vfn_18~TESModel, which is a wrong vtable slot for the same setter).
 * Declared with the exact MSVC names so they override the traps. */
extern int __fnv_F_004037f0(void* str, const char* text, unsigned int length);   /* BSStringT<char>::Set */
const char* shim_TESModel_GetModelFilePath(void* self)
    __asm__("\"?GetModelFilePath~TESModel~~UAAPBDXZ\"");
const char* shim_TESModel_GetModelFilePath(void* self)
{
    const char* p = self ? *(const char**)((char*)self + 4) : 0;
    return p ? p : "";
}
void shim_TESModel_SetModelFilePath(void* self, const char* path)
    __asm__("\"?SetModelFilePath~TESModel~~UAAXPBD~Z\"");
void shim_TESModel_SetModelFilePath(void* self, const char* path)
{
    if (self) __fnv_F_004037f0((char*)self + 4, path, 0);
}

/* 0x00435040 ExtraLevCreaModifierCtor(ExtraLevCreaModifier*): BSExtraData(0x1E), vtable DAT_01015e10, modifier 4.
 * The caller's prototype is the one-argument `void* f(void*)` (the original body ignores the second argument). */
extern void __fnv_F_0040ec80(void* self, unsigned char type);   /* BSExtraData::BSExtraData(type) */
extern char __fnv_D_01015e10[];
void* shim_ExtraLevCreaModifierCtor(void* self)
    __asm__("\"?ExtraLevCreaModifierCtor~~YAPAXPAX~Z\"");
void* shim_ExtraLevCreaModifierCtor(void* self)
{
    __fnv_F_0040ec80(self, 0x1E);
    *(void**)self = __fnv_D_01015e10;
    *(int*)((char*)self + 12) = 4;
    return self;
}

/* ---------------- lock-free case-insensitive string map wrappers ----------------
 * modelloader.cpp 0x00449530 / 0x00449580 / 0x004495d0 lost the (key, value) arguments of the
 * virtual call: the decompiled C++ says `InvokeWithArgs()` / `Pop()` with no arguments, so the
 * recompiled wrapper leaves r1-r3 to 0x00449f80, which clobbers them (it sets r1 = self, r2 = 0).
 * On the emulator (-O1) the stale registers happen to be pointer-like, so lookups miss and the
 * modelloader cache is just useless; on the 3DS (-O2) r1 is NULL and 0x00449750 GetBucketIndex
 * dereferences it: data abort far=0 inside TESNPC::ResetFormData -> BSFaceGenManager while loading
 * FalloutNV.esm (crash_dump_00000030, PC 0x0043833c). Pass the arguments through explicitly. */
extern void  __fnv_F_0040fbf0(void* lock, int name);     /* BSSpinLock::Lock */
extern void  __fnv_F_0040fba0(void* lock);                /* BSSpinLock::Unlock */
extern void* __fnv_F_00449f80(void* self);                /* map -> lock-free interface */
extern int   __fnv_F_006ec830(void* iface, const char* key, void* out);              /* lookup */
extern int   __fnv_F_0044a130(void* iface, const char* key, void* value, int flag);  /* set */
extern int   __fnv_F_00665f20(void* iface, const char* key);                          /* remove */
int __fnv_F_00449530(void* self, const char* key, void* out)
{
    __fnv_F_0040fbf0((char*)self + 0x20, 0);
    void* iface = __fnv_F_00449f80(self);
    int r = __fnv_F_006ec830(iface, key, out);
    __fnv_F_0040fba0((char*)self + 0x20);
    return r;
}
int __fnv_F_00449580(void* self, const char* key, void* value, int flag)
{
    __fnv_F_0040fbf0((char*)self + 0x20, 0);
    void* iface = __fnv_F_00449f80(self);
    int r = __fnv_F_0044a130(iface, key, value, flag);
    __fnv_F_0040fba0((char*)self + 0x20);
    return r;
}
int __fnv_F_004495d0(void* self, const char* key)
{
    __fnv_F_0040fbf0((char*)self + 0x20, 0);
    void* iface = __fnv_F_00449f80(self);
    int r = __fnv_F_00665f20(iface, key);
    __fnv_F_0040fba0((char*)self + 0x20);
    return r;
}

/* 0x0040fbf0 RecursiveSpinLock::BSSpinLock_Lock(char* name): same body as the exe, plus a log line
 * after a second of spinning. A lock whose owner field was never initialised (decompiled ctors rely
 * on the exe's zeroed pages) or whose owner thread is gone spins forever in the decompiled code;
 * this names the owner in fnvplat.log. */
extern void Sleep(unsigned int ms);
extern int32_t InterlockedCompareExchange(volatile int32_t* p, int32_t xchg, int32_t cmp);
extern uint32_t plat_thread_id(void);
void __fnv_F_0040fbf0(void* lock, int name)
{
    (void)name;
    uint32_t me = plat_thread_id();
    volatile int32_t* owner = (volatile int32_t*)lock;
    if ((uint32_t)*owner == me)
    {
        ++*(uint32_t*)((char*)lock + 4);
        return;
    }
    unsigned spins = 0;
    while (InterlockedCompareExchange(owner, (int32_t)me, 0) != 0)
    {
        if (spins > 10000)
        {
            if (spins == 10001)
            {
                static int logged;
                if (logged++ < 20)
                    plat_log("spinlock stuck: lock=%p owner=0x%x me=0x%x\n", lock, (unsigned)*owner, (unsigned)me);
            }
            Sleep(1);
        }
        else
            Sleep(0);
        ++spins;
    }
    *(uint32_t*)((char*)lock + 4) = 1;
}

/* The unit holding FormHeap_Allocate (0x00401000) is the AI middle-high process unit, which does not compile
 * for Clang yet; start-up calls this allocator first, so forward it to the game's real heap as the original does.
 *
 * The game constructs forms with `new`, whose first step is this allocator, and the decompiled constructors rely
 * on the member storage being zero (TESRace::ResetFormData, for instance, walks the FaceGenMatrix vectors without
 * initialising them). The original form heap only ever grows into fresh zero pages during load; when a block is
 * reused, its old contents make those vectors look valid and std::vector::resize walks a stale range. Zero every
 * block here so a reused allocation behaves like the fresh one. */
extern void* __fnv_F_00401020(void);                          /* MemoryManager::Instance */
extern void* __fnv_F_00aa3e40(void* manager, unsigned int size); /* MemoryManager::DoHeapAlloc */
void* __fnv_F_00401000(unsigned int size)
{
    void* memory = __fnv_F_00aa3e40(__fnv_F_00401020(), size);
    if (memory) memset(memory, 0, size);
    return memory;
}
/* 0x00460ff0 is the folded getter `return this + 0x148`: GetFurnitureMarkerData and TESDataHandler's
 * GetBGSExplosionList share the address in the exe (identical code). The units that define it do not compile
 * yet, and LoadDataFiles calls the TESDataHandler view while initialising magic. */
__attribute__((weak)) void* __fnv_F_00460ff0(void* self)
{
    return (char*)self + 0x148;
}

/* 0x004353a0 scalar deleting destructor of ExtraXTarget (the unit comment says the class emits it).
 * Clang did not emit the ??_G body, so the vtable slot is a trap; call the destructor and operator delete
 * with the same body as the working old object. */
extern void __fnv_F_004353d0(void* self);     /* ~ExtraXTarget */
void* __fnv_F_004353a0(void* self, int flags)
{
    __fnv_F_004353d0(self);
    if (flags & 1) __fnv_F_00401030(self);
    return self;
}

/* 0x0067c420 scalar deleting destructor of TESPatrolPackageData. Clang only emits ??_G when a `delete`
 * expression is compiled in the unit; the new packagedatapatrol.cpp does not, so the vtable slot stayed a
 * named trap and PkgLoad::LoadFromFile executed it. The old working object shows the body: call the
 * destructor, then operator delete when bit 0 is set. */
extern void __fnv_F_0067c490(void* self);     /* ~TESPatrolPackageData */
extern void __fnv_F_00401030(void* p);        /* operator delete */
void* __fnv_F_0067c420(void* self, int flags)
{
    __fnv_F_0067c490(self);
    if (flags & 1) __fnv_F_00401030(self);
    return self;
}

/* 0x00740940 TESRegionLoadHandler::GetRegionDataManager: reads a pointer from TESDataHandler + 0x624. The
 * 2026-11-09 TESDataHandler class layout has more members before that slot, so the value there is not a
 * TESRegionDataManager and TESRegion::Load's virtual ApplyEntry call jumps into string data (PC was ASCII).
 * Region data is not needed to finish LoadDataFiles: return a dummy manager whose vtable slots are no-ops. */
typedef void (*fnv_region_fn)(void);
static void fnv_region_noop(void) {}
static fnv_region_fn fnv_region_vtable[16];
static struct { fnv_region_fn* vt; } fnv_region_dummy;
void* __fnv_F_00740940(void* self)
{
    (void)self;
    if (!fnv_region_dummy.vt)
    {
        for (int i = 0; i < 16; ++i) fnv_region_vtable[i] = fnv_region_noop;
        fnv_region_dummy.vt = fnv_region_vtable;
    }
    return &fnv_region_dummy;
}

/* 0x00923000 TESAmmoInitCalls::TESAmmo_GetAmmoEffectList: `return this + 0xd4`. The unit that defines it
 * (fallout/ai/middlehighprocess.cpp) does not compile for Clang, so the call became a named trap.
 * TESAmmo::LoadForm then passed the trap's stale r0 (the form type, 41 = 'AMMO') to
 * BSSimpleList<InventoryStackRecord*>::RemoveAll, which dereferenced it as a list node. */
void* __fnv_F_00923000(void* self)
{
    return (char*)self + 0xd4;
}

/* FaceGen stream open (0x00ac5540) lives in a unit that does not compile yet. During data loading the facegen
 * .ctl file is not needed; report "not opened" so the loader leaves the facegen cache alone. */
__attribute__((weak)) int __fnv_F_00ac5540(void* self, void* fileDataRef)
{
    (void)self;
    (void)fileDataRef;
    return 0;
}
