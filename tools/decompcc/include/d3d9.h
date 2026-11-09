#pragma once
/* Direct3D 9 for compiling the decompilation's renderer units (replaced by citro3d on the 3DS: these are never
   called). Interfaces are declared with variadic methods so every call compiles; the method order follows d3d9.h,
   so the vtable layout matches the real interfaces (MSVC ABI). */
#include "windows.h"
#include "_D3DFORMAT.h"   /* the decompilation uses the tag name (_D3DFORMAT) as well as the typedef */
typedef DWORD D3DFORMAT; typedef DWORD D3DCOLOR; typedef DWORD D3DPOOL; typedef DWORD D3DRESOURCETYPE; typedef DWORD D3DMULTISAMPLE_TYPE;
typedef DWORD D3DRENDERSTATETYPE; typedef DWORD D3DTRANSFORMSTATETYPE; typedef DWORD D3DPRIMITIVETYPE; typedef DWORD D3DDEVTYPE;
typedef struct _D3DMATRIX {
    union {
        float m[4][4];
        struct { float _11, _12, _13, _14, _21, _22, _23, _24, _31, _32, _33, _34, _41, _42, _43, _44; };
    };
} D3DMATRIX;
typedef struct _D3DDISPLAYMODE { UINT Width, Height, RefreshRate; D3DFORMAT Format; } D3DDISPLAYMODE;
typedef struct _D3DLOCKED_RECT { INT Pitch; void* pBits; } D3DLOCKED_RECT;
typedef struct _D3DSURFACE_DESC { D3DFORMAT Format; D3DRESOURCETYPE Type; DWORD Usage; D3DPOOL Pool; D3DMULTISAMPLE_TYPE MultiSampleType;
    DWORD MultiSampleQuality; UINT Width, Height; } D3DSURFACE_DESC;
typedef struct _D3DVSHADERCAPS2_0 { DWORD Caps; INT DynamicFlowControlDepth, NumTemps, StaticFlowControlDepth; } D3DVSHADERCAPS2_0;
typedef struct _D3DPSHADERCAPS2_0 { DWORD Caps; INT DynamicFlowControlDepth, NumTemps, StaticFlowControlDepth, NumInstructionSlots; } D3DPSHADERCAPS2_0;
typedef struct _D3DCAPS9 {
    D3DDEVTYPE DeviceType; UINT AdapterOrdinal; DWORD Caps, Caps2, Caps3, PresentationIntervals, CursorCaps, DevCaps, PrimitiveMiscCaps,
    RasterCaps, ZCmpCaps, SrcBlendCaps, DestBlendCaps, AlphaCmpCaps, ShadeCaps, TextureCaps, TextureFilterCaps, CubeTextureFilterCaps,
    VolumeTextureFilterCaps, TextureAddressCaps, VolumeTextureAddressCaps, LineCaps, MaxTextureWidth, MaxTextureHeight, MaxVolumeExtent,
    MaxTextureRepeat, MaxTextureAspectRatio, MaxAnisotropy; float MaxVertexW, GuardBandLeft, GuardBandTop, GuardBandRight, GuardBandBottom,
    ExtentsAdjust; DWORD StencilCaps, FVFCaps, TextureOpCaps, MaxTextureBlendStages, MaxSimultaneousTextures, VertexProcessingCaps,
    MaxActiveLights, MaxUserClipPlanes, MaxVertexBlendMatrices, MaxVertexBlendMatrixIndex; float MaxPointSize; DWORD MaxPrimitiveCount,
    MaxVertexIndex, MaxStreams, MaxStreamStride, VertexShaderVersion, MaxVertexShaderConst, PixelShaderVersion; float PixelShader1xMaxValue;
    DWORD DevCaps2; float MaxNpatchTessellationLevel; DWORD Reserved5; UINT MasterAdapterOrdinal, AdapterOrdinalInGroup, NumberOfAdaptersInGroup;
    DWORD DeclTypes, NumSimultaneousRTs, StretchRectFilterCaps; D3DVSHADERCAPS2_0 VS20Caps; D3DPSHADERCAPS2_0 PS20Caps;
    DWORD VertexTextureFilterCaps, MaxVShaderInstructionsExecuted, MaxPShaderInstructionsExecuted, MaxVertexShader30InstructionSlots,
    MaxPixelShader30InstructionSlots; } D3DCAPS9;
