/* Bounded notification queue for the Pip-Boy.
 *
 * Notifications never block gameplay: they are drawn as a small toast in live
 * mode and expire after a fixed number of rendered frames.  The queue has a
 * hard capacity so a misbehaving caller cannot grow memory. */
#ifndef PIPBOY_NOTIFY_H
#define PIPBOY_NOTIFY_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PIPBOY_NOTIFY_MAX 8
#define PIPBOY_NOTIFY_TEXT 64

typedef struct PipBoyNotification
{
    u32 id;
    u32 start_frame;
    u32 duration_frames;
    u32 color;
    char text[PIPBOY_NOTIFY_TEXT];
} PipBoyNotification;

void pipboy_notify_reset(void);
void pipboy_notify_push(const char* text, u32 color, u32 duration_frames,
                        u32 frame);
void pipboy_notify_update(u32 frame);
int pipboy_notify_count(void);
/* 0 = newest active notification. */
const PipBoyNotification* pipboy_notify_at(int index);

#ifdef __cplusplus
}
#endif

#endif
