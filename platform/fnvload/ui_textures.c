/* Upload the generated UI atlases (tools/ui/build_ui_assets.py) to the GPU.
 *
 * The .t3x blobs are embedded by bin2s so the HUD works even when the user
 * has not copied an extra ui/ directory to the SD card.  tex3ds has already
 * tiled and swizzled the pixels; loading the raw atlas with C3D_TexUpload
 * would show garbage because PICA200 expects Morton order.
 */
#include <3ds.h>

#include "ui_textures.h"
#include "render_f3m.h"
#include "plat.h"

/* bin2s names the symbols after the input file, so ui/font_monofonto.t3x
 * becomes font_monofonto_t3x.  Deriving the length from the _end symbol keeps
 * a typo here from linking: a misspelled name resolves to a named-trap stub
 * and the size collapses to zero instead of silently importing garbage. */
extern const u8 font_monofonto_t3x[], font_monofonto_t3x_end[];
extern const u8 font_fixedsys_t3x[], font_fixedsys_t3x_end[];
extern const u8 icons_t3x[], icons_t3x_end[];
extern const u8 compass_t3x[], compass_t3x_end[];

#define ATLAS_SIZE(name) ((u32)(name##_end - name))

typedef struct
{
    C3D_Tex tex;
    Tex3DS_Texture t3x;
    Tex3DS_SubTexture sub;
    bool ok;
} UiTexture;

static UiTexture s_font_mono;
static UiTexture s_font_fixed;
static UiTexture s_icons;
static UiTexture s_compass;

static bool upload(UiTexture* dst, const u8* data, u32 size, bool vram)
{
    const Tex3DS_SubTexture* sub;
    dst->t3x = Tex3DS_TextureImport(data, size, &dst->tex, NULL, vram);
    if (!dst->t3x && vram)
    {
        /* VRAM can be tight while the world streams. */
        dst->t3x = Tex3DS_TextureImport(data, size, &dst->tex, NULL, false);
    }
    if (!dst->t3x)
    {
        plat_log("ui: atlas import failed (%u bytes, vram=%d)\n",
                 (unsigned)size, (int)vram);
        return false;
    }
    sub = Tex3DS_GetSubTexture(dst->t3x, 0);
    if (!sub)
        return false;
    dst->sub = *sub;
    C3D_TexSetFilter(&dst->tex, GPU_NEAREST, GPU_NEAREST);
    C3D_TexSetWrap(&dst->tex, GPU_CLAMP_TO_EDGE, GPU_CLAMP_TO_EDGE);
    dst->ok = true;
    plat_log("ui: atlas %ux%u fmt %d sub %.3f,%.3f..%.3f,%.3f vram=%d\n",
             (unsigned)dst->tex.width, (unsigned)dst->tex.height,
             (int)dst->tex.fmt, dst->sub.left, dst->sub.top,
             dst->sub.right, dst->sub.bottom, (int)vram);
    return true;
}

bool ui_textures_init(void)
{
    bool ok = true;
    ok = upload(&s_font_mono, font_monofonto_t3x,
                ATLAS_SIZE(font_monofonto_t3x), true) && ok;
    ok = upload(&s_font_fixed, font_fixedsys_t3x,
                ATLAS_SIZE(font_fixedsys_t3x), true) && ok;
    ok = upload(&s_icons, icons_t3x, ATLAS_SIZE(icons_t3x), true) && ok;
    ok = upload(&s_compass, compass_t3x, ATLAS_SIZE(compass_t3x), true) && ok;
    return ok;
}

void ui_textures_shutdown(void)
{
    UiTexture* all[] = { &s_font_mono, &s_font_fixed, &s_icons, &s_compass };
    for (int i = 0; i < 4; ++i)
    {
        if (all[i]->t3x)
            Tex3DS_TextureFree(all[i]->t3x);
        all[i]->t3x = NULL;
        all[i]->ok = false;
    }
}

void ui_textures_bind_font(const UiFont* font)
{
    UiTexture* tex = font == &ui_font_fixedsys ? &s_font_fixed : &s_font_mono;
    if (tex->ok)
        f3m_ui_bind_texture(&tex->tex);
}

static void uv(const UiTexture* tex, float* left, float* top, float* right,
               float* bottom)
{
    if (!tex->ok)
    {
        *left = 0.0f; *top = 0.0f; *right = 1.0f; *bottom = 1.0f;
        return;
    }
    *left = tex->sub.left;
    *top = tex->sub.top;
    *right = tex->sub.right;
    *bottom = tex->sub.bottom;
}

void ui_textures_font_uv(float* left, float* top, float* right, float* bottom)
{
    uv(&s_font_mono, left, top, right, bottom);
}

void ui_textures_bind_icons(void)
{
    if (s_icons.ok)
        f3m_ui_bind_texture(&s_icons.tex);
}

void ui_textures_bind_compass(void)
{
    if (s_compass.ok)
        f3m_ui_bind_texture(&s_compass.tex);
}

void ui_textures_icon_uv(float* left, float* top, float* right, float* bottom)
{
    uv(&s_icons, left, top, right, bottom);
}

void ui_textures_compass_uv(float* left, float* top, float* right,
                            float* bottom)
{
    uv(&s_compass, left, top, right, bottom);
}


