# fnvplat on the 3DS (devkitARM + libctru):
#   make            -> libfnvplat.a      (the Win32 layer, for the game build)
#   make plattest   -> plattest.3dsx     (the layer's tests on the console; writes sdmc:/3ds/plattest.txt)
DEVKITPRO ?= /opt/devkitpro
DEVKITARM ?= $(DEVKITPRO)/devkitARM
CTRU      := $(DEVKITPRO)/libctru
PREFIX    := $(DEVKITARM)/bin/arm-none-eabi-
ARCH      := -march=armv6k -mtune=mpcore -mfpu=vfp -mfloat-abi=hard -mtp=soft
CFLAGS    := $(ARCH) -std=gnu11 -O2 -g -ffunction-sections -fdata-sections -Wall -Wno-unused-parameter -D__3DS__ -I$(CTRU)/include
SRC       := core sync thread timemem file misc msvcrt crt init shims os_3ds
OBJ       := $(SRC:%=build/%.o)

all: libfnvplat.a

build/%.o: ../src/%.c ../src/plat.h ../src/os.h
	@mkdir -p build
	$(PREFIX)gcc $(CFLAGS) -c $< -o $@

libfnvplat.a: $(OBJ)
	rm -f $@
	$(PREFIX)ar rcs $@ $^
	@# __thread must be native TLS (libctru's __aeabi_read_tp), never emulated
	@if $(PREFIX)nm $@ | grep -q __emutls; then echo "error: this compiler emulates TLS"; exit 1; fi

build/test_plat.o: ../test/test_plat.c ../src/plat.h
	@mkdir -p build
	$(PREFIX)gcc $(CFLAGS) -c $< -o $@

plattest.elf: build/test_plat.o libfnvplat.a
	$(PREFIX)gcc -specs=3dsx.specs $(ARCH) -Wl,--gc-sections -Wl,-Map,plattest.map $^ -L$(CTRU)/lib -lctru -lm -o $@

plattest.3dsx: plattest.elf
	$(DEVKITPRO)/tools/bin/3dsxtool $< $@

plattest: plattest.3dsx

clean:
	rm -rf build libfnvplat.a plattest.elf plattest.3dsx plattest.map
.PHONY: all plattest clean
