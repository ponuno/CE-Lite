# decompcc — compiling fnv_decomp units for the 3DS

`decompcc.py` compiles the decompilation's units with Clang for ARMv6K (New 3DS) **with the Microsoft C++ ABI**: MSVC record layout, vtables, RTTI and name mangling, as in the original exe. Almost nothing in the decompilation is edited. What MSVC accepted and Clang rejects is handled in four ways:
- our headers;
- the compiler flags;
- line-preserving rewrites of a temporary copy of each unit (`srcfilter.py`);
- fixes driven by Clang's own error messages (`errfix.py`).

The few things that must change in the fork itself are under `#if defined(_MSC_VER) && !defined(__clang__)`, so MSVC builds of the fork are unchanged (`fork-patches/`, `forkfix/`).

```sh
python3 decompcc.py --syntax src/fallout/ai/actor.cpp                  # check one unit
python3 decompcc.py src/fallout/ai/actor.cpp --out actor.o            # compile one unit
python3 decompcc.py --batch units.txt --jobs 4 --objdir obj \
        --report report.tsv --errors errors.txt                       # build a list; report: unit \t errors \t object
```

It needs Clang ≥ 16. It was checked with 18.1 (`CLANGXX`, default `clang++`).
- `DECOMPCC_VERBOSE=1` prints Clang's full diagnostics.
- `DECOMPCC_KEEP=<dir>` keeps the rewritten unit and the IR.

## Pipeline (per unit)

1. **Front end:** `clang -cc1 -triple armv6k-unknown-windows-msvc` + the ARM target features (`cc1_target.json`), then `-emit-llvm -disable-llvm-passes`.
   - This gives the MSVC layout. The earlier Itanium-ABI build broke layouts through tail padding: `BSFile` was 340 bytes instead of 0x158.
   - It also gives MSVC mangling, so stitch matches the exe names directly.
2. **IR fix-ups:**
   - MSVC COMDAT kinds (`largest` etc.) → `any`;
   - `#pragma comment(lib)` linker options removed.
3. **Back end:** `clang --target=armv6k-none-eabihf -mcpu=mpcore -mfpu=vfp2 -mfloat-abi=hard -O2 -ffunction-sections -fdata-sections` → ARM ELF object.

**Flags:**
- `-fms-extensions -fms-compatibility -fms-compatibility-version=14.00`;
- `-std=gnu++14` (VS2005 code: `register`), `gnu89` for `.c`;
- `-fno-threadsafe-statics` (VS2005 has no `_Init_thread_*`);
- `-fsized-deallocation`;
- `-fcxx-exceptions` without `-fexceptions`: `try` parses, handlers are dropped, and `throw` → `_CxxThrowException`.

## Headers (`include/`)

Our own and minimal, with MSVC names and signatures:
- **CRT:** `string.h`, `math.h`, `stdlib.h`, `stdio.h`, `ctype.h`, `malloc.h`, `float.h`, `errno.h`, `new`, `typeinfo`, `cmath`, `cstring`, `cstddef`, `crtdefs.h`. Not newlib/libstdc++, because the decompilation has its own STL reconstruction in `namespace std`.
- **`_msvc.h`** (force-included):
  - SAL macros, `_CRT_ALIGN`, `_byteswap_*`, `_Interlocked*`, `__rdtsc`, `__readfsdword`, `_CxxThrowException`;
  - the errfix helpers `__fnv_rcast`, `__fnv_lv`, `__fnv_ctorcall`, `__fnv_opaque`.
- **Win32:**
  - `windows.h` (types, constants);
  - `win32_decls.h`: one declaration per function, the consensus of the decompilation's own declarations. It is skipped where the unit declares the function itself.
  - `commctrl.h`, `wingdi.h`.
- **`d3d9.h`:** COM interfaces with the methods in the real vtable order, enums, and the real `D3DCAPS9` layout.
- **`fnv_sse.h`** (also via `xmmintrin.h`/`emmintrin.h`/`mmintrin.h`/`intrin.h`): the MSVC `__m128`/`__m128i`/`__m64` unions and about 80 intrinsics as inline C++. This is the place for VFP code later.

**Per unit:**
- The system headers the unit includes are force-included at global scope, because some units include them inside a namespace.
- `-include typeinfo` is added where `typeid` is used.
- A Clang VFS overlay handles include case: Windows resolves `"Actor.h"` to `actor.h`.

## Source rewrites (`srcfilter.py`, before compiling; line numbers stay)

| Rule | MSVC accepts | Here |
|---|---|---|
| R1/R1b | `operator new/delete` in a namespace; the unit's own placement new (also `extern`/`__forceinline`); inline replacement new | removed. `<new>` and the platform's global new/delete are the only definitions |
| R2 | the same Win32 function declared with different signatures | one variadic C declaration |
| R3/R3b, R9, R11 | `extern "C"` placeholders (`DAT_`/`FUN_`) with conflicting types | C++ linkage. stitch maps the name back |
| R4 | the unit's own `__m128` and `_mm_*` | ours (`using ::__m128` in namespaces) |
| R6 | `__asm` `rdtsc` / `fld+fistp` / `fsincos` | C |
| R7/R8/R10 | `__declspec(thread)` and plain globals mixed for one `.tls` variable | reconciled with the exe's `.tls` addresses. One TLS image from the exe |
| R12, R14, R15, R16 | own Win32 handle typedefs; `enum E;`; SEH `__try/__except`; `struct std { static … }` | standard forms |

