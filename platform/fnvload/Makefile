# fnvload: the game's start-up code on the New 3DS.  Needs devkitARM + libctru (devkitPro 3ds-dev) and Python 3.
#
#   make data EXE='D:/.../FalloutNV.exe' UNITS='C:/fnv-tools/units.json'    (once; reads YOUR exe, nothing is copied out)
#   make                                                                    -> fnvload.3dsx
#
# The 3dsx goes to the SD card (/3ds/fnvload.3dsx). The game folder is sdmc:/3ds/fnv/ (Data/FalloutNV.esm, Fallout.ini).
DEVKITPRO ?= /opt/devkitpro
DEVKITARM ?= $(DEVKITPRO)/devkitARM
CTRU      := $(DEVKITPRO)/libctru
PREFIX    := $(DEVKITARM)/bin/arm-none-eabi-
ARCH      := -march=armv6k -mtune=mpcore -mfpu=vfp -mfloat-abi=hard -mtp=soft
PYTHON    ?= python
EXE       ?= FalloutNV.exe
UNITS     ?= units.json
OPENDSP   := ../../third_party/opendsp
CFLAGS    := $(ARCH) -std=gnu11 -O2 -ffunction-sections -fdata-sections -Wall -Wno-unused-parameter -D__3DS__ -I$(CTRU)/include -I$(OPENDSP)/include
PLAT      := core sync thread timemem file misc msvcrt crt init shims os_3ds
PLATOBJ   := $(PLAT:%=build/%.o)
# imports.o is linked as an OBJECT, not from the archive: fnv_data.o defines every __fnv_imp_* as a weak trap,
# which would keep an archive member from being loaded (and the weak trap would win).
IMPOBJ    := build/imports.o
BUILDID   := build/build_id.o
GAMESRC   := render_f3m f3m_validate stream cell_tier game_data collision player hud interact game render_test world world_run read_delay \
             game_pause game_state save_format save_player save_inventory save_world \
             save_quests save_physics save_metadata save_npc save_game save_debug \
             save_gameplay \
             save_physics_bridge npc character character_set hitbox \
             character_detail \
             dialogue_metrics \
             item item_catalog combat inventory_runtime loot quest effects audio audio_mix dialogue \
             dialogue_camera \
             gameplay script_vm script_host \
             dialogue_voice \
             pipboy pipboy_theme pipboy_text pipboy_draw pipboy_assets \
             pipboy_input pipboy_state pipboy_notify pipboy_settings pipboy_inventory \
             pipboy_stat pipboy_items pipboy_data pipboy_map \
             top_ui top_ui_theme top_ui_draw top_ui_text top_ui_crosshair top_ui_prompt \
             top_ui_feedback top_ui_status top_ui_markers top_ui_dialogue top_ui_assets \
             top_ui_fps \
             ui_textures ui_font_data ui_icon_data \
             physics_shapes physics_events physics_objects physics_broadphase \
             physics_solver physics physics_interaction physics_projectiles \
             physics_save physics_debug prop_render event_log \
             perf_report render_sort tex_budget lod_select occlusion tex_pack
UI_BIN    := build/ui_font_monofonto_t3x.o build/ui_font_fixedsys_t3x.o \
             build/ui_icons_t3x.o build/ui_compass_t3x.o
GAMEOBJ   := $(GAMESRC:%=build/%.o) build/meshview_shbin.o \
             build/meshview_nobump_shbin.o $(UI_BIN)
.DELETE_ON_ERROR:

all: fnvload.3dsx

data: fnv_data.o

# Data the decompilation defines only WEAKLY (V/W in an object: the one-slot stand-in vtables, function-local statics)
# does not count as defined: the exe's real data overrides it (otherwise e.g. BSNiAllocator's 14-slot vtable is a 1-slot
# stand-in and a virtual call past slot 0 jumps to 0). Only strong definitions stay "decomp data".
# scoped globals named after an exe address (?DAT_xxxxxxxx~scope~~3...): alias to __fnv_D_xxxxxxxx (see the script)
data_alias.refs: objs.txt inputs/aliases.ld tools/gen_data_aliases.py
	$(PYTHON) tools/gen_data_aliases.py --nm $(PREFIX)nm --out data_alias --provided inputs/aliases.ld -- @objs.txt

data_alias.ld: data_alias.refs

