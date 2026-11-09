#pragma once
/* Minimal Win32 types for compiling fnv_decomp units on ARM (our shim). Functions: win32_decls.h. */
#include <stddef.h>
#include <stdint.h>
#include <stdarg.h>
#include <string.h>  /* real windows.h pulls it in through winnt.h */
typedef unsigned long DWORD; typedef int BOOL; typedef unsigned char BYTE; typedef unsigned short WORD;
typedef long LONG; typedef unsigned long ULONG; typedef unsigned int UINT; typedef void *HANDLE; typedef void *LPVOID;
typedef const void *LPCVOID; typedef char CHAR; typedef const char *LPCSTR; typedef char *LPSTR; typedef float FLOAT;
typedef int INT; typedef unsigned __int64 ULONGLONG; typedef __int64 LONGLONG; typedef DWORD *LPDWORD; typedef void VOID;
typedef HANDLE HWND; typedef HANDLE HINSTANCE; typedef HANDLE HMODULE; typedef long HRESULT; typedef uintptr_t UINT_PTR;
typedef intptr_t INT_PTR; typedef uintptr_t ULONG_PTR; typedef intptr_t LONG_PTR; typedef ULONG_PTR DWORD_PTR; typedef LONG_PTR LPARAM; typedef UINT_PTR WPARAM;
typedef union _LARGE_INTEGER { struct { DWORD LowPart; LONG HighPart; }; LONGLONG QuadPart; } LARGE_INTEGER;
/* The shared headers forward-declare this tag as a union; the units that use its members define/expect the
 * SDK layout (two DWORDs, or a 64-bit QuadPart). */
typedef union _ULARGE_INTEGER { struct { DWORD LowPart; DWORD HighPart; }; ULONGLONG QuadPart; } ULARGE_INTEGER;
typedef struct _CRITICAL_SECTION { void *DebugInfo; LONG LockCount, RecursionCount; HANDLE OwningThread, LockSemaphore; ULONG_PTR SpinCount; } CRITICAL_SECTION, *LPCRITICAL_SECTION;
/* The shared headers declare this type only when _WINNT_ is not defined, as the SDK would provide it. */
#define _WINNT_ 1
#define _WINDEF_ 1
typedef struct _RTL_CRITICAL_SECTION { unsigned char Synchronization[0x10]; long LockCount, RecursionCount; void* OwningThread; } _RTL_CRITICAL_SECTION;
typedef struct _RECT { LONG left, top, right, bottom; } RECT; typedef struct _POINT { LONG x, y; } POINT;
typedef struct tagRECT { LONG left, top, right, bottom; } tagRECT;
typedef struct tagMSG { HWND hwnd; UINT message; WPARAM wParam; LPARAM lParam; DWORD time; POINT pt; } MSG;
typedef struct _GUID { unsigned long Data1; unsigned short Data2; unsigned short Data3; unsigned char Data4[8]; } GUID;
typedef GUID CLSID; typedef GUID IID;
typedef const GUID& REFGUID; typedef const GUID& REFCLSID; typedef const GUID& REFIID;
typedef void* HHOOK;
typedef long (__stdcall* HOOKPROC)(int, unsigned int, long);
typedef void* LPSECURITY_ATTRIBUTES;
typedef struct _SECURITY_ATTRIBUTES { DWORD nLength; void* lpSecurityDescriptor; BOOL bInheritHandle; } SECURITY_ATTRIBUTES;
#define TRUE 1
#define FALSE 0
#define WINAPI __stdcall
#define INFINITE 0xFFFFFFFF
typedef void *HLOCAL; typedef void *HGLOBAL; typedef void *HKEY; typedef void *HDC; typedef void *HICON; typedef void *HCURSOR; typedef void *HMENU;
typedef unsigned short ATOM; typedef long LRESULT; typedef unsigned long SIZE_T; typedef void *PVOID; typedef wchar_t WCHAR;
typedef const wchar_t *LPCWSTR; typedef wchar_t *LPWSTR; typedef unsigned char UCHAR; typedef unsigned short USHORT; typedef short SHORT;
typedef unsigned long *PULONG; typedef long *PLONG; typedef BOOL *LPBOOL; typedef BYTE *LPBYTE; typedef LONG *LPLONG; typedef float *PFLOAT;
typedef struct _SYSTEMTIME { WORD wYear, wMonth, wDayOfWeek, wDay, wHour, wMinute, wSecond, wMilliseconds; } SYSTEMTIME, *LPSYSTEMTIME;
typedef struct _FILETIME { DWORD dwLowDateTime, dwHighDateTime; } FILETIME, *LPFILETIME;
typedef struct _WIN32_FIND_DATAA { DWORD dwFileAttributes; FILETIME ftCreationTime, ftLastAccessTime, ftLastWriteTime;
    DWORD nFileSizeHigh, nFileSizeLow, dwReserved0, dwReserved1; CHAR cFileName[260]; CHAR cAlternateFileName[14]; } WIN32_FIND_DATAA, *LPWIN32_FIND_DATAA;
