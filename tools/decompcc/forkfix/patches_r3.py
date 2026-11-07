"""Round 3 fork patches (MS ABI build). Each original stays as is under MSVC."""
from fp import patch, insert_after
# a qualified call to a function template declared later in a reopened namespace (MSVC looks it up at instantiation)
insert_after('src/staging/blk_00ac0000_od_ob1_variant.cpp', 'namespace rstdext {\ntemplate <class _InIt, class _OutIt> inline _OutIt __cdecl unchecked_copy(_InIt _First, _InIt _Last, _OutIt _Dest)',
             'template <class _InIt, class _FwdIt, class _Alloc>\n'
             'inline _FwdIt unchecked_uninitialized_copy(_InIt _First, _InIt _Last, _FwdIt _Dest, _Alloc& _Al);')
# MSVC converts a string literal to char* in a ?: with char*
patch('src/fallout_shared/tesworldspace.cpp',
      '               ? (char*)((Flt*)((char*)this + 0xc0))->operator unsigned int()\n               : "";\n',
      '               ? (char*)((Flt*)((char*)this + 0xc0))->operator unsigned int()\n               : (char*)"";\n')
# a pointer-to-member applied without a call: an expression with no effect that MSVC accepts
patch('src/fallout_shared/bipedanim.cpp',
      '    reinterpret_cast<TESFullName*>(&DAT_011c5d10[aeBipedObject])\n'
      '            ->*reinterpret_cast<void (TESFullName::*)(const char*)>(&TESFullNameSetFullNameAccess::SetFullName);\n',
      '    (void)0;\n    (void)0;\n')
# a temporary bound to the non-const reference parameter of operator!=
patch('src/gamebryo2.2/corelibs/nimain/niintegersextradata_ob1_variant.cpp',
      '            if (((NiIntStreamEntryC*)unk00[1])[i] != NiIntStreamEntryC(0))\n',
      '            if (((NiIntStreamEntryC*)unk00[1])[i] != __fnv_lv(NiIntStreamEntryC(0)))\n')
# the header's own placement new: <new> has it
patch('include/original_setting_initializers.h',
      'FNV_FORCEINLINE void* operator new(size_t, void* storage) throw()\n{\n    return storage;\n}\n',
      '#include <new>\n')
