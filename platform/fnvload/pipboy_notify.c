/* Bounded notification queue for the Pip-Boy. */

#include <stdio.h>
#include <string.h>

#include "pipboy_notify.h"

/* s_items[0] is the newest active notification.  Pushing shifts the array
 * down; with a capacity of 8 this is cheaper than a ring index. */
static PipBoyNotification s_items[PIPBOY_NOTIFY_MAX];
static int s_count;
static u32 s_next_id = 1;

void pipboy_notify_reset(void)
{
    memset(s_items, 0, sizeof s_items);
    s_count = 0;
    s_next_id = 1;
}

void pipboy_notify_push(const char* text, u32 color, u32 duration_frames,
                        u32 frame)
{
    PipBoyNotification* n;
    int i;
    if (!text || !text[0])
        return;
    if (duration_frames == 0)
        duration_frames = 120;
    if (s_count >= PIPBOY_NOTIFY_MAX)
        s_count = PIPBOY_NOTIFY_MAX - 1;
    for (i = s_count; i > 0; --i)
        s_items[i] = s_items[i - 1];
    ++s_count;
    n = &s_items[0];
    n->id = s_next_id++;
    n->start_frame = frame;
    n->duration_frames = duration_frames;
    n->color = color;
    snprintf(n->text, sizeof n->text, "%s", text);
}

static bool expired(const PipBoyNotification* n, u32 frame)
{
    if (n->duration_frames == 0)
        return true;
    return (u32)(frame - n->start_frame) >= n->duration_frames;
}

void pipboy_notify_update(u32 frame)
{
    int i, kept = 0;
    for (i = 0; i < s_count; ++i)
    {
        if (expired(&s_items[i], frame))
            continue;
        if (kept != i)
            s_items[kept] = s_items[i];
        ++kept;
    }
    if (kept < s_count)
        memset(&s_items[kept], 0,
               sizeof s_items[0] * (size_t)(s_count - kept));
    s_count = kept;
}

int pipboy_notify_count(void)
{
    return s_count;
}

const PipBoyNotification* pipboy_notify_at(int index)
{
    if (index < 0 || index >= s_count)
        return NULL;
    return &s_items[index];
}