typedef struct _D3DVIEWPORT9 { DWORD X, Y, Width, Height; float MinZ, MaxZ; } D3DVIEWPORT9;
enum { D3DPOOL_DEFAULT = 0, D3DPOOL_MANAGED = 1, D3DPOOL_SYSTEMMEM = 2, D3DPOOL_SCRATCH = 3 };
enum { D3DUSAGE_RENDERTARGET = 1, D3DUSAGE_DEPTHSTENCIL = 2, D3DUSAGE_DYNAMIC = 0x200, D3DUSAGE_WRITEONLY = 8 };
enum { D3DLOCK_READONLY = 0x10, D3DLOCK_DISCARD = 0x2000, D3DLOCK_NOOVERWRITE = 0x1000, D3DLOCK_NOSYSLOCK = 0x800 };
enum { D3DRS_ZENABLE = 7, D3DRS_FILLMODE = 8, D3DRS_ZWRITEENABLE = 14, D3DRS_ALPHATESTENABLE = 15, D3DRS_SRCBLEND = 19,
       D3DRS_DESTBLEND = 20, D3DRS_CULLMODE = 22, D3DRS_ZFUNC = 23, D3DRS_ALPHAREF = 24, D3DRS_ALPHAFUNC = 25,
       D3DRS_ALPHABLENDENABLE = 27, D3DRS_FOGENABLE = 28, D3DRS_STENCILENABLE = 52, D3DRS_COLORWRITEENABLE = 168 };
#define D3D_OK 0
#define D3DERR_INVALIDCALL ((HRESULT)0x8876086CL)
#define _FNV_D3DM(n) virtual HRESULT __stdcall n(...)
#ifndef FNV_IUNKNOWN_DEFINED
#define FNV_IUNKNOWN_DEFINED
struct IUnknown { virtual HRESULT __stdcall QueryInterface(...); virtual ULONG __stdcall AddRef(); virtual ULONG __stdcall Release(); };
#endif
struct IDirect3DResource9 : IUnknown { _FNV_D3DM(GetDevice); _FNV_D3DM(SetPrivateData); _FNV_D3DM(GetPrivateData); _FNV_D3DM(FreePrivateData);
    virtual DWORD __stdcall SetPriority(...); virtual DWORD __stdcall GetPriority(); virtual void __stdcall PreLoad(); virtual D3DRESOURCETYPE __stdcall GetType(); };
struct IDirect3DBaseTexture9 : IDirect3DResource9 { virtual DWORD __stdcall SetLOD(...); virtual DWORD __stdcall GetLOD(); virtual DWORD __stdcall GetLevelCount();
    _FNV_D3DM(SetAutoGenFilterType); virtual DWORD __stdcall GetAutoGenFilterType(); virtual void __stdcall GenerateMipSubLevels(); };