data_defs.local.tsv data_refs.local.tsv: objs.txt inputs/data_defs.tsv inputs/data_refs.tsv data_alias.refs
	$(PREFIX)nm --defined-only @objs.txt | awk 'NF==3 && $$2 !~ /^[VWvw]$$/{print $$3}' | sort -u > defined.txt
	$(PREFIX)nm @objs.txt | awk '$$1=="U" || $$2 ~ /^[VWvw]$$/{print $$NF}' | grep '^__fnv_D_' | sort -u > undef_d.txt
	awk 'NR==FNR{d[$$1]=1;next} ($$3 in d)' defined.txt inputs/data_defs.tsv > data_defs.local.tsv
	$(PREFIX)nm @objs.txt | awk '$$1=="U"{print $$NF}' | grep '^__fnv_VT_' | sort -u > vt_refs.txt
	cut -f2 inputs/data_refs.tsv | sort -u > have.txt
	( cat inputs/data_refs.tsv data_alias.refs; comm -23 undef_d.txt have.txt | awk '{print substr($$1,9)"\t"$$1"\t"$$1}' ) > data_refs.local.tsv

fnv_data.o: data_defs.local.tsv data_refs.local.tsv data_alias.ld inputs/vt_override.txt tools/dataextract.py
	$(PYTHON) tools/dataextract.py --exe "$(EXE)" --units "$(UNITS)" --needed data_refs.local.tsv \
	    --decomp-data data_defs.local.tsv --decomp-funcs inputs/func_defs.tsv --vtables vt_refs.txt --vt-override inputs/vt_override.txt --out fnv_data.o
	$(PYTHON) tools/dataextract.py --exe "$(EXE)" --scan-initterm

build/%.o: platform/src/%.c platform/src/plat.h platform/src/os.h
	@mkdir -p build
	$(PREFIX)gcc $(CFLAGS) -c $< -o $@

# Game modules live next to the Makefile, not in platform/src.
build/%.o: %.c
	@mkdir -p build
	$(PREFIX)gcc $(CFLAGS) -Ibuild -Iplatform/src -c $< -o $@

$(GAMEOBJ): $(wildcard *.h) build/meshview_shbin.h build/meshview_nobump_shbin.h

$(IMPOBJ): platform/src/imports.c
	@mkdir -p build
	$(PREFIX)gcc $(CFLAGS) -c $< -o $@

libfnvplat.a: $(PLATOBJ)
	rm -f $@
	$(PREFIX)ar rcs $@ $^

main.o: main.cpp
	$(PREFIX)g++ $(ARCH) -O2 -fno-rtti -fno-exceptions -D__3DS__ -I$(CTRU)/include -c $< -o $@

build/meshview.shbin: meshview.v.pica
	@mkdir -p build
	$(DEVKITPRO)/tools/bin/picasso -o $@ $<

build/meshview_shbin.s: build/meshview.shbin
	@mkdir -p build
	$(DEVKITPRO)/tools/bin/bin2s -a 4 -H build/meshview_shbin.h $< > $@

# bin2s writes both the assembly and the include header.  The header needs its
# own rule so a clean build can create it before compiling render_f3m.c.
build/meshview_shbin.h: build/meshview_shbin.s
	@test -f $@ || $(DEVKITPRO)/tools/bin/bin2s -a 4 -H $@ build/meshview.shbin > /dev/null

build/meshview_shbin.o: build/meshview_shbin.s
	$(PREFIX)as -march=armv6k $< -o $@

# No-bump vertex shader variant: same uniforms and outputs, but the normal and
# tangent transform plus the quaternion build are dropped.  Bound per mesh when
# the bump unit is off, which is every mesh in the measured Goodsprings route.
build/meshview_nobump.shbin: meshview_nobump.v.pica
	@mkdir -p build
	$(DEVKITPRO)/tools/bin/picasso -o $@ $<

build/meshview_nobump_shbin.s: build/meshview_nobump.shbin
	@mkdir -p build
	$(DEVKITPRO)/tools/bin/bin2s -a 4 -H build/meshview_nobump_shbin.h $< > $@

build/meshview_nobump_shbin.h: build/meshview_nobump_shbin.s
	@test -f $@ || $(DEVKITPRO)/tools/bin/bin2s -a 4 -H $@ build/meshview_nobump.shbin > /dev/null

build/meshview_nobump_shbin.o: build/meshview_nobump_shbin.s
	$(PREFIX)as -march=armv6k $< -o $@

# UI atlases are already tiled/swizzled by tex3ds (tools/ui/build_ui_assets.py).
build/ui_%_t3x.s: ui/%.t3x
	@mkdir -p build
	$(DEVKITPRO)/tools/bin/bin2s -a 4 -H build/ui_$*_t3x.h $< > $@

build/ui_%_t3x.o: build/ui_%_t3x.s
	$(PREFIX)as -march=armv6k $< -o $@


$(BUILDID): FORCE tools/gen_build_id.py
	@mkdir -p build
	$(PYTHON) tools/gen_build_id.py --out build/build_id.c
	$(PREFIX)gcc $(CFLAGS) -c build/build_id.c -o $@

