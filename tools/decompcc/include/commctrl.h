#pragma once
#include <windows.h>
/* common controls: not used on the 3DS */
typedef void *HIMAGELIST;
typedef struct _TREEITEM *HTREEITEM;
typedef struct tagNMHDR { HWND hwndFrom; UINT_PTR idFrom; unsigned int code; } NMHDR, *LPNMHDR;
typedef struct tagTVITEMA {
    unsigned int mask; HTREEITEM hItem; unsigned int state; unsigned int stateMask; char* pszText; int cchTextMax;
    int iImage; int iSelectedImage; int cChildren; LPARAM lParam;
} TVITEMA, *LPTVITEMA;
typedef struct tagTVITEMEXA {
    unsigned int mask; HTREEITEM hItem; unsigned int state; unsigned int stateMask; char* pszText; int cchTextMax;
    int iImage; int iSelectedImage; int cChildren; LPARAM lParam; int iIntegral;
} TVITEMEXA, *LPTVITEMEXA;
typedef struct tagNMTREEVIEWA { NMHDR hdr; unsigned int action; TVITEMA itemOld; TVITEMA itemNew; POINT ptDrag; } NMTREEVIEWA, *LPNMTREEVIEWA;
#pragma pack(push, 1)
typedef struct tagTVKEYDOWN { NMHDR hdr; unsigned short wVKey; unsigned int flags; } NMTVKEYDOWN, *LPNMTVKEYDOWN;
#pragma pack(pop)
#define TVIF_TEXT 0x1
#define TVIF_IMAGE 0x2
#define TVIF_PARAM 0x4
#define TVIF_STATE 0x8
#define TVIF_HANDLE 0x10
#define TVIF_SELECTEDIMAGE 0x20
#define TVIF_CHILDREN 0x40
