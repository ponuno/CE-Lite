#pragma once
/* Minimal COM base header for the decompilation's renderer/audio units. */
#include "windows.h"

#ifndef FNV_IUNKNOWN_DEFINED
#define FNV_IUNKNOWN_DEFINED
struct IUnknown
{
    virtual HRESULT __stdcall QueryInterface(const IID& riid, void** ppvObject);
    virtual ULONG __stdcall AddRef();
    virtual ULONG __stdcall Release();
};
#endif