## Error-driven fixes (`errfix.py`, up to 4 compile rounds)

Only the spot Clang reports is rewritten:
- an rvalue cast to a reference (`reinterpret_cast`, C-style, `static_cast<const B&>`) → `__fnv_rcast`. The operand may span several lines.
- a temporary bound to `T&` → `__fnv_lv`;
- `template<>` added where MSVC omits it; class specializations in a namespace moved to global scope (`move_specializations`), and duplicates dropped;
- **explicit specialization after instantiation**: the specialization is declared at namespace scope before its first use (`declare_specializations`). For headers this needs `forkfix/specdecl.py`.
- **`call to F is ambiguous` / `not visible in the template definition`**: MSVC looks up only at instantiation, where a later declaration in the same namespace wins. That declaration is placed before the use (`forward_declare_ambiguous`).
- `void*` / string literal → pointer parameter (also when the error is "no matching function"); return-type casts;
- **a class with only a placement `operator delete` and a virtual destructor**: a usual `operator delete` forwarding to `::` is added (`usual_delete`);
- a struct defined in a result type (`struct {…}* F();`) gets a name (`name_result_structs`);
- a unit's copy of a Win32 struct that our header defines → dropped (`drop_header_structs`);
- the same `extern "C"` function declared twice with types that are equivalent on x86 → the later pure declaration is dropped. A placeholder declared with another signature than its definition → that declaration gets C++ linkage.
- `X::X();` inside a member → `__fnv_ctorcall(this)`. `&((T*)p)->T::T()` gets the same treatment.
- `m128_f32.x` on a unit's own `__m128` with struct lanes → `m128_f32[0]`;
- **`((variadic fn*)&f)(…)`** makes Clang 18 emit invalid IR ("Broken module"). The call goes through `__fnv_opaque(&f)` instead.
- also: `extern` for unsized arrays and `const T x;`, `extern "C"` function pointers, `__if_exists(T::T)`, `class ::X;`, `::new` for hidden placement new, ordered pointer comparisons, unnamed `extern struct`.

## Fork patches

The fork changes are listed in `fork-patches/*.patch` (`git diff` of the fork). They are applied with `forkfix/fp.py` (`patch`, `insert_after`); running a patch script again is safe.

| Patch | Contents |
|---|---|
| 0001 | `fnv_asm_helpers.h`: portable non-x86 branch. `layout_support.h`: Interlocked, NiPointer refcount |
| 0002 | `extradatalist.cpp`, `tesobjectcell.cpp`, `playercharacter.cpp`, `tesscriptfunctions.cpp` |
| 0003 | specialization declarations in `bssimplearray.h`, `nitarray.inl`, `nitset.inl`, `threadsafestructures.inl` (from `specdecl.py`); `blk_00ac0000` forward declaration; `tesworldspace`, `bipedanim`, `niintegersextradata`, `original_setting_initializers.h` (`patches_r3.py`) |

Some fork patches use the helpers from `_msvc.h` (`__fnv_lv`), so the fork's non-MSVC branch is meant to be built through decompcc.

## Result (2026-11-06, MS ABI)

- **All 1923 units compile.** The list is every `units.json` unit except Havok, BSShader and SpeedTree (the batch list had 10 duplicate lines, which earlier inflated the count).
- **Logic functions with a compiled definition after stitching: 99.3 %** (38 790 of 39 051, generated initializers not counted). Before this round: 81.4 %.
  - The other 261 are in 109 units that compile but whose function is not matched to an address, about 48 KB of original code. Examples: implicit `operator delete` wrappers (`??_G…`) that MSVC generates and Clang emits only when used, and static functions inside a unit. This is a stitch matter, not a compile one.
- **Full link:** no unresolved data references.
  - `.text` 9.1 MB, `.rodata` 2.4 MB, `.data` 1.2 MB, TLS 18 KB.
- **The last 5 units (7 functions) use the real MSVC STL** (`<vector>`, `<map>`, `<string>`, `<stdexcept>`, `<memory>`) with VS2008 internals (`_Vector_val`, `_Container_base_aux_alloc_real`, `_Tree`, `_Destroy_range`, ...). They compile against `include/vc9/`, our own compact subset with the VC9 layout. It is searched last, so no other unit changes.
  - Layouts: `vector` 24 bytes (container base 8, allocator, `_Myfirst/_Mylast/_Myend`), `string` 28, vector iterator 8, tree node `_Left,_Parent,_Right,value,_Color,_Isnil`. The layout is taken from the units' own proven stand-ins, and the build checks it with `static_assert`.
  - Not implemented means not declared, so a unit that needs it fails to compile: `map::erase`, tree copy and assignment, `set`/`multimap`.
  - Tested on the host (`test/vc9_stl_test.sh`: red-black invariants over 120 000 inserts, vector insert/erase/resize, string, exceptions).
