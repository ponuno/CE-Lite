/* Bounded event queue for dynamic-object gameplay events.
 *
 * The physics layer only reports what happened.  Gameplay decides whether to
 * replace a mesh, spawn fragments, apply damage, play audio or update a quest
 * reference.  The queue is a fixed ring: a burst of events can never grow
 * memory, and the oldest entry is dropped with a counter when it is full.
 */
#ifndef FNVLOAD_PHYSICS_EVENTS_H
#define FNVLOAD_PHYSICS_EVENTS_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PHYSICS_EVENT_QUEUE 32

typedef enum PhysicsEventType
{
    PHYSICS_EVENT_NONE = 0,
    PHYSICS_EVENT_SLEEP,
    PHYSICS_EVENT_WAKE,
    PHYSICS_EVENT_PICKUP,
    PHYSICS_EVENT_DROP,
    PHYSICS_EVENT_THROW,
    PHYSICS_EVENT_IMPACT,
    PHYSICS_EVENT_BREAK,
    PHYSICS_EVENT_TRIGGER,
    PHYSICS_EVENT_DOOR_OPEN,
    PHYSICS_EVENT_DOOR_CLOSE,
    PHYSICS_EVENT_REMOVED,
    PHYSICS_EVENT_TYPE_COUNT
} PhysicsEventType;

typedef struct PhysicsEvent
{
    PhysicsEventType type;
    u32 form_id;
    u32 other_id;
    float position[3];
    float impulse;
    u32 frame;
} PhysicsEvent;

/* Breakage is data driven: the physics layer reports it, gameplay reacts. */
typedef struct PhysicsBreakEvent
{
    u32 form_id;
    u32 breakable_id;
    float position[3];
    float impulse;
    u32 instigator_id;
} PhysicsBreakEvent;

void physics_events_reset(void);
/* Returns false when the queue is full; the event is dropped and counted. */
bool physics_events_push(PhysicsEventType type, u32 form_id, u32 other_id,
                         const float position[3], float impulse, u32 frame);
/* Pops the oldest event.  Returns false when the queue is empty. */
bool physics_events_poll(PhysicsEvent* out);
int physics_events_count(void);
u32 physics_events_dropped(void);
const char* physics_event_name(PhysicsEventType type);

#ifdef __cplusplus
}
#endif

#endif
