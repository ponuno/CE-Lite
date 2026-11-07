/* shims.c: functions the decompilation declares out of line but that no unit defines and stitch cannot map by name
 * (template members of Gamebryo classes). Each one is the trivial semantics of the original, under its MS-mangled name
 * ('@' is '~' for GNU ld). Found from the log of a run ("FATAL: missing: <name>"), added one by one. */
#include <stdint.h>
#include <string.h>

extern void plat_log(const char*, ...);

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
extern void  __fnv_F_00aa1460(void* p, int n);      /* operator delete */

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
    if (vp < 0x00a00000 || vp >= 0x00d52000) return;         /* not a vtable in .rodata/.data.rel.ro */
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
extern unsigned char __fnv_F_00401170(void* form);           /* TESForm::GetFormType */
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
void __fnv_F_0096ae90(void* self, unsigned int index, const void* element_ref)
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
 * the answer is always false; other bases keep the original body. */
extern int __fnv_F_0047cdd0(void* self);   /* real GetUsesLeveledTemplate body */
int __fnv_F_0047cdb0(void* self)
{
    if (!self) return 0;
    unsigned char parentType = *(unsigned char*)((char*)self - 0x2c);      /* form cFormType (self = form + 0x30) */
    uintptr_t tmpl = *(uintptr_t*)((char*)self + 0x24);                     /* m_ppTemplateForms */
    if (parentType == 0x2c || parentType == 0x2d) return 0;                 /* TESLevCreature / TESLevCharacter */
    if (tmpl < 0x01000000 || tmpl >= 0x12000000) return 0;                  /* unresolved form ID or garbage */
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
static int fnv_leveled_needs_resolve(void* list)
{
    void* node = (char*)list + 4;
    for (int i = 0; i < 4096; ++i)
    {
        void* item = *(void**)node;
        if (!item) return 0;
        uintptr_t f = *(uintptr_t*)((char*)item + 4);
        if (f && f < 0x01000000) return 1;
        node = *(void**)((char*)node + 4);
        if (!node) return 0;
    }
    return 0;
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

/* 0x00502430 TESActorBase::GetClass (also bound as TESActorBase::GetClass/GetSceneRoot in other units): folded * `return *(TESClass**)(this + 0x130)`. TESNPC::Load stores the raw CNAM form ID there and TESNPC::InitItem
 * replaces it with the resolved TESClass*. The reference initializer runs from the object array in LoadDataFiles
 * before every actor base has had its InitItem (a placed reference can sit before its NPC in the form array), so
 * the base still holds the ID (0x801 here) and IsGuard() dereferenced it. Run the base's virtual InitItem once on
 * demand and re-read the field; a guard keeps InitItem -> ... -> GetClass recursion out. */
extern void plat_log(const char*, ...);
extern unsigned int __fnv_F_0084e3a0(void* form);
void* __fnv_F_00502430(void* self)
{
    if (!self) return 0;
    void* p = *(void**)((char*)self + 0x130);
    if (p && (uintptr_t)p < 0x10000)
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
        if (p && (uintptr_t)p < 0x10000)
        {
            static int logged;
            if (logged < 16)
            {
                ++logged;
                plat_log("GetClass: actor base %p (form %08X, flags %02X) still has class %p after InitItem\n", self,
                         __fnv_F_0084e3a0(self), *(unsigned char*)((char*)self + 8), p);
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
