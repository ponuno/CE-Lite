/* Physics world <-> persistent registry adapter. */

#include <string.h>

#include "save_physics_bridge.h"
#include "game_state.h"

int save_physics_export_world(const PhysicsWorld* world)
{
    int i;
    int exported = 0;
    if (!world)
        return -1;
    game_state_clear_dynamic_objects();
    for (i = 0; i < world->pool.capacity; ++i)
    {
        const PhysicsBodyRuntime* rt = &world->pool.runtime[i];
        const PhysicsBody* body;
        PersistentObjectState object;
        if (!rt->used || rt->state == PHYSICS_STATE_REMOVED)
            continue;
        body = &world->pool.bodies[i];
        memset(&object, 0, sizeof object);
        object.form_id = body->form_id;
        object.base_form_id = body->base_form_id;
        object.cell_id = rt->cell_id;
        object.flags = body->flags;
        object.object_state = (u32)rt->state;
        memcpy(object.position, body->position, sizeof object.position);
        memcpy(object.rotation, body->rotation, sizeof object.rotation);
        memcpy(object.linear_velocity, body->linear_velocity,
               sizeof object.linear_velocity);
        if (!game_state_register_dynamic_object(&object))
            break;
        ++exported;
    }
    return exported;
}

bool save_physics_restore_object(PhysicsWorld* world,
                                 const PersistentObjectState* object)
{
    int index;
    PhysicsBody* body;
    PhysicsBodyRuntime* rt;
    PhysicsObjectState state;
    int k;
    if (!world || !object)
        return false;
    index = physics_world_find(world, object->form_id);
    if (index < 0)
        return false;
    body = &world->pool.bodies[index];
    rt = &world->pool.runtime[index];
    for (k = 0; k < 3; ++k)
    {
        body->position[k] = object->position[k];
        body->linear_velocity[k] = object->linear_velocity[k];
        body->angular_velocity[k] = 0.0f;
    }
    for (k = 0; k < 4; ++k)
        body->rotation[k] = object->rotation[k];
    physics_quat_normalize(body->rotation);
    body->flags = object->flags;
    rt->cell_id = object->cell_id;

    state = (PhysicsObjectState)object->object_state;
    if (state >= PHYSICS_STATE_COUNT)
        state = PHYSICS_STATE_ACTIVE;
    if (state == PHYSICS_STATE_HELD || state == PHYSICS_STATE_GRABBED)
        state = PHYSICS_STATE_ACTIVE;
    if (state == PHYSICS_STATE_SLEEPING)
    {
        physics_body_set_state(&world->pool, index, PHYSICS_STATE_ACTIVE);
        physics_body_set_state(&world->pool, index, PHYSICS_STATE_SLEEPING);
    }
    else if (state == PHYSICS_STATE_BROKEN ||
             state == PHYSICS_STATE_DISABLED)
    {
        physics_body_set_state(&world->pool, index, PHYSICS_STATE_ACTIVE);
        physics_body_set_state(&world->pool, index, state);
    }
    else
    {
        physics_body_set_state(&world->pool, index, PHYSICS_STATE_ACTIVE);
    }
    physics_shape_aabb(&rt->shape, body->position, body->rotation,
                       rt->aabb_min, rt->aabb_max);
    physics_pool_refresh_counts(&world->pool);
    return true;
}

int save_physics_restore_world(PhysicsWorld* world,
                               const PersistentObjectState* objects,
                               int count)
{
    int i;
    int applied = 0;
    if (!world || !objects || count < 0)
        return 0;
    for (i = 0; i < count; ++i)
        if (save_physics_restore_object(world, &objects[i]))
            ++applied;
    return applied;
}