struct IDirect3DTexture9 : IDirect3DBaseTexture9 { _FNV_D3DM(GetLevelDesc); _FNV_D3DM(GetSurfaceLevel); _FNV_D3DM(LockRect); _FNV_D3DM(UnlockRect); _FNV_D3DM(AddDirtyRect); };
struct IDirect3DCubeTexture9 : IDirect3DBaseTexture9 { _FNV_D3DM(GetLevelDesc); _FNV_D3DM(GetCubeMapSurface); _FNV_D3DM(LockRect); _FNV_D3DM(UnlockRect); _FNV_D3DM(AddDirtyRect); };
struct IDirect3DVolumeTexture9 : IDirect3DBaseTexture9 { _FNV_D3DM(GetLevelDesc); _FNV_D3DM(GetVolumeLevel); _FNV_D3DM(LockBox); _FNV_D3DM(UnlockBox); _FNV_D3DM(AddDirtyBox); };
struct IDirect3DSurface9 : IDirect3DResource9 { _FNV_D3DM(GetContainer); _FNV_D3DM(GetDesc); _FNV_D3DM(LockRect); _FNV_D3DM(UnlockRect); _FNV_D3DM(GetDC); _FNV_D3DM(ReleaseDC); };
struct IDirect3DVertexBuffer9 : IDirect3DResource9 { _FNV_D3DM(Lock); _FNV_D3DM(Unlock); _FNV_D3DM(GetDesc); };
struct IDirect3DIndexBuffer9 : IDirect3DResource9 { _FNV_D3DM(Lock); _FNV_D3DM(Unlock); _FNV_D3DM(GetDesc); };
struct IDirect3DVertexShader9 : IUnknown { _FNV_D3DM(GetDevice); _FNV_D3DM(GetFunction); };
struct IDirect3DPixelShader9 : IUnknown { _FNV_D3DM(GetDevice); _FNV_D3DM(GetFunction); };
struct IDirect3DVertexDeclaration9 : IUnknown { _FNV_D3DM(GetDevice); _FNV_D3DM(GetDeclaration); };
struct IDirect3DQuery9 : IUnknown { _FNV_D3DM(GetDevice); virtual DWORD __stdcall GetType(); virtual DWORD __stdcall GetDataSize(); _FNV_D3DM(Issue); _FNV_D3DM(GetData); };
struct IDirect3DSwapChain9 : IUnknown { _FNV_D3DM(Present); _FNV_D3DM(GetFrontBufferData); _FNV_D3DM(GetBackBuffer); _FNV_D3DM(GetRasterStatus);
    _FNV_D3DM(GetDisplayMode); _FNV_D3DM(GetDevice); _FNV_D3DM(GetPresentParameters); };
struct IDirect3D9 : IUnknown { _FNV_D3DM(RegisterSoftwareDevice); virtual UINT __stdcall GetAdapterCount(); _FNV_D3DM(GetAdapterIdentifier);
    virtual UINT __stdcall GetAdapterModeCount(...); _FNV_D3DM(EnumAdapterModes); _FNV_D3DM(GetAdapterDisplayMode); _FNV_D3DM(CheckDeviceType);
    _FNV_D3DM(CheckDeviceFormat); _FNV_D3DM(CheckDeviceMultiSampleType); _FNV_D3DM(CheckDepthStencilMatch); _FNV_D3DM(CheckDeviceFormatConversion);
    _FNV_D3DM(GetDeviceCaps); virtual void* __stdcall GetAdapterMonitor(...); _FNV_D3DM(CreateDevice); };
