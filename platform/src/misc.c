/* misc.c: modules, registry, process, debugger, message boxes, system information. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "plat.h"

/* ---------------- modules: there are no DLLs ---------------- */
#define FAKE_MODULE ((void*)0x00400000)   /* the exe's image base */

void* GetModuleHandleA(const char* name)
{
    if (!name) return FAKE_MODULE;
    plat_log("GetModuleHandleA(%s): no such module\n", name);
    plat_set_error(ERROR_MOD_NOT_FOUND);
    return NULL;
}
void* LoadLibraryA(const char* name)
{
    plat_log("LoadLibraryA(%s): DLLs are not supported\n", name ? name : "(null)");
    plat_set_error(ERROR_MOD_NOT_FOUND);
    return NULL;
}
BOOL FreeLibrary(void* m) { (void)m; return 1; }
void* GetProcAddress(void* m, const char* name)
{
    (void)m;
    if ((uintptr_t)name < 0x10000) plat_log("GetProcAddress(#%u): not found\n", (unsigned)(uintptr_t)name);
    else plat_log("GetProcAddress(%s): not found\n", name);
    plat_set_error(ERROR_PROC_NOT_FOUND);
    return NULL;
}

/* ---------------- registry: empty (the game falls back to its own folder) ---------------- */
int32_t RegOpenKeyExA(void* key, const char* sub, DWORD opt, DWORD sam, void** out)
{
    (void)key; (void)opt; (void)sam;
    plat_log("RegOpenKeyExA(%s): not found\n", sub ? sub : "(null)");
    if (out) *out = NULL;
    return ERROR_FILE_NOT_FOUND;
}
int32_t RegCreateKeyExA(void* key, const char* sub, DWORD r, char* cls, DWORD opt, DWORD sam, void* sa, void** out, DWORD* disp)
{
    (void)key; (void)sub; (void)r; (void)cls; (void)opt; (void)sam; (void)sa; (void)disp;
    if (out) *out = NULL;
    return ERROR_ACCESS_DENIED;
}
int32_t RegQueryValueExA(void* key, const char* name, DWORD* r, DWORD* type, void* data, DWORD* size)
{
    (void)key; (void)name; (void)r; (void)type; (void)data; (void)size;
    return ERROR_FILE_NOT_FOUND;
}
int32_t RegSetValueExA(void* key, const char* name, DWORD r, DWORD type, const void* data, DWORD size)
{
    (void)key; (void)name; (void)r; (void)type; (void)data; (void)size;
    return ERROR_ACCESS_DENIED;
}
int32_t RegCloseKey(void* key) { (void)key; return 0; }

/* ---------------- process and debugger ---------------- */
void ExitProcess(unsigned int code) { plat_log("ExitProcess(%u)\n", code); exit((int)code); }
BOOL TerminateProcess(HANDLE h, unsigned int code) { (void)h; ExitProcess(code); return 1; }
BOOL IsDebuggerPresent(void) { return 0; }
void DebugBreak(void) { plat_fatal("DebugBreak"); }
void OutputDebugStringA(const char* s) { plat_log("%s", s ? s : ""); }
BOOL IsBadCodePtr(void* p) { return p == NULL; }
BOOL IsBadReadPtr(const void* p, size_t n) { (void)n; return p == NULL; }
BOOL IsBadWritePtr(void* p, size_t n) { (void)n; return p == NULL; }

int MessageBoxA(void* wnd, const char* text, const char* caption, unsigned int type)
{
    (void)wnd; (void)type;
    plat_log("MessageBox [%s]: %s\n", caption ? caption : "", text ? text : "");
    return 1;   /* IDOK */
}

DWORD FormatMessageA(DWORD flags, const void* src, DWORD id, DWORD lang, char* buf, DWORD size, va_list* args)
{
    (void)src; (void)lang; (void)args;
    char msg[64];
    snprintf(msg, sizeof msg, "Win32 error %u\r\n", (unsigned)id);
    size_t l = strlen(msg);
    if (flags & 0x100)   /* FORMAT_MESSAGE_ALLOCATE_BUFFER: buf is a char** (freed with LocalFree) */
    {
        char* p = (char*)malloc(l + 1);
        if (!p) return 0;
        memcpy(p, msg, l + 1);
        *(char**)buf = p;
        return (DWORD)l;
    }
    if (size <= l) return 0;
    memcpy(buf, msg, l + 1);
    return (DWORD)l;
}

BOOL GetComputerNameA(char* buf, DWORD* size)
{
    const char* n = "NEW3DS";
    DWORD l = (DWORD)strlen(n);
    if (*size <= l) { *size = l + 1; plat_set_error(111); return 0; }
    memcpy(buf, n, l + 1);
    *size = l;
    return 1;
}

int GetSystemMetrics(int i)
{
    switch (i)
    {
    case 0: return 400;   /* SM_CXSCREEN: top screen */
    case 1: return 240;   /* SM_CYSCREEN */
    default: return 0;
    }
}
unsigned int GetDoubleClickTime(void) { return 500; }

/* ---------------- COM: nothing is registered ---------------- */
int32_t CoInitialize(void* r) { (void)r; return 0; }
int32_t CoInitializeEx(void* r, DWORD f) { (void)r; (void)f; return 0; }
void CoUninitialize(void) {}
void CoFreeUnusedLibraries(void) {}
int32_t CoCreateInstance(const void* clsid, void* outer, DWORD ctx, const void* iid, void** out)
{
    (void)clsid; (void)outer; (void)ctx; (void)iid;
    PLAT_STUB_ONCE("CoCreateInstance (REGDB_E_CLASSNOTREG)");
    if (out) *out = NULL;
    return (int32_t)0x80040154;
}
int32_t CoCreateGuid(uint32_t* g)
{
    static uint32_t n;
    uint64_t t = os_ticks();
    g[0] = (uint32_t)t;
    g[1] = (uint32_t)(t >> 32);
    g[2] = os_thread_id();
    g[3] = ++n;
    return 0;
}

/* ---------------- strings ---------------- */
char* lstrcpyA(char* d, const char* s) { return strcpy(d, s); }
char* lstrcpy(char* d, const char* s) { return strcpy(d, s); }
char* lstrcatA(char* d, const char* s) { return strcat(d, s); }
int lstrlenA(const char* s) { return s ? (int)strlen(s) : 0; }