FORCE:

# the units' own global constructors run from main, after the exe's start-up code (see platform/src/init.c).
# Rename in every object, like build.sh does: stitch replaces obj/*.o, so a one-shot list goes stale and a new
# object's .init_array would run before plat_run_boot (allocator not ready -> operator new data abort on 3DS).
.initobjs.done: $(wildcard obj/*.o) inputs/init_objs.txt
	@for f in obj/*.o; do \
	  if $(PREFIX)objdump -h $$f 2>/dev/null | grep -q '\.init_array'; then \
	    $(PREFIX)objcopy --rename-section .init_array=fnv_unit_init,alloc,load,data,contents $$f; \
	  fi; \
	done
	touch $@

# data alignment and room for statics with empty stand-in types (see tools/fix_sections.py); once, in place
.fixobjs.done: tools/fix_sections.py
	ls obj/*.o > objs.tmp
	$(PYTHON) tools/fix_sections.py @objs.tmp
	rm -f objs.tmp
	touch $@

objs.txt: $(wildcard obj/*.o) .initobjs.done .fixobjs.done
	ls obj/*.o > $@

tls_own.o: inputs/tls_own.txt tools/gen_tls_stubs.py
	$(PYTHON) tools/gen_tls_stubs.py inputs/tls_own.txt tls_own.s
	$(PREFIX)as -march=armv6k tls_own.s -o $@

# a named trap for every symbol that is still undefined: calling one stops the game with its name in the log.
# The libraries are given too, so that a real function from libc/libctru is never shadowed by a trap.
LIBS = $(shell $(PREFIX)gcc $(ARCH) -print-file-name=libc.a) $(shell $(PREFIX)gcc $(ARCH) -print-file-name=libm.a) \
       $(shell $(PREFIX)gcc $(ARCH) -print-libgcc-file-name) $(CTRU)/lib/libcitro3d.a $(CTRU)/lib/libctru.a \
       $(shell $(PREFIX)gcc $(ARCH) -print-file-name=libsysbase.a) $(shell $(PREFIX)gcc $(ARCH) -print-file-name=3dsx_crt0.o) \
       $(OPENDSP)/lib/libopendsp.a
named_traps.o: data_alias.ld objs.txt fnv_data.o tls_own.o $(IMPOBJ) libfnvplat.a main.o $(BUILDID) $(GAMEOBJ) tools/gen_named_traps.py runtime.ld
	$(PYTHON) tools/gen_named_traps.py --nm $(PREFIX)nm --tls inputs/tls_own.txt --provided inputs/aliases.ld fnv_data.ld data_alias.ld runtime.ld --out named_traps.s \
	    @objs.txt fnv_data.o tls_own.o $(IMPOBJ) libfnvplat.a main.o $(BUILDID) $(GAMEOBJ) $(LIBS)
	$(PREFIX)as -march=armv6k named_traps.s -o $@

fnvload.elf: main.o objs.txt fnv_data.o tls_own.o $(IMPOBJ) named_traps.o libfnvplat.a $(BUILDID) $(GAMEOBJ) tools/verify_boot.py runtime.ld
	$(PREFIX)g++ -specs=3dsx.specs $(ARCH) -Wl,--gc-sections -Wl,--no-warn-mismatch -Wl,--wrap=free -Wl,--wrap=realloc -Wl,--wrap=__fnv_F_00401170 -Wl,--wrap=__fnv_F_008a1760 -Wl,--wrap=__fnv_F_00445a10 -Wl,--wrap=__fnv_F_00410020 -Wl,--wrap=__fnv_F_005f0b00 -Wl,-Map,fnvload.map \
	    main.o $(BUILDID) $(GAMEOBJ) build/shims.o @objs.txt fnv_data.o tls_own.o $(IMPOBJ) named_traps.o libfnvplat.a fnv_data.ld data_alias.ld inputs/aliases.ld runtime.ld \
	    -L$(CTRU)/lib -lcitro3d -lctru $(OPENDSP)/lib/libopendsp.a -lm -o $@
	$(PYTHON) tools/verify_boot.py --nm $(PREFIX)nm --elf $@ --traps named_traps.o

fnvload.3dsx: fnvload.elf
	$(DEVKITPRO)/tools/bin/3dsxtool $< $@

clean:
	rm -rf .fixobjs.done data_defs.local.tsv data_refs.local.tsv defined.txt undef_d.txt have.txt .initobjs.done build libfnvplat.a main.o objs.txt tls_own.s tls_own.o named_traps.s named_traps.o fnvload.elf fnvload.3dsx fnvload.map
.PHONY: all data clean FORCE