typedef struct _MEMORYSTATUS { DWORD dwLength, dwMemoryLoad; SIZE_T dwTotalPhys, dwAvailPhys, dwTotalPageFile, dwAvailPageFile, dwTotalVirtual, dwAvailVirtual; } MEMORYSTATUS, *LPMEMORYSTATUS;
#pragma pack(push, 2)
typedef struct tagBITMAPFILEHEADER { WORD bfType; DWORD bfSize; WORD bfReserved1, bfReserved2; DWORD bfOffBits; } BITMAPFILEHEADER;
#pragma pack(pop)
typedef struct tagBITMAPINFOHEADER { DWORD biSize; LONG biWidth, biHeight; WORD biPlanes, biBitCount; DWORD biCompression, biSizeImage;
    LONG biXPelsPerMeter, biYPelsPerMeter; DWORD biClrUsed, biClrImportant; } BITMAPINFOHEADER;
#define MAX_PATH 260
#define WAIT_OBJECT_0 0
#define CREATE_SUSPENDED 0x00000004
#define STILL_ACTIVE 0x00000103
#define THREAD_PRIORITY_NORMAL 0
#define THREAD_PRIORITY_ABOVE_NORMAL 1
#define THREAD_PRIORITY_BELOW_NORMAL (-1)
#define THREAD_PRIORITY_HIGHEST 2
#define THREAD_PRIORITY_LOWEST (-2)
#define THREAD_PRIORITY_TIME_CRITICAL 15
#define THREAD_PRIORITY_IDLE (-15)
#define GENERIC_READ 0x80000000
#define GENERIC_WRITE 0x40000000
#define FILE_SHARE_READ 0x00000001
#define FILE_SHARE_WRITE 0x00000002
#define CREATE_NEW 1
#define CREATE_ALWAYS 2
#define OPEN_EXISTING 3
#define OPEN_ALWAYS 4
#define FILE_ATTRIBUTE_NORMAL 0x80
#define FILE_ATTRIBUTE_DIRECTORY 0x10
#define FILE_BEGIN 0
#define FILE_CURRENT 1
#define FILE_END 2
#define MEM_COMMIT 0x1000
#define MEM_RESERVE 0x2000
#define MEM_RELEASE 0x8000
#define PAGE_READWRITE 0x04
#define SUCCEEDED(hr) (((HRESULT)(hr)) >= 0)
#define FAILED(hr) (((HRESULT)(hr)) < 0)
#define S_OK ((HRESULT)0)
#define E_FAIL ((HRESULT)0x80004005L)
#define WAIT_TIMEOUT 258
#define WAIT_FAILED 0xFFFFFFFF
#define WAIT_ABANDONED 0x80
typedef struct tagMOUSEINPUT { LONG dx, dy; DWORD mouseData, dwFlags, time; ULONG_PTR dwExtraInfo; } MOUSEINPUT;
typedef struct tagKEYBDINPUT { WORD wVk, wScan; DWORD dwFlags, time; ULONG_PTR dwExtraInfo; } KEYBDINPUT;
typedef struct tagHARDWAREINPUT { DWORD uMsg; WORD wParamL, wParamH; } HARDWAREINPUT;
typedef struct tagINPUT { DWORD type; union { MOUSEINPUT mi; KEYBDINPUT ki; HARDWAREINPUT hi; }; } INPUT, *LPINPUT;
#define INPUT_MOUSE 0
#define INPUT_KEYBOARD 1
#define MOUSEEVENTF_MOVE 0x0001
#define MOUSEEVENTF_LEFTDOWN 0x0002
#define MOUSEEVENTF_LEFTUP 0x0004
#define MOUSEEVENTF_ABSOLUTE 0x8000
#define INVALID_HANDLE_VALUE ((HANDLE)(LONG_PTR)-1)
#define CALLBACK __stdcall
#define APIENTRY __stdcall
#include "_msvc.h"
#include "win32_decls.h"
#ifndef MB_OK
#define MB_OK 0x0
#define MB_OKCANCEL 0x1
#define MB_YESNO 0x4
#define MB_ICONERROR 0x10
#define MB_ICONWARNING 0x30
#define MB_ICONINFORMATION 0x40
#define MB_SYSTEMMODAL 0x1000
#define MB_TASKMODAL 0x2000
#define MB_SETFOREGROUND 0x10000
#define MB_TOPMOST 0x40000
#endif
