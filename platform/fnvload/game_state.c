/* Authoritative gameplay state. */

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "game_state.h"
#include "save_player.h"
#include "save_inventory.h"
#include "pipboy_data.h"
#include "pipboy_theme.h"

#define GAME_STATE_DEFAULT_PLAYER_FORM 0x00000014u

static GameState s_state;
static bool s_have_pos;
static float s_play_accum;

static PipBoyEffect s_active_effects[SAVE_MAX_STATUS_EFFECTS];

static PipBoyMapMarker s_markers[PIPBOY_MARKER_MAX];
static char s_marker_labels[PIPBOY_MARKER_MAX][24];
static int s_marker_count;

typedef struct GameStateListener
{
    GameStateEventFn fn;
    void* user;
    u32 mask;
    bool used;
} GameStateListener;

#define GAME_STATE_LISTENER_MAX 4
static GameStateListener s_listeners[GAME_STATE_LISTENER_MAX];

static int clamp_int(int v, int lo, int hi)
{
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static const char* status_effect_name(u32 id)
{
    switch (id)
    {
    case 1: return "WELL RESTED";
    case 2: return "MINOR RADIATION";
    case 3: return "SUGAR RUSH";
    default: return "EFFECT";
    }
}

void game_state_init_instance(GameState* state)
{
    int i;
    if (!state)
        return;
    memset(state, 0, sizeof *state);
    state->level = 1;
    state->hp = 100;
    state->max_hp = 100;
    state->ap = 50;
    state->max_ap = 100;
    state->xp = 0;
    state->xp_next = 100;
    state->radiation = 0;
    state->ammo_current = 24;
    state->ammo_reserve = 120;
    state->weapon_condition = 87;
    state->game_hours = 8.0f;
    for (i = 0; i < 7; ++i)
        state->special[i] = 5;
    state->caps = 250;
    state->placeholder = true;
    state->cell_gx = -100000;
    state->cell_gy = -100000;
    snprintf(state->location, sizeof state->location, "UNKNOWN");
    snprintf(state->weapon_name, sizeof state->weapon_name, "10MM PISTOL");
    snprintf(state->ammo_type, sizeof state->ammo_type, "10MM");
    state->player_form_id = GAME_STATE_DEFAULT_PLAYER_FORM;
    state->status_effects[0].id = 1;
    state->status_effects[0].magnitude = 10;
    state->status_effects[0].flags = SAVE_EFFECT_ACTIVE;
    state->status_effects[1].id = 2;
    state->status_effects[1].magnitude = 25;
    state->status_effects[1].flags = SAVE_EFFECT_ACTIVE;
    state->status_effects[2].id = 3;
    state->status_effects[2].magnitude = 5;
    state->status_effects[2].flags = 0;
    state->status_effect_count = 3;
}

void game_state_init(void)
{
    game_state_init_instance(&s_state);
    s_have_pos = false;
    s_play_accum = 0.0f;
    s_marker_count = 0;
}

GameState* game_state(void)
{
    return &s_state;
}

void game_state_commit(const GameState* state)
{
    if (!state)
        return;
    s_state = *state;
    s_have_pos = true;
    s_state.last_warning_frame = 0;
    /* A committed load changes every view that mirrors gameplay state.  The
     * UI listens to these events and rebuilds by copying, never by taking
     * pointers into the state. */
    game_state_emit(GAME_STATE_EVENT_PLAYER, NULL);
    game_state_emit(GAME_STATE_EVENT_INVENTORY, NULL);
    game_state_emit(GAME_STATE_EVENT_WORLD, NULL);
    game_state_emit(GAME_STATE_EVENT_QUESTS, NULL);
    game_state_emit(GAME_STATE_EVENT_TIME, NULL);
    game_state_emit(GAME_STATE_EVENT_DYNAMIC, NULL);
    game_state_emit(GAME_STATE_EVENT_LOAD_COMMIT, NULL);
}

/* ---- events -------------------------------------------------------------- */

bool game_state_subscribe(GameStateEventFn fn, void* user, u32 event_mask)
{
    int i;
    int free_slot = -1;
    if (!fn)
        return false;
    for (i = 0; i < GAME_STATE_LISTENER_MAX; ++i)
    {
        if (s_listeners[i].used && s_listeners[i].fn == fn &&
            s_listeners[i].user == user)
        {
            s_listeners[i].mask = event_mask;
            return true;
        }
        if (!s_listeners[i].used && free_slot < 0)
            free_slot = i;
    }
    if (free_slot < 0)
        return false;
    s_listeners[free_slot].used = true;
    s_listeners[free_slot].fn = fn;
    s_listeners[free_slot].user = user;
    s_listeners[free_slot].mask = event_mask;
    return true;
}

void game_state_unsubscribe(GameStateEventFn fn, void* user)
{
    int i;
    for (i = 0; i < GAME_STATE_LISTENER_MAX; ++i)
        if (s_listeners[i].used && s_listeners[i].fn == fn &&
            s_listeners[i].user == user)
            s_listeners[i].used = false;
}

void game_state_emit(GameStateEvent event, const void* data)
{
    int i;
    if (event >= GAME_STATE_EVENT_COUNT)
        return;
    for (i = 0; i < GAME_STATE_LISTENER_MAX; ++i)
        if (s_listeners[i].used &&
            (s_listeners[i].mask & GAME_STATE_EVENT_MASK(event)) != 0)
            s_listeners[i].fn(event, s_listeners[i].user);
    (void)data;
}

/* ---- clock --------------------------------------------------------------- */

void game_state_tick(float dt)
{
    if (dt <= 0.0f)
        return;
    s_state.game_hours += dt / 60.0f;
    while (s_state.game_hours >= 24.0f)
    {
        s_state.game_hours -= 24.0f;
        ++s_state.game_day;
    }
    s_play_accum += dt;
    while (s_play_accum >= 1.0f)
    {
        ++s_state.play_seconds;
        s_play_accum -= 1.0f;
    }
}

/* ---- player vitals ------------------------------------------------------- */

bool game_state_damage_player(int amount, u32 source_form_id)
{
    if (amount <= 0 || s_state.dead)
        return false;
    s_state.last_damage_source = source_form_id;
    s_state.hp -= amount;
    if (s_state.hp > 0)
    {
        game_state_emit(GAME_STATE_EVENT_PLAYER, NULL);
        return false;
    }
    s_state.hp = 0;
    s_state.dead = true;
    game_state_emit(GAME_STATE_EVENT_PLAYER, NULL);
    return true;
}

void game_state_heal_player(int amount)
{
    if (amount <= 0 || s_state.dead)
        return;
    s_state.hp += amount;
    if (s_state.hp > s_state.max_hp)
        s_state.hp = s_state.max_hp;
    game_state_emit(GAME_STATE_EVENT_PLAYER, NULL);
}

bool game_state_player_dead(void)
{
    return s_state.dead;
}

void game_state_revive(void)
{
    s_state.dead = false;
    s_state.hp = s_state.max_hp;
    game_state_emit(GAME_STATE_EVENT_PLAYER, NULL);
}

u64 game_state_seconds(void)
{
    u64 seconds = (u64)s_state.game_day * 86400u;
    float hours = s_state.game_hours;
    if (hours < 0.0f)
        hours = 0.0f;
    seconds += (u64)(hours * 3600.0f);
    return seconds;
}

void game_state_set_game_time(u64 seconds, u32 day)
{
    s_state.game_day = day;
    s_state.game_hours = (float)(seconds % 86400u) / 3600.0f;
    game_state_emit(GAME_STATE_EVENT_TIME, NULL);
}

void game_state_set_world(u32 world_id, u32 cell_id)
{
    s_state.world_id = world_id;
    s_state.cell_id = cell_id;
}

/* ---- player position / view --------------------------------------------- */

void game_state_set_location(const char* name, float x, float y, float z,
                             float yaw, int gx, int gy)
{
    bool changed = s_state.cell_gx != gx || s_state.cell_gy != gy ||
                   s_state.location[0] == 0;
    snprintf(s_state.location, sizeof s_state.location, "%s",
             name ? name : "UNKNOWN");
    s_state.pos[0] = x;
    s_state.pos[1] = y;
    s_state.pos[2] = z;
    s_state.yaw = yaw;
    s_state.cell_gx = gx;
    s_state.cell_gy = gy;
    s_have_pos = true;
    if (changed)
    {
        ++s_state.cells_visited;
        pipboy_data_visit(s_state.location, gx, gy);
        pipboy_data_log(s_state.location, 0);
        pipboy_notify("LOCATION DISCOVERED", pipboy_theme_current()->primary_bright,
                      120);
    }
}

void game_state_set_position(float x, float y, float z, float yaw,
                             int gx, int gy)
{
    if (s_have_pos)
    {
        float dx = x - s_state.pos[0];
        float dy = y - s_state.pos[1];
        float d = sqrtf(dx * dx + dy * dy);
        if (d > 0.0f && d < 4096.0f)
            s_state.distance += d;
    }
    s_state.pos[0] = x;
    s_state.pos[1] = y;
    s_state.pos[2] = z;
    s_state.yaw = yaw;
    s_state.cell_gx = gx;
    s_state.cell_gy = gy;
    s_have_pos = true;
}

void game_state_set_player_view(float yaw, float pitch)
{
    s_state.yaw = yaw;
    if (pitch > 1.553343f) pitch = 1.553343f;    /* 89 degrees */
    if (pitch < -1.553343f) pitch = -1.553343f;
    s_state.pitch = pitch;
}

void game_state_note_door(void)
{
    ++s_state.doors_used;
    pipboy_data_note_door();
    pipboy_data_log("DOOR OPENED", 0);
}

/* ---- markers ------------------------------------------------------------- */

void game_state_clear_markers(void)
{
    s_marker_count = 0;
}

void game_state_add_marker(u32 id, float x, float y, int type,
                           const char* label)
{
    PipBoyMapMarker* m;
    if (s_marker_count >= PIPBOY_MARKER_MAX)
        return;
    m = &s_markers[s_marker_count];
    m->id = id;
    m->x = x;
    m->y = y;
    m->type = type;
    if (label)
    {
        snprintf(s_marker_labels[s_marker_count], sizeof s_marker_labels[0],
                 "%s", label);
        m->label = s_marker_labels[s_marker_count];
    }
    else
        m->label = NULL;
    ++s_marker_count;
}

/* ---- snapshot ------------------------------------------------------------ */

void game_state_build_snapshot(PipBoySnapshot* out)
{
    int i, n = 0;
    if (!out)
        return;
    memset(out, 0, sizeof *out);
    out->level = s_state.level;
    out->hp = s_state.hp;
    out->max_hp = s_state.max_hp;
    out->ap = s_state.ap;
    out->max_ap = s_state.max_ap;
    out->xp = s_state.xp;
    out->xp_next = s_state.xp_next;
    out->radiation = s_state.radiation;
    out->ammo_current = s_state.ammo_current;
    out->ammo_reserve = s_state.ammo_reserve;
    out->weapon_condition = s_state.weapon_condition;
    out->game_hours = s_state.game_hours;
    out->location = s_state.location;
    for (i = 0; i < s_state.status_effect_count &&
                i < SAVE_MAX_STATUS_EFFECTS; ++i)
    {
        const SaveStatusEffect* e = &s_state.status_effects[i];
        if ((e->flags & SAVE_EFFECT_ACTIVE) == 0)
            continue;
        s_active_effects[n].id = e->id;
        s_active_effects[n].name = status_effect_name(e->id);
        s_active_effects[n].magnitude = e->magnitude;
        s_active_effects[n].active = true;
        ++n;
    }
    out->effects = s_active_effects;
    out->effect_count = n;
    out->weapon_name = s_state.weapon_name;
    out->ammo_type = s_state.ammo_type;
    out->caps = s_state.caps;
    for (i = 0; i < 7; ++i)
        out->special[i] = s_state.special[i];
    out->condition = s_state.weapon_condition;
    out->placeholder = s_state.placeholder;
    out->pos[0] = s_state.pos[0];
    out->pos[1] = s_state.pos[1];
    out->pos[2] = s_state.pos[2];
    out->yaw = s_state.yaw;
    out->cell_gx = s_state.cell_gx;
    out->cell_gy = s_state.cell_gy;
    out->markers = s_markers;
    out->marker_count = s_marker_count;
}

void game_state_check_warnings(u32 frame)
{
    const PipBoyTheme* th = pipboy_theme_current();
    if (s_state.last_warning_frame != 0 &&
        (u32)(frame - s_state.last_warning_frame) < 600)
        return;
    if (s_state.max_hp > 0 &&
        s_state.hp * 4 <= s_state.max_hp)
    {
        pipboy_notify("LOW HEALTH", th->critical, 150);
        s_state.last_warning_frame = frame;
    }
    else if (s_state.ammo_current == 0 && s_state.ammo_reserve == 0)
    {
        pipboy_notify("OUT OF AMMO", th->warning, 150);
        s_state.last_warning_frame = frame;
    }
    else if (s_state.radiation > 500)
    {
        pipboy_notify("RADIATION WARNING", th->warning, 150);
        s_state.last_warning_frame = frame;
    }
    else if (s_state.weapon_condition >= 0 && s_state.weapon_condition < 25)
    {
        pipboy_notify("WEAPON CONDITION LOW", th->warning, 150);
        s_state.last_warning_frame = frame;
    }
}

/* ---- player / metadata round trip --------------------------------------- */

void game_state_player_to_save(const GameState* state, SavePlayerState* out)
{
    if (!state || !out)
        return;
    memset(out, 0, sizeof *out);
    out->actor_form_id = state->player_form_id ?
                         state->player_form_id : GAME_STATE_DEFAULT_PLAYER_FORM;
    out->world_id = state->world_id;
    out->cell_id = state->cell_id;
    out->position[0] = state->pos[0];
    out->position[1] = state->pos[1];
    out->position[2] = state->pos[2];
    save_player_rotation_from_yaw_pitch(state->yaw, state->pitch,
                                        out->rotation);
    out->hp = (float)state->hp;
    out->max_hp = (float)state->max_hp;
    out->ap = (float)state->ap;
    out->max_ap = (float)state->max_ap;
    out->radiation = (float)state->radiation;
    out->flags = state->player_flags;
    if (state->placeholder)
        out->flags |= SAVE_PLAYER_FLAG_PLACEHOLDER;
    if (state->crouched)
        out->flags |= SAVE_PLAYER_FLAG_CROUCHED;
    if (state->running)
        out->flags |= SAVE_PLAYER_FLAG_RUNNING;
    out->effect_count = (u32)(state->status_effect_count < 0 ? 0 :
                              (state->status_effect_count >
                               SAVE_MAX_STATUS_EFFECTS ? SAVE_MAX_STATUS_EFFECTS :
                               state->status_effect_count));
    if (out->effect_count > 0)
        memcpy(out->effects, state->status_effects,
               out->effect_count * sizeof out->effects[0]);
}

void game_state_player_from_save(GameState* state, const SavePlayerState* in)
{
    int i;
    if (!state || !in)
        return;
    state->player_form_id = in->actor_form_id;
    state->world_id = in->world_id;
    state->cell_id = in->cell_id;
    state->pos[0] = in->position[0];
    state->pos[1] = in->position[1];
    state->pos[2] = in->position[2];
    save_player_yaw_pitch_from_rotation(in->rotation, &state->yaw,
                                        &state->pitch);
    state->max_hp = clamp_int((int)lroundf(in->max_hp), 1, 1000000);
    state->max_ap = clamp_int((int)lroundf(in->max_ap), 0, 1000000);
    state->hp = clamp_int((int)lroundf(in->hp), 0, state->max_hp);
    state->ap = clamp_int((int)lroundf(in->ap), 0, state->max_ap);
    state->radiation = clamp_int((int)lroundf(in->radiation), 0, 1000000);
    state->placeholder = (in->flags & SAVE_PLAYER_FLAG_PLACEHOLDER) != 0;
    state->crouched = (in->flags & SAVE_PLAYER_FLAG_CROUCHED) != 0;
    state->running = (in->flags & SAVE_PLAYER_FLAG_RUNNING) != 0;
    /* Death is not persisted: a load always starts alive, and a save written
     * at 0 HP comes back at 1 so the player is not stuck in a death loop. */
    state->dead = false;
    if (state->hp <= 0)
        state->hp = 1;
    state->player_flags = in->flags;
    state->status_effect_count = in->effect_count > SAVE_MAX_STATUS_EFFECTS ?
                                 SAVE_MAX_STATUS_EFFECTS : (int)in->effect_count;
    for (i = 0; i < state->status_effect_count; ++i)
        state->status_effects[i] = in->effects[i];
    state->cell_gx = (int)floorf(state->pos[0] / 4096.0f);
    state->cell_gy = (int)floorf(state->pos[1] / 4096.0f);
}

void game_state_metadata_to_save(const GameState* state, SaveMetadata* out)
{
    int i;
    if (!state || !out)
        return;
    memset(out, 0, sizeof *out);
    out->player_level = (u32)(state->level < 0 ? 0 : state->level);
    out->xp = (u32)(state->xp < 0 ? 0 : state->xp);
    out->xp_next = (u32)(state->xp_next < 0 ? 0 : state->xp_next);
    out->caps = (u32)(state->caps < 0 ? 0 : state->caps);
    for (i = 0; i < 7; ++i)
        out->special[i] = (u32)(state->special[i] < 0 ? 0 : state->special[i]);
    out->play_time_seconds = state->play_seconds;
    snprintf(out->location, sizeof out->location, "%s", state->location);
}

void game_state_metadata_from_save(GameState* state, const SaveMetadata* in)
{
    int i;
    if (!state || !in)
        return;
    state->level = clamp_int((int)in->player_level, 0, 1000000);
    state->xp = clamp_int((int)in->xp, 0, 1000000000);
    state->xp_next = clamp_int((int)in->xp_next, 1, 1000000000);
    state->caps = clamp_int((int)in->caps, 0, 1000000000);
    for (i = 0; i < 7; ++i)
        state->special[i] = clamp_int((int)in->special[i], 0, 1000);
    state->play_seconds = in->play_time_seconds;
    snprintf(state->location, sizeof state->location, "%s", in->location);
}

/* ---- inventory ----------------------------------------------------------- */

void game_state_inventory_clear(void)
{
    s_state.inventory_count = 0;
    s_state.equipped_weapon = 0;
    s_state.equipped_apparel_count = 0;
    game_state_emit(GAME_STATE_EVENT_INVENTORY, NULL);
}

bool game_state_inventory_add(const SaveInventoryEntry* entry)
{
    int i;
    if (!entry || entry->base_form_id == 0 || entry->count <= 0 ||
        entry->count > SAVE_INVENTORY_MAX_COUNT)
        return false;
    if (entry->instance_id != 0)
    {
        for (i = 0; i < s_state.inventory_count; ++i)
        {
            SaveInventoryEntry* e = &s_state.inventory[i];
            if (e->instance_id != entry->instance_id)
                continue;
            if (entry->count > SAVE_INVENTORY_MAX_COUNT - e->count)
                e->count = SAVE_INVENTORY_MAX_COUNT;
            else
                e->count += entry->count;
            e->flags |= entry->flags;
            e->condition = entry->condition;
            game_state_emit(GAME_STATE_EVENT_INVENTORY, NULL);
            return true;
        }
    }
    if (s_state.inventory_count >= SAVE_MAX_INVENTORY)
        return false;
    s_state.inventory[s_state.inventory_count++] = *entry;
    game_state_emit(GAME_STATE_EVENT_INVENTORY, NULL);
    return true;
}

bool game_state_inventory_remove(u32 instance_id)
{
    int i;
    for (i = 0; i < s_state.inventory_count; ++i)
    {
        SaveInventoryEntry* e = &s_state.inventory[i];
        if (e->instance_id != instance_id && e->base_form_id != instance_id)
            continue;
        if (e->count > 1)
            --e->count;
        else
        {
            memmove(e, e + 1,
                    (size_t)(s_state.inventory_count - i - 1) *
                    sizeof s_state.inventory[0]);
            --s_state.inventory_count;
        }
        game_state_emit(GAME_STATE_EVENT_INVENTORY, NULL);
        return true;
    }
    return false;
}

SaveInventoryEntry* game_state_inventory_find(u32 instance_id)
{
    int i;
    for (i = 0; i < s_state.inventory_count; ++i)
        if (s_state.inventory[i].instance_id == instance_id)
            return &s_state.inventory[i];
    for (i = 0; i < s_state.inventory_count; ++i)
        if (s_state.inventory[i].base_form_id == instance_id)
            return &s_state.inventory[i];
    return NULL;
}

bool game_state_inventory_set_equipped(u32 base_form_id, bool equipped)
{
    int i;
    bool found = false;
    for (i = 0; i < s_state.inventory_count; ++i)
        s_state.inventory[i].flags &= ~SAVE_ITEM_FLAG_EQUIPPED;
    s_state.equipped_weapon = 0;
    s_state.equipped_apparel_count = 0;
    if (equipped)
    {
        for (i = 0; i < s_state.inventory_count; ++i)
        {
            SaveInventoryEntry* e = &s_state.inventory[i];
            if (e->base_form_id != base_form_id)
                continue;
            e->flags |= SAVE_ITEM_FLAG_EQUIPPED;
            found = true;
            if (s_state.equipped_weapon == 0)
                s_state.equipped_weapon = base_form_id;
            else if (s_state.equipped_apparel_count < SAVE_MAX_APPAREL)
                s_state.equipped_apparel[s_state.equipped_apparel_count++] =
                    base_form_id;
            break;
        }
    }
    game_state_emit(GAME_STATE_EVENT_INVENTORY, NULL);
    return found || !equipped;
}

bool game_state_inventory_toggle_favorite(u32 instance_id)
{
    SaveInventoryEntry* e = game_state_inventory_find(instance_id);
    if (!e)
        return false;
    e->flags ^= SAVE_ITEM_FLAG_FAVORITE;
    game_state_emit(GAME_STATE_EVENT_INVENTORY, NULL);
    return true;
}

/* ---- world references ---------------------------------------------------- */

void game_state_world_clear(void)
{
    s_state.world_ref_count = 0;
    game_state_emit(GAME_STATE_EVENT_WORLD, NULL);
}

bool game_state_world_set(const SaveWorldReference* ref)
{
    int i;
    if (!ref || ref->form_id == 0)
        return false;
    for (i = 0; i < s_state.world_ref_count; ++i)
    {
        if (s_state.world_refs[i].form_id == ref->form_id)
        {
            s_state.world_refs[i] = *ref;
            game_state_emit(GAME_STATE_EVENT_WORLD, NULL);
            return true;
        }
    }
    if (s_state.world_ref_count >= SAVE_MAX_WORLD_REFERENCES)
        return false;
    s_state.world_refs[s_state.world_ref_count++] = *ref;
    game_state_emit(GAME_STATE_EVENT_WORLD, NULL);
    return true;
}

const SaveWorldReference* game_state_world_find(u32 form_id)
{
    int i;
    for (i = 0; i < s_state.world_ref_count; ++i)
        if (s_state.world_refs[i].form_id == form_id)
            return &s_state.world_refs[i];
    return NULL;
}

bool game_state_world_remove(u32 form_id)
{
    int i;
    for (i = 0; i < s_state.world_ref_count; ++i)
    {
        if (s_state.world_refs[i].form_id != form_id)
            continue;
        memmove(&s_state.world_refs[i], &s_state.world_refs[i + 1],
                (size_t)(s_state.world_ref_count - i - 1) *
                sizeof s_state.world_refs[0]);
        --s_state.world_ref_count;
        game_state_emit(GAME_STATE_EVENT_WORLD, NULL);
        return true;
    }
    return false;
}

bool game_state_world_has_flag(u32 form_id, u32 flag)
{
    const SaveWorldReference* ref = game_state_world_find(form_id);
    return ref && (ref->flags & flag) != 0;
}

/* ---- quests -------------------------------------------------------------- */

void game_state_quests_clear(void)
{
    s_state.quest_count = 0;
    game_state_emit(GAME_STATE_EVENT_QUESTS, NULL);
}

bool game_state_quest_set(u32 quest_form_id, s32 stage, u32 flags)
{
    int i;
    if (quest_form_id == 0)
        return false;
    for (i = 0; i < s_state.quest_count; ++i)
    {
        if (s_state.quests[i].quest_form_id == quest_form_id)
        {
            s_state.quests[i].stage = stage;
            s_state.quests[i].flags = flags;
            game_state_emit(GAME_STATE_EVENT_QUESTS, NULL);
            return true;
        }
    }
    if (s_state.quest_count >= SAVE_MAX_QUESTS)
        return false;
    s_state.quests[s_state.quest_count].quest_form_id = quest_form_id;
    s_state.quests[s_state.quest_count].stage = stage;
    s_state.quests[s_state.quest_count].flags = flags;
    ++s_state.quest_count;
    game_state_emit(GAME_STATE_EVENT_QUESTS, NULL);
    return true;
}

const SaveQuestState* game_state_quest_find(u32 quest_form_id)
{
    int i;
    for (i = 0; i < s_state.quest_count; ++i)
        if (s_state.quests[i].quest_form_id == quest_form_id)
            return &s_state.quests[i];
    return NULL;
}

/* ---- persistent dynamic objects ----------------------------------------- */

const PersistentObjectState* game_state_dynamic_find(u32 form_id)
{
    int i;
    for (i = 0; i < s_state.dynamic_object_count; ++i)
        if (s_state.dynamic_objects[i].form_id == form_id)
            return &s_state.dynamic_objects[i];
    return NULL;
}

bool game_state_register_dynamic_object(const PersistentObjectState* state)
{
    if (!state || state->form_id == 0 || state->object_state >= SAVE_OBJECT_STATE_MAX)
        return false;
    if (game_state_dynamic_find(state->form_id))
        return game_state_update_dynamic_object(state);
    if (s_state.dynamic_object_count >= SAVE_MAX_DYNAMIC_OBJECTS)
        return false;
    s_state.dynamic_objects[s_state.dynamic_object_count++] = *state;
    game_state_emit(GAME_STATE_EVENT_DYNAMIC, NULL);
    return true;
}

bool game_state_update_dynamic_object(const PersistentObjectState* state)
{
    int i;
    if (!state || state->form_id == 0 || state->object_state >= SAVE_OBJECT_STATE_MAX)
        return false;
    for (i = 0; i < s_state.dynamic_object_count; ++i)
    {
        if (s_state.dynamic_objects[i].form_id == state->form_id)
        {
            s_state.dynamic_objects[i] = *state;
            game_state_emit(GAME_STATE_EVENT_DYNAMIC, NULL);
            return true;
        }
    }
    return game_state_register_dynamic_object(state);
}

bool game_state_remove_dynamic_object(u32 form_id)
{
    int i;
    for (i = 0; i < s_state.dynamic_object_count; ++i)
    {
        if (s_state.dynamic_objects[i].form_id != form_id)
            continue;
        memmove(&s_state.dynamic_objects[i], &s_state.dynamic_objects[i + 1],
                (size_t)(s_state.dynamic_object_count - i - 1) *
                sizeof s_state.dynamic_objects[0]);
        --s_state.dynamic_object_count;
        game_state_emit(GAME_STATE_EVENT_DYNAMIC, NULL);
        return true;
    }
    return false;
}

int game_state_collect_dynamic_objects(PersistentObjectState* out,
                                       int capacity)
{
    int i;
    if (!out || capacity <= 0)
        return 0;
    for (i = 0; i < s_state.dynamic_object_count && i < capacity; ++i)
        out[i] = s_state.dynamic_objects[i];
    return i;
}

void game_state_clear_dynamic_objects(void)
{
    s_state.dynamic_object_count = 0;
    game_state_emit(GAME_STATE_EVENT_DYNAMIC, NULL);
}

bool game_state_restore_dynamic_object(const PersistentObjectState* state)
{
    bool ok = game_state_register_dynamic_object(state);
    if (ok)
        game_state_emit(GAME_STATE_EVENT_DYNAMIC, NULL);
    return ok;
}

/* ---- placed actors ------------------------------------------------------- */

void game_state_npc_clear(void)
{
    s_state.npc_count = 0;
    game_state_emit(GAME_STATE_EVENT_NPC, NULL);
}

bool game_state_npc_set(const SaveNpcState* npc)
{
    int i;
    if (!npc || npc->form_id == 0)
        return false;
    for (i = 0; i < s_state.npc_count; ++i)
    {
        if (s_state.npcs[i].form_id == npc->form_id)
        {
            s_state.npcs[i] = *npc;
            game_state_emit(GAME_STATE_EVENT_NPC, NULL);
            return true;
        }
    }
    if (s_state.npc_count >= SAVE_MAX_NPCS)
        return false;
    s_state.npcs[s_state.npc_count++] = *npc;
    game_state_emit(GAME_STATE_EVENT_NPC, NULL);
    return true;
}

const SaveNpcState* game_state_npc_find(u32 form_id)
{
    int i;
    for (i = 0; i < s_state.npc_count; ++i)
        if (s_state.npcs[i].form_id == form_id)
            return &s_state.npcs[i];
    return NULL;
}

SaveNpcState* game_state_npc_mutable(u32 form_id)
{
    int i;
    for (i = 0; i < s_state.npc_count; ++i)
        if (s_state.npcs[i].form_id == form_id)
            return &s_state.npcs[i];
    return NULL;
}
