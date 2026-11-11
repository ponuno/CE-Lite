# UI assets: original New Vegas artwork

Status: implemented 2026-11-11.

The HUD and Pip-Boy no longer use the procedural 3x5 font or hand-drawn
rectangles for their primary chrome.  Both screens consume atlases converted
from the retail game:

| Screen | Face | Source |
|---|---|---|
| Top HUD | Monofonto Large | `Textures\Fonts\Monofonto_Large.fnt` |
| Lower Pip-Boy | Fixedsys | `Textures\Fonts\Fixedsys_Comp_uniform_width.fnt` |
| HUD sprites | crosshair, compass, target brackets, markers, Vault Boy | `Textures\Interface\Hud` and `Message Icons` |
| Pip-Boy icons | HP/AP/RAD/CND, SPECIAL, item categories | `PipboyImages_Small` |

The original HUD is an amber monochrome overlay, while the Pip-Boy is a green
CRT screen.  The atlases are 8-bit alpha masks, tinted at draw time, so a
palette change (green / amber / blue Pip-Boy) also works for the HUD.

## 1. Generator

`tools/ui/build_ui_assets.py` reads `Fallout - Textures2.bsa` directly through
`tools/assets/bsa.py` and `tools/assets/dds.py`.

```bat
py -3.13 tools/ui/build_ui_assets.py ^
   --game "D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru"

py -3.13 tools/ui/build_ui_assets.py --game ... --check
```

Outputs (committed, because a normal build must not require the retail game):

```text
platform/fnvload/ui_font_data.c    two 128x128 alpha atlases + glyph tables
platform/fnvload/ui_icon_data.c    256x256 icon atlas + compass strip
platform/fnvload/ui/font_monofonto.t3x
platform/fnvload/ui/font_fixedsys.t3x
platform/fnvload/ui/icons.t3x
platform/fnvload/ui/compass.t3x
```

The `.t3x` blobs are embedded with `bin2s` (see the Makefile) and imported by
`ui_textures.c`; this is the only supported path for PICA200 tiling and
swizzling.  The raw C atlases are used by the software lower-screen
rasteriser, which cannot sample GPU textures.

## 2. Font records

Gamebryo `.fnt` v1 has a 0x118-byte header and 256 records of 56 bytes:

```text
float width;                 // +0  hitbox width
float kerning_left;          // +4
float kerning_right;         // +8
float ascent;                // +12
float u1;                    // +16 unused
float top_left_u, top_left_v;        // +20
float top_right_u, top_right_v;      // +28
float bottom_left_u, bottom_left_v;  // +36
float bottom_right_u, bottom_right_v;// +44
float advance;               // +52
```

The converter keeps the UV rectangle, rounds the advance to the half-size
atlas and adds one pixel of tracking so the tightly packed vanilla glyphs do
not overlap after downscaling.  Vertical placement is derived from the atlas
rectangle; `gjpqy,;()[]{}` get a descender allowance.

## 3. Runtime layout

The font atlas is pre-scaled 0.5x:

- Monofonto: about 12 px caps, 16 px line height (top screen).
- Fixedsys: about 10 px caps, 12 px line height (lower screen).

`top_ui_text.c` draws one textured quad per glyph into the existing F3M UI
batch.  `pipboy_text.c` blits the same alpha bytes into the BGR8 framebuffer.

## 4. Preview tools

The host build can render both screens to PPM without a 3DS or emulator:

```bash
cc -DPIPBOY_HOST -DTOP_UI_PREVIEW -Iplatform/fnvload \
   tools/ui/preview_top.c ... -o preview_top
./preview_top hud.ppm

cc -DPIPBOY_HOST -Iplatform/fnvload \
   tools/ui/preview_pipboy.c ... -o preview_pipboy
./preview_pipboy pipboy.ppm 0
```

These are development aids; they are not linked into `fnvload.3dsx`.
