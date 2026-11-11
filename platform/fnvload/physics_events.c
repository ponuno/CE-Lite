/* Fixed-size ring of gameplay events produced by the physics step. */

#include <string.h>

#include "physics_events.h"

static PhysicsEvent s_queue[PHYSICS_EVENT_QUEUE];
static int s_head;
static int s_count;
static u32 s_dropped;

void physics_events_reset(void)
{
    memset(s_queue, 0, sizeof s_queue);
    s_head = 0;
    s_count = 0;
    s_dropped = 0;
}

bool physics_events_push(PhysicsEventType type, u32 form_id, u32 other_id,
                         const float position[3], float impulse, u32 frame)
{
    if (type == PHYSICS_EVENT_NONE) return false;
    if (s_count >= PHYSICS_EVENT_QUEUE)
    {
        ++s_dropped;
        return false;
    }
    int slot = (s_head + s_count) % PHYSICS_EVENT_QUEUE;
    PhysicsEvent* e = &s_queue[slot];
    e->type = type;
    e->form_id = form_id;
    e->other_id = other_id;
    if (position)
    {
        e->position[0] = position[0];
        e->position[1] = position[1];
        e->position[2] = position[2];
    }
    else
    {
        e->position[0] = e->position[1] = e->position[2] = 0.0f;
    }
    e->impulse = impulse;
    e->frame = frame;
    ++s_count;
    return true;
}

bool physics_events_poll(PhysicsEvent* out)
{
    if (s_count <= 0) return false;
    if (out) *out = s_queue[s_head];
    s_head = (s_head + 1) % PHYSICS_EVENT_QUEUE;
    --s_count;
    return true;
}

int physics_events_count(void)
{
    return s_count;
}

u32 physics_events_dropped(void)
{
    return s_dropped;
}

const char* physics_event_name(PhysicsEventType type)
{
    switch (type)
    {
        case PHYSICS_EVENT_SLEEP: return "sleep";
        case PHYSICS_EVENT_WAKE: return "wake";
        case PHYSICS_EVENT_PICKUP: return "pickup";
        case PHYSICS_EVENT_DROP: return "drop";
        case PHYSICS_EVENT_THROW: return "throw";
        case PHYSICS_EVENT_IMPACT: return "impact";
        case PHYSICS_EVENT_BREAK: return "break";
        case PHYSICS_EVENT_TRIGGER: return "trigger";
        case PHYSICS_EVENT_DOOR_OPEN: return "door_open";
        case PHYSICS_EVENT_DOOR_CLOSE: return "door_close";
        case PHYSICS_EVENT_REMOVED: return "removed";
        default: return "none";
    }
}
