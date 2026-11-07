# host tests of the Win32 layer: make -C test
SRC := ../src/core.c ../src/sync.c ../src/thread.c ../src/timemem.c ../src/file.c ../src/misc.c ../src/msvcrt.c ../src/crt.c ../src/init.c ../src/os_posix.c
CFLAGS := -std=gnu11 -O1 -g -Wall -Wextra -Wno-unused-parameter -fsanitize=address,undefined -fno-omit-frame-pointer -pthread
test_plat: test_plat.c $(SRC) ../src/plat.h ../src/os.h
	$(CC) $(CFLAGS) test_plat.c $(SRC) -lm -o $@
run: test_plat
	./test_plat
.PHONY: run