struct IDirect3DDevice9 : IUnknown {
    _FNV_D3DM(TestCooperativeLevel); virtual UINT __stdcall GetAvailableTextureMem(); _FNV_D3DM(EvictManagedResources); _FNV_D3DM(GetDirect3D);
    _FNV_D3DM(GetDeviceCaps); _FNV_D3DM(GetDisplayMode); _FNV_D3DM(GetCreationParameters); _FNV_D3DM(SetCursorProperties);
    virtual void __stdcall SetCursorPosition(...); virtual BOOL __stdcall ShowCursor(...); _FNV_D3DM(CreateAdditionalSwapChain); _FNV_D3DM(GetSwapChain);
    virtual UINT __stdcall GetNumberOfSwapChains(); _FNV_D3DM(Reset); _FNV_D3DM(Present); _FNV_D3DM(GetBackBuffer); _FNV_D3DM(GetRasterStatus);
    _FNV_D3DM(SetDialogBoxMode); virtual void __stdcall SetGammaRamp(...); virtual void __stdcall GetGammaRamp(...); _FNV_D3DM(CreateTexture);
    _FNV_D3DM(CreateVolumeTexture); _FNV_D3DM(CreateCubeTexture); _FNV_D3DM(CreateVertexBuffer); _FNV_D3DM(CreateIndexBuffer);
    _FNV_D3DM(CreateRenderTarget); _FNV_D3DM(CreateDepthStencilSurface); _FNV_D3DM(UpdateSurface); _FNV_D3DM(UpdateTexture);
    _FNV_D3DM(GetRenderTargetData); _FNV_D3DM(GetFrontBufferData); _FNV_D3DM(StretchRect); _FNV_D3DM(ColorFill); _FNV_D3DM(CreateOffscreenPlainSurface);
    _FNV_D3DM(SetRenderTarget); _FNV_D3DM(GetRenderTarget); _FNV_D3DM(SetDepthStencilSurface); _FNV_D3DM(GetDepthStencilSurface);
    _FNV_D3DM(BeginScene); _FNV_D3DM(EndScene); _FNV_D3DM(Clear); _FNV_D3DM(SetTransform); _FNV_D3DM(GetTransform); _FNV_D3DM(MultiplyTransform);
    _FNV_D3DM(SetViewport); _FNV_D3DM(GetViewport); _FNV_D3DM(SetMaterial); _FNV_D3DM(GetMaterial); _FNV_D3DM(SetLight); _FNV_D3DM(GetLight);
    _FNV_D3DM(LightEnable); _FNV_D3DM(GetLightEnable); _FNV_D3DM(SetClipPlane); _FNV_D3DM(GetClipPlane); _FNV_D3DM(SetRenderState);
    _FNV_D3DM(GetRenderState); _FNV_D3DM(CreateStateBlock); _FNV_D3DM(BeginStateBlock); _FNV_D3DM(EndStateBlock); _FNV_D3DM(SetClipStatus);
    _FNV_D3DM(GetClipStatus); _FNV_D3DM(GetTexture); _FNV_D3DM(SetTexture); _FNV_D3DM(GetTextureStageState); _FNV_D3DM(SetTextureStageState);
    _FNV_D3DM(GetSamplerState); _FNV_D3DM(SetSamplerState); _FNV_D3DM(ValidateDevice); _FNV_D3DM(SetPaletteEntries); _FNV_D3DM(GetPaletteEntries);
    _FNV_D3DM(SetCurrentTexturePalette); _FNV_D3DM(GetCurrentTexturePalette); _FNV_D3DM(SetScissorRect); _FNV_D3DM(GetScissorRect);
    _FNV_D3DM(SetSoftwareVertexProcessing); virtual BOOL __stdcall GetSoftwareVertexProcessing(); _FNV_D3DM(SetNPatchMode); virtual float __stdcall GetNPatchMode();
    _FNV_D3DM(DrawPrimitive); _FNV_D3DM(DrawIndexedPrimitive); _FNV_D3DM(DrawPrimitiveUP); _FNV_D3DM(DrawIndexedPrimitiveUP); _FNV_D3DM(ProcessVertices);
    _FNV_D3DM(CreateVertexDeclaration); _FNV_D3DM(SetVertexDeclaration); _FNV_D3DM(GetVertexDeclaration); _FNV_D3DM(SetFVF); _FNV_D3DM(GetFVF);
    _FNV_D3DM(CreateVertexShader); _FNV_D3DM(SetVertexShader); _FNV_D3DM(GetVertexShader); _FNV_D3DM(SetVertexShaderConstantF);
    _FNV_D3DM(GetVertexShaderConstantF); _FNV_D3DM(SetVertexShaderConstantI); _FNV_D3DM(GetVertexShaderConstantI); _FNV_D3DM(SetVertexShaderConstantB);
    _FNV_D3DM(GetVertexShaderConstantB); _FNV_D3DM(SetStreamSource); _FNV_D3DM(GetStreamSource); _FNV_D3DM(SetStreamSourceFreq);
    _FNV_D3DM(GetStreamSourceFreq); _FNV_D3DM(SetIndices); _FNV_D3DM(GetIndices); _FNV_D3DM(CreatePixelShader); _FNV_D3DM(SetPixelShader);
    _FNV_D3DM(GetPixelShader); _FNV_D3DM(SetPixelShaderConstantF); _FNV_D3DM(GetPixelShaderConstantF); _FNV_D3DM(SetPixelShaderConstantI);
    _FNV_D3DM(GetPixelShaderConstantI); _FNV_D3DM(SetPixelShaderConstantB); _FNV_D3DM(GetPixelShaderConstantB); _FNV_D3DM(DrawRectPatch);
    _FNV_D3DM(DrawTriPatch); _FNV_D3DM(DeletePatch); _FNV_D3DM(CreateQuery); };
typedef IDirect3DDevice9* LPDIRECT3DDEVICE9; typedef IDirect3DTexture9* LPDIRECT3DTEXTURE9; typedef IDirect3DSurface9* LPDIRECT3DSURFACE9;
#undef _FNV_D3DM
