/* plat.h: internals shared by the Win32 layer. */
#ifndef FNVPLAT_PLAT_H
#define FNVPLAT_PLAT_H

#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include "os.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Win32 types the layer uses (32-bit layout, as the game sees them) */
typedef uint32_t DWORD;
typedef int32_t  BOOL;
typedef void*    HANDLE;
#define INVALID_HANDLE_VALUE ((HANDLE)(intptr_t)-1)
#define WAIT_OBJECT_0   0u
#define WAIT_TIMEOUT    0x102u
#define WAIT_FAILED     0xFFFFFFFFu
#define INFINITE        0xFFFFFFFFu

/* Win32 error codes */
#define ERROR_SUCCESS            0
#define ERROR_FILE_NOT_FOUND     2
#define ERROR_PATH_NOT_FOUND     3
#define ERROR_ACCESS_DENIED      5
#define ERROR_INVALID_HANDLE     6
#define ERROR_NOT_ENOUGH_MEMORY  8
#define ERROR_NO_MORE_FILES      18
#define ERROR_HANDLE_EOF         38
#define ERROR_NOT_SUPPORTED      50
#define ERROR_FILE_EXISTS        80
#define ERROR_INVALID_PARAMETER  87
#define ERROR_CALL_NOT_IMPLEMENTED 120
#define ERROR_MOD_NOT_FOUND      126
#define ERROR_PROC_NOT_FOUND     127
#define ERROR_ALREADY_EXISTS     183
#define ERROR_INVALID_ADDRESS    487

/* log.c */
void plat_log(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
void plat_vlog(const char* fmt, va_list ap);
void plat_fatal(const char* fmt, ...) __attribute__((format(printf, 1, 2), noreturn));
/* once per call site: a Win32 function we only pretend to implement */
#define PLAT_STUB_ONCE(name) do { static int s_once; if (!s_once) { s_once = 1; plat_log("stub: %s\n", name); } } while (0)

/* thread.c */
void plat_set_error(DWORD e);
DWORD plat_get_error(void);
uint32_t plat_thread_id(void);

/* handle.c: every kernel object handle points to one of these */
enum { H_FILE = 0x46494c45, H_EVENT = 0x45564e54, H_SEM = 0x53454d41, H_THREAD = 0x54485244, H_FIND = 0x46494e44 };
typedef struct plat_obj plat_obj;
struct plat_obj {
    uint32_t kind;
    volatile int32_t refs;
    void (*destroy)(plat_obj*);
};
plat_obj* plat_obj_new(uint32_t kind, size_t size, void (*destroy)(plat_obj*));
plat_obj* plat_obj_get(HANDLE h, uint32_t kind);   /* NULL + ERROR_INVALID_HANDLE if not this kind; kind 0 = any */
void plat_obj_ref(plat_obj*);
void plat_obj_unref(plat_obj*);

/* sync.c: the one lock and condition behind all waitable objects */
extern os_lock g_wait_lock;
extern os_cond g_wait_cond;
void plat_sync_init(void);
int  plat_signaled_locked(plat_obj*);   /* with g_wait_lock held */
void plat_consume_locked(plat_obj*);    /* auto-reset events, semaphores */

/* path.c: a game path ("Data\\Meshes\\x.nif", "C:\\...\\Data\\x") -> a host path under the game root */
int plat_map_path(const char* in, char* out, size_t outsz);
int plat_wildcard(const char* pattern, const char* name);  /* * and ?, case-insensitive */

int plat_run_static_init(int first, int last);   /* init.c: the exe's static constructors; last < 0 = to the end */
int plat_run_c_init(void);   /* init.c: the CRT's int(void) initializer table */
void plat_run_boot(void);   /* init.c: InitHolder etc.: what the exe's start-up code does outside the tables */
int plat_run_unit_ctors(int first, int last);   /* init.c: the units' own global constructors (moved out of .init_array) */
uintptr_t plat_missing(const char* name);
void plat_set_strict_missing(int on);
void plat_init(void);   /* once, before game code: called by a constructor in init.c */

#ifdef __cplusplus
}
#endif
#endif
