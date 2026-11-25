/* Gameplay pack loading, quest state and the script host.
 *
 * Implements docs/formats/G6M.md version 1.  Everything the runtime mutates
 * lives in `GmpQuestState`; the pack is read-only and stays resident.
 *
 * Ordering rules that the code enforces rather than assumes:
 *
 * - A command that needs the world but has no world operation returns false.
 *   The VM then stops with SCRIPT_RUN_UNSUPPORTED.  No fake zero, no silent
 *   success.
 * - Mutations of a quest are checked first (the quest must be in the pack),
 *   then applied, then the stage script runs.  A failing stage script leaves
 *   the stage set but is reported; it does not roll back effects that already
 *   happened, because the original scripts are not transactional either.
 * - Recursive SetStage is bounded by SCRIPT_VM_MAX_DEPTH.  A script loop that
 *   drives stages from inside a stage eventually stops with an error instead of
 *   exhausting the stack.
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "gameplay.h"
#include "script_host.h"

#define GMP_HEADER_SIZE 40u
#define GMP_NO_UID 0xFFFFFFFFu

/* FNV actor-value index for health, from tools/gameref/actor_values.py. */
#define GMP_AV_HEALTH 24

typedef struct GmpForm
{
    uint32_t form;
    char signature[4];
    const char* edid;
    const char* name;
    uint32_t voice;
} GmpForm;

typedef struct GmpReputation
{
    uint32_t faction;
    int32_t value;
} GmpReputation;

typedef struct GmpFactionPair
{
    uint32_t a;
    uint32_t b;
    uint8_t enemy;
    uint8_t ally;
} GmpFactionPair;

typedef struct RunCtx
{
    GmpQuest* quest;
    GmpQuestState* state;
    uint32_t self_form;
    int depth;
} RunCtx;

static uint8_t* s_pack;
static size_t s_size;
static bool s_loaded;
static char s_error[160];

static const char* s_strings[GMP_MAX_STRINGS];
static GmpForm s_forms[GMP_MAX_FORMS];
static GmpUnit s_units[GMP_MAX_UNITS];
static GmpStage s_stage_pool[GMP_MAX_STAGES];
static GmpObjective s_objective_pool[GMP_MAX_OBJECTIVES];
static GmpQuest s_quests[GMP_MAX_QUESTS];
static GmpQuestState s_states[GMP_MAX_QUESTS];
static GmpTopic s_topics[GMP_MAX_TOPICS];
static GmpInfo s_infos[GMP_MAX_INFOS];
static const char* s_response_pool[GMP_MAX_RESPONSES];
static uint32_t s_link_pool[GMP_MAX_LINKS];
static uint32_t s_next_pool[GMP_MAX_NEXT];
static uint32_t s_info_said[(GMP_MAX_INFOS + 31) / 32];
static uint32_t s_pack_fingerprint;
static char s_dialogue_error[96];
static char s_state_error[96];

/* Staged save payload.  gameplay_state_prepare() fills it after full
 * validation; gameplay_state_apply() is the only commit point. */
static GmpQuestState s_save_states[GMP_MAX_QUESTS];
static uint32_t s_save_said[(GMP_MAX_INFOS + 31) / 32];
static GmpReputation s_save_reputation[GMP_MAX_REPUTATION];
static int s_save_reputation_count;
static int s_save_quest_count;
static uint32_t s_save_xp;
static float s_save_seconds;
static float s_save_hours;
static bool s_save_ready;

static int s_string_count;
static int s_form_count;
static int s_unit_count;
static int s_quest_count;
static int s_stage_used;
static int s_objective_used;
static int s_topic_count;
static int s_info_count;
static int s_response_used;
static int s_link_used;
static int s_next_used;

typedef struct GmpDialogueInternal
{
    bool active;
    bool ended;
    bool end_script_ran;
    bool awaiting_choice;
    uint32_t speaker_ref;
    uint32_t speaker_base;
    uint32_t player_ref;
    const GmpInfo* info;
    int response;
    int choice_count;
    const GmpTopic* choice_topic[GMP_DIALOGUE_CHOICES];
    const GmpInfo* choice_info[GMP_DIALOGUE_CHOICES];
} GmpDialogueInternal;

static GmpDialogueInternal s_dialogue;

static const GmpWorld* s_world;
static int s_depth;
static uint32_t s_rng;
static float s_seconds_passed;
static float s_game_hours;
static float s_quest_timer[GMP_MAX_QUESTS];
static int32_t s_xp;
static GmpReputation s_reputation[GMP_MAX_REPUTATION];
static int s_reputation_count;
static GmpFactionPair s_pairs[GMP_MAX_FACTION_PAIRS];
static int s_pair_count;
static uint32_t s_target_pool[GMP_MAX_OBJECTIVES * GMP_MAX_OBJECTIVE_TARGETS];
static int s_target_used;

/* --- parsing ------------------------------------------------------------ */

typedef struct Reader
{
    const uint8_t* p;
    size_t left;
} Reader;

static bool rd_u8(Reader* r, uint8_t* out)
{
    if (r->left < 1) return false;
    *out = *r->p++;
    r->left--;
    return true;
}

static bool rd_u16(Reader* r, uint16_t* out)
{
    if (r->left < 2) return false;
    *out = (uint16_t)(r->p[0] | (r->p[1] << 8));
    r->p += 2;
    r->left -= 2;
    return true;
}

static bool rd_u32(Reader* r, uint32_t* out)
{
    if (r->left < 4) return false;
    *out = (uint32_t)r->p[0] | ((uint32_t)r->p[1] << 8) |
           ((uint32_t)r->p[2] << 16) | ((uint32_t)r->p[3] << 24);
    r->p += 4;
    r->left -= 4;
    return true;
}

static bool rd_skip(Reader* r, size_t n)
{
    if (r->left < n) return false;
    r->p += n;
    r->left -= n;
    return true;
}

static bool fail(const char* message)
{
    snprintf(s_error, sizeof(s_error), "%s", message);
    return false;
}

/* FNV-1a 32.  Used only to tie a save to the pack it was written with; it is
 * not a security hash. */
static uint32_t pack_hash(const uint8_t* data, size_t size)
{
    uint32_t h = 2166136261u;
    for (size_t i = 0; i < size; ++i)
    {
        h ^= data[i];
        h *= 16777619u;
    }
    return h;
}

static GmpUnit* find_unit(uint32_t uid)
{
    if (uid == GMP_NO_UID) return NULL;
    for (int i = 0; i < s_unit_count; ++i)
        if (s_units[i].uid == uid) return &s_units[i];
    return NULL;
}

static bool read_pack(Reader* r)
{
    s_target_used = 0;
    s_topic_count = 0;
    s_info_count = 0;
    s_response_used = 0;
    s_link_used = 0;
    s_next_used = 0;
    char magic[4];
    for (int i = 0; i < 4; ++i)
    {
        uint8_t c;
        if (!rd_u8(r, &c)) return fail("truncated header");
        magic[i] = (char)c;
    }
    if (memcmp(magic, "G6M1", 4) != 0) return fail("not a G6M1 pack");
    uint32_t version, flags, string_count, form_count, unit_count;
    uint32_t quest_count, topic_count, command_count, command_hash;
    if (!rd_u32(r, &version) || !rd_u32(r, &flags) || !rd_u32(r, &string_count)
        || !rd_u32(r, &form_count) || !rd_u32(r, &unit_count)
        || !rd_u32(r, &quest_count) || !rd_u32(r, &topic_count)
        || !rd_u32(r, &command_count) || !rd_u32(r, &command_hash))
        return fail("truncated header");
    if (version != GMP_VERSION) return fail("unsupported pack version");
    if (command_count != script_command_count())
        return fail("pack was built for a different command table");
    if (command_hash != script_command_hash())
        return fail("command table fingerprint mismatch");
    if (string_count > GMP_MAX_STRINGS) return fail("too many strings");
    if (form_count > GMP_MAX_FORMS) return fail("too many forms");
    if (unit_count > GMP_MAX_UNITS) return fail("too many script units");
    if (quest_count > GMP_MAX_QUESTS) return fail("too many quests");
    if (topic_count > GMP_MAX_TOPICS) return fail("too many topics");

    for (uint32_t i = 0; i < string_count; ++i)
    {
        uint16_t len;
        if (!rd_u16(r, &len) || r->left < (size_t)len + 1)
            return fail("truncated string table");
        s_strings[i] = (const char*)r->p;
        if (r->p[len] != 0) return fail("string is not NUL-terminated");
        if (!rd_skip(r, (size_t)len + 1)) return fail("truncated string");
    }
    s_string_count = (int)string_count;

    for (uint32_t i = 0; i < form_count; ++i)
    {
        uint32_t form, edid, name, voice;
        if (!rd_u32(r, &form) || r->left < 4) return fail("truncated form");
        memcpy(s_forms[i].signature, r->p, 4);
        r->p += 4;
        r->left -= 4;
        if (!rd_u32(r, &edid) || !rd_u32(r, &name) || !rd_u32(r, &voice))
            return fail("truncated form");
        if (edid >= string_count || name >= string_count)
            return fail("form string index out of range");
        s_forms[i].form = form;
        s_forms[i].edid = s_strings[edid];
        s_forms[i].name = s_strings[name];
        s_forms[i].voice = voice;
    }
    s_form_count = (int)form_count;

    for (uint32_t i = 0; i < unit_count; ++i)
    {
        GmpUnit* u = &s_units[i];
        uint32_t code_size, label;
        if (!rd_u32(r, &u->uid) || !rd_u16(r, &u->local_count)
            || !rd_u16(r, &u->flags) || !rd_u32(r, &code_size)
            || !rd_u32(r, &label))
            return fail("truncated unit");
        if (label >= string_count) return fail("unit label out of range");
        u->label = s_strings[label];
        if (r->left < code_size) return fail("truncated unit code");
        u->code = r->p;
        u->code_size = code_size;
        if (!rd_skip(r, code_size)) return fail("truncated unit code");
    }
    s_unit_count = (int)unit_count;

    for (uint32_t qi = 0; qi < quest_count; ++qi)
    {
        GmpQuest* q = &s_quests[qi];
        uint32_t name, script_uid;
        uint8_t qflags;
        uint16_t priority, stage_count, objective_count;
        if (!rd_u32(r, &q->form) || !rd_u32(r, &name) || !rd_u8(r, &qflags)
            || !rd_skip(r, 1) || !rd_u16(r, &priority)
            || !rd_u32(r, &script_uid))
            return fail("truncated quest");
        if (name >= string_count) return fail("quest name out of range");
        q->name = s_strings[name];
        q->flags = qflags;
        q->priority = priority;
        q->script = find_unit(script_uid);
        if (!rd_u16(r, &stage_count)) return fail("truncated quest");
        if (s_stage_used + stage_count > GMP_MAX_STAGES)
            return fail("too many quest stages");
        q->stages = &s_stage_pool[s_stage_used];
        q->stage_count = stage_count;
        for (uint16_t si = 0; si < stage_count; ++si)
        {
            GmpStage* stage = &s_stage_pool[s_stage_used++];
            uint32_t log, uid;
            uint8_t sflags;
            uint16_t cond_count;
            if (!rd_u16(r, &stage->index) || !rd_u8(r, &sflags)
                || !rd_skip(r, 1) || !rd_u32(r, &log) || !rd_u32(r, &uid)
                || !rd_u16(r, &cond_count))
                return fail("truncated stage");
            if (log >= string_count) return fail("stage log out of range");
            stage->flags = sflags;
            stage->log = s_strings[log];
            stage->script = find_unit(uid);
            stage->condition_count = cond_count;
            if (r->left < (size_t)cond_count * 28u)
                return fail("truncated stage conditions");
            stage->conditions = r->p;
            if (!rd_skip(r, (size_t)cond_count * 28u))
                return fail("truncated stage conditions");
        }
        if (!rd_u16(r, &objective_count)) return fail("truncated quest");
        if (s_objective_used + objective_count > GMP_MAX_OBJECTIVES)
            return fail("too many objectives");
        q->objectives = &s_objective_pool[s_objective_used];
        q->objective_count = objective_count;
        for (uint16_t oi = 0; oi < objective_count; ++oi)
        {
            GmpObjective* obj = &s_objective_pool[s_objective_used++];
            uint32_t text;
            uint16_t targets, cond_count;
            if (!rd_u32(r, &obj->index) || !rd_u32(r, &text)
                || !rd_u16(r, &targets))
                return fail("truncated objective");
            if (text >= string_count) return fail("objective text out of range");
            obj->text = s_strings[text];
            if (targets > GMP_MAX_OBJECTIVE_TARGETS)
                return fail("too many objective targets");
            obj->target_count = targets;
            if (s_target_used + targets >
                (int)(sizeof(s_target_pool) / sizeof(s_target_pool[0])))
                return fail("too many objective targets");
            obj->targets = &s_target_pool[s_target_used];
            for (uint16_t ti = 0; ti < targets; ++ti)
            {
                if (!rd_u32(r, &s_target_pool[s_target_used++]))
                    return fail("truncated target");
            }
            if (!rd_u16(r, &cond_count)) return fail("truncated objective");
            obj->condition_count = cond_count;
            if (r->left < (size_t)cond_count * 28u)
                return fail("truncated objective conditions");
            obj->conditions = r->p;
            if (!rd_skip(r, (size_t)cond_count * 28u))
                return fail("truncated objective conditions");
        }
    }
    s_quest_count = (int)quest_count;

    /* Dialogue: topics, each with its replies. */
    if (topic_count > GMP_MAX_TOPICS) return fail("too many topics");
    for (uint32_t ti = 0; ti < topic_count; ++ti)
    {
        GmpTopic* topic = &s_topics[ti];
        uint32_t prompt;
        uint16_t info_count;
        if (!rd_u32(r, &topic->form) || !rd_u32(r, &prompt)
            || r->left < 4)
            return fail("truncated topic");
        memcpy(&topic->priority, r->p, 4);
        r->p += 4;
        r->left -= 4;
        uint8_t type, tflags;
        if (!rd_u8(r, &type) || !rd_u8(r, &tflags)
            || !rd_u16(r, &info_count))
            return fail("truncated topic");
        if (prompt >= string_count) return fail("topic prompt out of range");
        topic->prompt = s_strings[prompt];
        topic->type = type;
        topic->flags = tflags;
        topic->info_count = info_count;
        if (s_info_count + info_count > GMP_MAX_INFOS)
            return fail("too many dialogue replies");
        topic->infos = &s_infos[s_info_count];
        for (uint16_t ii = 0; ii < info_count; ++ii)
        {
            GmpInfo* info = &s_infos[s_info_count++];
            uint32_t quest_form, begin_uid, end_uid;
            uint16_t resp_count, cond_count, link_count, next_count;
            uint8_t once, iflags;
            if (!rd_u32(r, &info->form) || !rd_u32(r, &info->topic)
                || !rd_u32(r, &info->speaker) || !rd_u32(r, &quest_form)
                || !rd_u8(r, &once) || !rd_u8(r, &iflags)
                || !rd_u16(r, &resp_count))
                return fail("truncated reply");
            (void)iflags;
            info->once = once;
            info->quest = quest_form;
            info->response_count = resp_count;
            if (s_response_used + resp_count > GMP_MAX_RESPONSES)
                return fail("too many dialogue responses");
            info->responses = &s_response_pool[s_response_used];
            for (uint16_t ri = 0; ri < resp_count; ++ri)
            {
                uint32_t text;
                if (!rd_u32(r, &text) || text >= string_count)
                    return fail("reply text out of range");
                s_response_pool[s_response_used++] = s_strings[text];
            }
            if (!rd_u16(r, &cond_count)) return fail("truncated reply");
            info->condition_count = cond_count;
            if (r->left < (size_t)cond_count * 28u)
                return fail("truncated reply conditions");
            info->conditions = r->p;
            if (!rd_skip(r, (size_t)cond_count * 28u))
                return fail("truncated reply conditions");
            if (!rd_u16(r, &link_count)) return fail("truncated reply");
            if (s_link_used + link_count > GMP_MAX_LINKS)
                return fail("too many dialogue links");
            info->link_count = link_count;
            info->links = &s_link_pool[s_link_used];
            for (uint16_t li = 0; li < link_count; ++li)
            {
                if (!rd_u32(r, &s_link_pool[s_link_used++]))
                    return fail("truncated dialogue link");
            }
            if (!rd_u16(r, &next_count)) return fail("truncated reply");
            if (s_next_used + next_count > GMP_MAX_NEXT)
                return fail("too many dialogue continuations");
            info->next_count = next_count;
            info->next = &s_next_pool[s_next_used];
            for (uint16_t ni = 0; ni < next_count; ++ni)
            {
                if (!rd_u32(r, &s_next_pool[s_next_used++]))
                    return fail("truncated dialogue continuation");
            }
            if (!rd_u32(r, &begin_uid) || !rd_u32(r, &end_uid))
                return fail("truncated reply script ids");
            info->begin_script = find_unit(begin_uid);
            info->end_script = find_unit(end_uid);
        }
    }
    s_topic_count = (int)topic_count;
    return true;
}

/* --- state -------------------------------------------------------------- */

static void reset_state(void)
{
    memset(s_states, 0, sizeof(s_states));
    for (int i = 0; i < s_quest_count; ++i)
    {
        GmpQuest* q = &s_quests[i];
        int locals = q->script ? q->script->local_count : 0;
        if (locals > GMP_MAX_VARIABLES) locals = GMP_MAX_VARIABLES;
        s_states[i].var_count = (uint8_t)locals;
        for (int v = 0; v < locals; ++v)
            s_states[i].vars[v] = script_value_int(0);
        s_states[i].stage = 0;
    }
    s_rng = 0x2545F491u;
    s_seconds_passed = 0.0f;
    s_game_hours = 12.0f;
    s_xp = 0;
    s_reputation_count = 0;
    s_pair_count = 0;
    memset(s_reputation, 0, sizeof(s_reputation));
    memset(s_pairs, 0, sizeof(s_pairs));
    memset(s_quest_timer, 0, sizeof(s_quest_timer));
    memset(s_info_said, 0, sizeof(s_info_said));
    memset(&s_dialogue, 0, sizeof(s_dialogue));
    s_dialogue_error[0] = '\0';
    s_save_ready = false;
}

bool gameplay_load(const char* path)
{
    gameplay_unload();
    FILE* f = fopen(path, "rb");
    if (!f) return fail("cannot open gameplay pack");
    if (fseek(f, 0, SEEK_END) != 0)
    {
        fclose(f);
        return fail("cannot size gameplay pack");
    }
    long size = ftell(f);
    if (size <= (long)GMP_HEADER_SIZE || size > 4 * 1024 * 1024)
    {
        fclose(f);
        return fail("gameplay pack has an impossible size");
    }
    rewind(f);
    s_pack = (uint8_t*)malloc((size_t)size);
    if (!s_pack)
    {
        fclose(f);
        return fail("out of memory for gameplay pack");
    }
    if (fread(s_pack, 1, (size_t)size, f) != (size_t)size)
    {
        fclose(f);
        free(s_pack);
        s_pack = NULL;
        return fail("short read on gameplay pack");
    }
    fclose(f);
    s_size = (size_t)size;
    s_pack_fingerprint = pack_hash(s_pack, s_size);
    Reader r = { s_pack, s_size };
    s_string_count = s_form_count = s_unit_count = s_quest_count = 0;
    s_stage_used = s_objective_used = 0;
    if (!read_pack(&r))
    {
        free(s_pack);
        s_pack = NULL;
        s_size = 0;
        return false;
    }
    s_loaded = true;
    reset_state();
    return true;
}

void gameplay_unload(void)
{
    free(s_pack);
    s_pack = NULL;
    s_size = 0;
    s_loaded = false;
    s_error[0] = '\0';
    s_pack_fingerprint = 0;
    s_string_count = s_form_count = s_unit_count = s_quest_count = 0;
    s_stage_used = s_objective_used = 0;
}

bool gameplay_loaded(void) { return s_loaded; }
const char* gameplay_error(void) { return s_error; }
const GmpWorld* gameplay_world(void) { return s_world; }

void gameplay_reset_state(void)
{
    if (s_loaded) reset_state();
}

void gameplay_set_world(const GmpWorld* world) { s_world = world; }

int gameplay_quest_count(void) { return s_quest_count; }

const GmpQuest* gameplay_quest_at(int index)
{
    if (index < 0 || index >= s_quest_count) return NULL;
    return &s_quests[index];
}

const GmpQuestState* gameplay_quest_state_at(int index)
{
    if (index < 0 || index >= s_quest_count) return NULL;
    return &s_states[index];
}

int gameplay_find_quest(uint32_t form)
{
    for (int i = 0; i < s_quest_count; ++i)
        if (s_quests[i].form == form) return i;
    return -1;
}

const GmpQuest* gameplay_find(uint32_t form)
{
    int index = gameplay_find_quest(form);
    return index >= 0 ? &s_quests[index] : NULL;
}

int gameplay_objective_ordinal(const GmpQuest* quest, uint32_t objective_index)
{
    if (!quest) return -1;
    for (int i = 0; i < quest->objective_count; ++i)
        if (quest->objectives[i].index == objective_index) return i;
    return -1;
}

/* --- script execution --------------------------------------------------- */

static bool host_load_member(void* user, uint32_t form, uint16_t var,
                             ScriptValue* out);
static bool host_store_member(void* user, uint32_t form, uint16_t var,
                              ScriptValue value);
static bool host_command(void* user, uint16_t command, uint32_t recv,
                         const ScriptValue* args, uint8_t argc,
                         ScriptValue* result);
static void host_diag(void* user, const char* message);

static const ScriptVmHost s_vm_host = {
    NULL, host_command, host_load_member, host_store_member, host_diag
};

typedef struct VmCtx
{
    RunCtx* run;
} VmCtx;

static bool run_unit(const GmpUnit* unit, RunCtx* ctx, ScriptValue* result)
{
    if (!unit || !(unit->flags & 1u) || !unit->code || unit->code_size == 0)
        return false;
    if (s_depth >= SCRIPT_VM_MAX_DEPTH)
    {
        if (s_world && s_world->notify)
            s_world->notify(s_world->user, "script_depth", ctx->self_form,
                            unit->uid, s_depth);
        return false;
    }
    ScriptVm vm;
    VmCtx vctx = { ctx };
    ScriptVmHost host = s_vm_host;
    host.user = &vctx;
    script_vm_init(&vm, &host, ctx->self_form, 0);

    ++s_depth;
    ScriptRunStatus status = script_vm_run(
        &vm, unit->code, unit->code_size, ctx->state ? ctx->state->vars : NULL,
        ctx->state ? ctx->state->var_count : 0, result);
    --s_depth;
    if (status != SCRIPT_RUN_OK && status != SCRIPT_RUN_RETURNED)
    {
        if (s_world && s_world->notify)
            s_world->notify(s_world->user, "script_failed", ctx->self_form,
                            unit->uid, (int32_t)status);
        return false;
    }
    return true;
}

static bool run_stage_script(GmpQuest* quest, GmpQuestState* state,
                             const GmpStage* stage)
{
    if (!stage || !stage->script) return true;
    RunCtx ctx = { quest, state, quest->form, s_depth };
    return run_unit(stage->script, &ctx, NULL);
}

/* --- host: member variables -------------------------------------------- */

static bool host_load_member(void* user, uint32_t form, uint16_t var,
                             ScriptValue* out)
{
    (void)user;
    int index = gameplay_find_quest(form);
    if (index < 0) return false;
    if (var >= s_states[index].var_count) return false;
    *out = s_states[index].vars[var];
    return true;
}

static bool host_store_member(void* user, uint32_t form, uint16_t var,
                              ScriptValue value)
{
    (void)user;
    int index = gameplay_find_quest(form);
    if (index < 0) return false;
    if (var >= s_states[index].var_count) return false;
    s_states[index].vars[var] = value;
    return true;
}

static void host_diag(void* user, const char* message)
{
    (void)user;
    if (s_world && s_world->notify && message)
        s_world->notify(s_world->user, "script_diag", 0, 0, 0);
}

/* --- host: helpers ------------------------------------------------------ */

static bool arg_form(const ScriptValue* args, uint8_t argc, int i,
                     uint32_t* out)
{
    if (i >= argc) return false;
    if (args[i].type == SCRIPT_VAL_FORM) { *out = args[i].u.form; return true; }
    if (args[i].type == SCRIPT_VAL_INT) { *out = (uint32_t)args[i].u.i; return true; }
    return false;
}

static bool arg_int(const ScriptValue* args, uint8_t argc, int i, int32_t* out)
{
    if (i >= argc) return false;
    if (args[i].type == SCRIPT_VAL_INT) { *out = args[i].u.i; return true; }
    if (args[i].type == SCRIPT_VAL_FLOAT) { *out = (int32_t)args[i].u.f; return true; }
    return false;
}

static bool arg_float(const ScriptValue* args, uint8_t argc, int i, float* out)
{
    if (i >= argc) return false;
    if (args[i].type == SCRIPT_VAL_INT) { *out = (float)args[i].u.i; return true; }
    if (args[i].type == SCRIPT_VAL_FLOAT) { *out = args[i].u.f; return true; }
    return false;
}

static void notify(const char* event, uint32_t a, uint32_t b, int32_t c)
{
    if (s_world && s_world->notify)
        s_world->notify(s_world->user, event, a, b, c);
}

/* The reference a command applies to: an explicit receiver, a first argument
 * (function form), or `fallback` (usually the player for inventory commands). */
static uint32_t target_form(uint32_t recv, uint32_t self, const ScriptValue* args,
                            uint8_t argc, uint32_t fallback)
{
    if (recv != 0 && recv != self) return recv;
    uint32_t form;
    if (arg_form(args, argc, 0, &form)) return form;
    if (fallback) return fallback;
    return self;
}

static GmpQuestState* state_for(uint32_t form)
{
    int index = gameplay_find_quest(form);
    return index >= 0 ? &s_states[index] : NULL;
}

static GmpQuest* quest_for(uint32_t form)
{
    int index = gameplay_find_quest(form);
    return index >= 0 ? &s_quests[index] : NULL;
}

/* --- host: commands ----------------------------------------------------- */

static bool cmd_set_stage(uint32_t recv, const ScriptValue* args, uint8_t argc,
                          ScriptValue* result)
{
    uint32_t form;
    int32_t stage;
    if (!arg_form(args, argc, 0, &form) || !arg_int(args, argc, 1, &stage))
        return false;
    if (stage < 0 || stage > 0xFFFF) return false;
    (void)recv;
    if (!quest_for(form)) return false;
    *result = script_value_int(gameplay_set_stage(form, (uint16_t)stage) ? 1 : 0);
    return true;
}

static bool cmd_quest_bit(uint32_t recv, const ScriptValue* args, uint8_t argc,
                          ScriptValue* result, int kind)
{
    uint32_t form;
    if (!arg_form(args, argc, 0, &form)) return false;
    (void)recv;
    if (!quest_for(form)) return false;
    if (kind == 0) *result = script_value_int((int32_t)gameplay_get_stage(form));
    else if (kind == 1)
    {
        int32_t stage;
        if (!arg_int(args, argc, 1, &stage)) return false;
        *result = script_value_int(gameplay_stage_done(form, (uint16_t)stage) ? 1 : 0);
    }
    else if (kind == 2) *result = script_value_int(gameplay_quest_running(form) ? 1 : 0);
    else *result = script_value_int(gameplay_quest_completed(form) ? 1 : 0);
    return true;
}

static bool cmd_objective(uint32_t recv, const ScriptValue* args, uint8_t argc,
                          ScriptValue* result, int kind)
{
    uint32_t form, objective;
    int32_t value = 1;
    int32_t index = 0;
    if (!arg_form(args, argc, 0, &form)) return false;
    if (!arg_int(args, argc, 1, &index) || index < 0) return false;
    objective = (uint32_t)index;
    if (argc >= 3 && !arg_int(args, argc, 2, &value)) return false;
    (void)recv;
    if (!quest_for(form)) return false;
    switch (kind)
    {
    case 0:
        *result = script_value_int(gameplay_set_objective_displayed(
            form, objective, value != 0) ? 1 : 0);
        break;
    case 1:
        *result = script_value_int(gameplay_set_objective_completed(
            form, objective, value != 0) ? 1 : 0);
        break;
    case 2:
        *result = script_value_int(gameplay_set_objective_failed(
            form, objective, value != 0) ? 1 : 0);
        break;
    case 3:
        *result = script_value_int(
            gameplay_objective_displayed(form, objective) ? 1 : 0);
        break;
    default:
        *result = script_value_int(
            gameplay_objective_completed(form, objective) ? 1 : 0);
        break;
    }
    return true;
}

static bool cmd_item(uint32_t recv, uint32_t self, const ScriptValue* args,
                     uint8_t argc, ScriptValue* result, int kind)
{
    uint32_t item;
    int32_t count = 1;
    if (!arg_form(args, argc, 0, &item)) return false;
    if ((kind == 0 || kind == 1) && !arg_int(args, argc, 1, &count))
        return false;
    if (!s_world) return false;
    uint32_t owner = target_form(recv, self, NULL, 0, 0x00000014u);
    if (owner == 0) owner = 0x00000014u;
    switch (kind)
    {
    case 0:
        if (!s_world->item_add) return false;
        *result = script_value_int(
            s_world->item_add(s_world->user, owner, item, count) ? 1 : 0);
        return true;
    case 1:
        if (!s_world->item_remove) return false;
        *result = script_value_int(
            s_world->item_remove(s_world->user, owner, item,
                                 count == 0 ? -1 : count) ? 1 : 0);
        return true;
    case 2:
        if (!s_world->item_equip) return false;
        *result = script_value_int(
            s_world->item_equip(s_world->user, owner, item) ? 1 : 0);
        return true;
    default:
        if (!s_world->item_count) return false;
        {
            int32_t n = 0;
            if (!s_world->item_count(s_world->user, owner, item, &n))
                return false;
            *result = script_value_int(n);
        }
        return true;
    }
}

static bool cmd_ref_bool(uint32_t recv, uint32_t self, const ScriptValue* args,
                         uint8_t argc, ScriptValue* result, int kind)
{
    uint32_t target = target_form(recv, self, args, argc, 0);
    if (!s_world) return false;
    switch (kind)
    {
    case 0:  /* GetDead */
        if (!s_world->ref_get_dead) return false;
        {
            bool dead = false;
            if (!s_world->ref_get_dead(s_world->user, target, &dead))
                return false;
            *result = script_value_int(dead ? 1 : 0);
        }
        return true;
    case 1:  /* Enable */
        if (!s_world->ref_set_enabled) return false;
        *result = script_value_int(
            s_world->ref_set_enabled(s_world->user, target, true) ? 1 : 0);
        return true;
    case 2:  /* Disable */
        if (!s_world->ref_set_enabled) return false;
        *result = script_value_int(
            s_world->ref_set_enabled(s_world->user, target, false) ? 1 : 0);
        return true;
    case 3:  /* Kill */
        if (!s_world->ref_kill) return false;
        *result = script_value_int(s_world->ref_kill(s_world->user, target) ? 1 : 0);
        return true;
    case 4:  /* IsInCombat */
        if (!s_world->ref_in_combat) return false;
        *result = script_value_int(
            s_world->ref_in_combat(s_world->user, target) ? 1 : 0);
        return true;
    case 5:  /* GetLocked */
        if (!s_world->ref_get_locked) return false;
        *result = script_value_int(
            s_world->ref_get_locked(s_world->user, target) ? 1 : 0);
        return true;
    case 6:  /* Unlock */
        if (!s_world->ref_unlock) return false;
        *result = script_value_int(
            s_world->ref_unlock(s_world->user, target) ? 1 : 0);
        return true;
    default:
        return false;
    }
}

static bool host_command(void* user, uint16_t command, uint32_t recv,
                         const ScriptValue* args, uint8_t argc,
                         ScriptValue* result)
{
    VmCtx* vctx = (VmCtx*)user;
    RunCtx* run = vctx ? vctx->run : NULL;
    uint32_t self = run ? run->self_form : 0;
    *result = script_value_int(0);
    if (command >= SCRIPT_CMD_COUNT) return false;
    if (argc < SCRIPT_COMMANDS[command].min_args ||
        argc > SCRIPT_COMMANDS[command].max_args)
        return false;

    switch ((ScriptCommandId)command)
    {
    case SCRIPT_CMD_SET_STAGE:
        return cmd_set_stage(recv, args, argc, result);
    case SCRIPT_CMD_GET_STAGE:
        return cmd_quest_bit(recv, args, argc, result, 0);
    case SCRIPT_CMD_GET_STAGE_DONE:
        return cmd_quest_bit(recv, args, argc, result, 1);
    case SCRIPT_CMD_IS_QUEST_RUNNING:
    case SCRIPT_CMD_GET_QUEST_RUNNING:
        return cmd_quest_bit(recv, args, argc, result, 2);
    case SCRIPT_CMD_GET_QUEST_COMPLETED:
        return cmd_quest_bit(recv, args, argc, result, 3);
    case SCRIPT_CMD_START_QUEST:
    {
        uint32_t form;
        if (!arg_form(args, argc, 0, &form) || !quest_for(form)) return false;
        *result = script_value_int(gameplay_start_quest(form) ? 1 : 0);
        return true;
    }
    case SCRIPT_CMD_STOP_QUEST:
    {
        uint32_t form;
        if (!arg_form(args, argc, 0, &form) || !quest_for(form)) return false;
        *result = script_value_int(gameplay_stop_quest(form) ? 1 : 0);
        return true;
    }
    case SCRIPT_CMD_COMPLETE_QUEST:
    {
        uint32_t form;
        if (!arg_form(args, argc, 0, &form) || !quest_for(form)) return false;
        *result = script_value_int(gameplay_complete_quest(form) ? 1 : 0);
        return true;
    }
    case SCRIPT_CMD_COMPLETE_ALL_OBJECTIVES:
    {
        uint32_t form;
        if (!arg_form(args, argc, 0, &form)) return false;
        GmpQuest* q = quest_for(form);
        GmpQuestState* st = state_for(form);
        if (!q || !st) return false;
        for (int i = 0; i < q->objective_count && i < 32; ++i)
        {
            st->objectives_completed |= (1u << i);
            st->objectives_displayed |= (1u << i);
        }
        *result = script_value_int(1);
        return true;
    }
    case SCRIPT_CMD_FORCE_ACTIVE_QUEST:
    {
        uint32_t form;
        if (!arg_form(args, argc, 0, &form) || !quest_for(form)) return false;
        notify("ForceActiveQuest", form, 0, 0);
        *result = script_value_int(1);
        return true;
    }
    case SCRIPT_CMD_SET_OBJECTIVE_DISPLAYED:
        return cmd_objective(recv, args, argc, result, 0);
    case SCRIPT_CMD_SET_OBJECTIVE_COMPLETED:
        return cmd_objective(recv, args, argc, result, 1);
    case SCRIPT_CMD_SET_OBJECTIVE_FAILED:
        return cmd_objective(recv, args, argc, result, 2);
    case SCRIPT_CMD_GET_OBJECTIVE_DISPLAYED:
        return cmd_objective(recv, args, argc, result, 3);
    case SCRIPT_CMD_GET_OBJECTIVE_COMPLETED:
        return cmd_objective(recv, args, argc, result, 4);
    case SCRIPT_CMD_ADD_ITEM:
        return cmd_item(recv, self, args, argc, result, 0);
    case SCRIPT_CMD_REMOVE_ITEM:
        return cmd_item(recv, self, args, argc, result, 1);
    case SCRIPT_CMD_EQUIP_ITEM:
        return cmd_item(recv, self, args, argc, result, 2);
    case SCRIPT_CMD_GET_ITEM_COUNT:
        return cmd_item(recv, self, args, argc, result, 3);
    case SCRIPT_CMD_GET_DEAD:
        return cmd_ref_bool(recv, self, args, argc, result, 0);
    case SCRIPT_CMD_ENABLE:
        return cmd_ref_bool(recv, self, args, argc, result, 1);
    case SCRIPT_CMD_DISABLE:
        return cmd_ref_bool(recv, self, args, argc, result, 2);
    case SCRIPT_CMD_KILL:
        return cmd_ref_bool(recv, self, args, argc, result, 3);
    case SCRIPT_CMD_IS_IN_COMBAT:
        return cmd_ref_bool(recv, self, args, argc, result, 4);
    case SCRIPT_CMD_GET_LOCKED:
        return cmd_ref_bool(recv, self, args, argc, result, 5);
    case SCRIPT_CMD_UNLOCK:
        return cmd_ref_bool(recv, self, args, argc, result, 6);

    case SCRIPT_CMD_MOVE_TO:
    {
        uint32_t target;
        if (!arg_form(args, argc, 0, &target) || !s_world ||
            !s_world->ref_move_to)
            return false;
        uint32_t form = target_form(recv, self, NULL, 0, 0);
        *result = script_value_int(
            s_world->ref_move_to(s_world->user, form, target) ? 1 : 0);
        return true;
    }
    case SCRIPT_CMD_SET_RESTRAINED:
    {
        int32_t value;
        if (!arg_int(args, argc, 0, &value) || !s_world ||
            !s_world->ref_set_restrained)
            return false;
        uint32_t form = target_form(recv, self, NULL, 0, 0);
        *result = script_value_int(
            s_world->ref_set_restrained(s_world->user, form, value != 0) ? 1 : 0);
        return true;
    }
    case SCRIPT_CMD_SET_OPEN_STATE:
    {
        int32_t value;
        if (!arg_int(args, argc, 0, &value) || !s_world ||
            !s_world->ref_set_open_state)
            return false;
        uint32_t form = target_form(recv, self, NULL, 0, 0);
        *result = script_value_int(
            s_world->ref_set_open_state(s_world->user, form, value) ? 1 : 0);
        return true;
    }
    case SCRIPT_CMD_SET_SCALE:
    {
        float value;
        if (!arg_float(args, argc, 0, &value) || !s_world ||
            !s_world->ref_set_scale)
            return false;
        uint32_t form = target_form(recv, self, NULL, 0, 0);
        *result = script_value_int(
            s_world->ref_set_scale(s_world->user, form, value) ? 1 : 0);
        return true;
    }
    case SCRIPT_CMD_GET_SCALE:
    {
        if (!s_world || !s_world->ref_get_scale) return false;
        uint32_t form = target_form(recv, self, NULL, 0, 0);
        float value = 1.0f;
        if (!s_world->ref_get_scale(s_world->user, form, &value)) return false;
        *result = script_value_float(value);
        return true;
    }
    case SCRIPT_CMD_GET_SELF:
        *result = script_value_form(self);
        return true;
    case SCRIPT_CMD_GET_ACTION_REF:
        if (!s_world || !s_world->ref_action_ref) return false;
        *result = script_value_form(s_world->ref_action_ref(s_world->user));
        return true;
    case SCRIPT_CMD_IS_ACTION_REF:
    {
        uint32_t form;
        if (!arg_form(args, argc, 0, &form) || !s_world ||
            !s_world->ref_action_ref)
            return false;
        *result = script_value_int(
            s_world->ref_action_ref(s_world->user) == form ? 1 : 0);
        return true;
    }
    case SCRIPT_CMD_GET_IS_ID:
    {
        uint32_t expected;
        if (!arg_form(args, argc, 0, &expected) || !s_world ||
            !s_world->ref_base_form)
            return false;
        uint32_t form = target_form(recv, self, NULL, 0, 0);
        uint32_t base = 0;
        if (!s_world->ref_base_form(s_world->user, form, &base)) return false;
        *result = script_value_int(base == expected ? 1 : 0);
        return true;
    }
    case SCRIPT_CMD_GET_IN_CELL:
    {
        uint32_t cell;
        if (!arg_form(args, argc, 0, &cell) || !s_world ||
            !s_world->ref_in_cell)
            return false;
        uint32_t form = target_form(recv, self, NULL, 0, 0);
        *result = script_value_int(
            s_world->ref_in_cell(s_world->user, form, cell) ? 1 : 0);
        return true;
    }
    case SCRIPT_CMD_GET_DISTANCE:
    {
        if (!s_world || !s_world->ref_distance) return false;
        uint32_t from = target_form(recv, self, NULL, 0, 0);
        uint32_t to;
        if (!arg_form(args, argc, 0, &to)) return false;
        float distance = 0.0f;
        if (!s_world->ref_distance(s_world->user, from, to, &distance))
            return false;
        *result = script_value_float(distance);
        return true;
    }
    case SCRIPT_CMD_START_COMBAT:
    {
        uint32_t target;
        if (!arg_form(args, argc, 0, &target) || !s_world ||
            !s_world->ref_start_combat)
            return false;
        uint32_t form = target_form(recv, self, NULL, 0, 0);
        *result = script_value_int(
            s_world->ref_start_combat(s_world->user, form, target) ? 1 : 0);
        return true;
    }
    case SCRIPT_CMD_SET_ACTOR_VALUE:
    case SCRIPT_CMD_SET_ACTOR_VALUE_LONG:
    case SCRIPT_CMD_DAMAGE_ACTOR_VALUE:
    case SCRIPT_CMD_RESTORE_ACTOR_VALUE:
    {
        int32_t value;
        float amount;
        if (!arg_int(args, argc, 0, &value) ||
            !arg_float(args, argc, 1, &amount) || !s_world ||
            !s_world->ref_set_actor_value)
            return false;
        uint32_t form = target_form(recv, self, NULL, 0, 0);
        if (command == SCRIPT_CMD_DAMAGE_ACTOR_VALUE) amount = -amount;
        *result = script_value_int(
            s_world->ref_set_actor_value(s_world->user, form, value, amount)
                ? 1 : 0);
        return true;
    }
    case SCRIPT_CMD_GET_ACTOR_VALUE:
    case SCRIPT_CMD_GET_ACTOR_VALUE_LONG:
    {
        int32_t value;
        if (!arg_int(args, argc, 0, &value) || !s_world ||
            !s_world->ref_get_actor_value)
            return false;
        uint32_t form = target_form(recv, self, NULL, 0, 0);
        float out = 0.0f;
        if (!s_world->ref_get_actor_value(s_world->user, form, value, &out))
            return false;
        *result = script_value_float(out);
        return true;
    }
    case SCRIPT_CMD_GET_HEALTH_PERCENTAGE:
    case SCRIPT_CMD_SET_HEALTH_PERCENTAGE:
        /* Needs both current and maximum health; the world interface exposes
         * actor values only, so this is refused rather than approximated. */
        return false;

    case SCRIPT_CMD_SET_ENEMY:
    case SCRIPT_CMD_SET_ALLY:
    {
        uint32_t a, b;
        if (!arg_form(args, argc, 0, &a) || !arg_form(args, argc, 1, &b))
            return false;
        if (s_pair_count < GMP_MAX_FACTION_PAIRS)
        {
            GmpFactionPair* pair = &s_pairs[s_pair_count++];
            pair->a = a;
            pair->b = b;
            pair->enemy = command == SCRIPT_CMD_SET_ENEMY;
            pair->ally = command == SCRIPT_CMD_SET_ALLY;
        }
        notify(command == SCRIPT_CMD_SET_ENEMY ? "SetEnemy" : "SetAlly",
               a, b, argc >= 4 ? 1 : 0);
        *result = script_value_int(1);
        return true;
    }
    case SCRIPT_CMD_REMOVE_FROM_FACTION:
    case SCRIPT_CMD_ADD_TO_FACTION:
    {
        uint32_t faction;
        if (!arg_form(args, argc, 0, &faction)) return false;
        uint32_t form = target_form(recv, self, NULL, 0, 0);
        notify(command == SCRIPT_CMD_REMOVE_FROM_FACTION
                   ? "RemoveFromFaction" : "AddToFaction", form, faction, 0);
        *result = script_value_int(1);
        return true;
    }
    case SCRIPT_CMD_SET_CELL_OWNERSHIP:
    {
        uint32_t cell;
        if (!arg_form(args, argc, 0, &cell)) return false;
        notify("SetCellOwnership", cell, 0, 0);
        *result = script_value_int(1);
        return true;
    }
    case SCRIPT_CMD_ADD_REPUTATION:
    {
        uint32_t faction;
        int32_t value;
        if (!arg_form(args, argc, 0, &faction) || !arg_int(args, argc, 1, &value))
            return false;
        for (int i = 0; i < s_reputation_count; ++i)
        {
            if (s_reputation[i].faction == faction)
            {
                s_reputation[i].value += value;
                *result = script_value_int(1);
                return true;
            }
        }
        if (s_reputation_count >= GMP_MAX_REPUTATION) return false;
        s_reputation[s_reputation_count].faction = faction;
        s_reputation[s_reputation_count].value = value;
        ++s_reputation_count;
        *result = script_value_int(1);
        return true;
    }
    case SCRIPT_CMD_GET_REPUTATION:
    {
        uint32_t faction;
        if (!arg_form(args, argc, 0, &faction)) return false;
        *result = script_value_int(0);
        for (int i = 0; i < s_reputation_count; ++i)
            if (s_reputation[i].faction == faction)
                *result = script_value_int(s_reputation[i].value);
        return true;
    }
    case SCRIPT_CMD_GET_FACTION_RANK:
        /* Ranks belong to the faction system, which is not implemented. */
        return false;

    case SCRIPT_CMD_REWARD_XP:
    {
        int32_t amount;
        if (!arg_int(args, argc, 0, &amount)) return false;
        s_xp += amount;
        notify("RewardXP", 0, 0, amount);
        *result = script_value_int(1);
        return true;
    }
    case SCRIPT_CMD_SHOW_MESSAGE:
    case SCRIPT_CMD_MESSAGE_BOX:
    case SCRIPT_CMD_PLAY_SOUND:
    case SCRIPT_CMD_PLAY_IDLE:
    case SCRIPT_CMD_PLAY_GROUP:
    case SCRIPT_CMD_ADD_SCRIPT_PACKAGE:
    case SCRIPT_CMD_REMOVE_SCRIPT_PACKAGE:
    case SCRIPT_CMD_APPLY_IMAGE_SPACE_MODIFIER:
    case SCRIPT_CMD_REMOVE_IMAGE_SPACE_MODIFIER:
    case SCRIPT_CMD_START_CONVERSATION:
    case SCRIPT_CMD_SAY_TO:
    case SCRIPT_CMD_MARK_FOR_DELETE:
    case SCRIPT_CMD_SET_DESTROYED:
    case SCRIPT_CMD_SET_UNCONSCIOUS:
    case SCRIPT_CMD_SET_PLAYER_TEAMMATE:
    case SCRIPT_CMD_SET_IGNORE_FRIENDLY_HITS:
    case SCRIPT_CMD_RESET_AI:
    case SCRIPT_CMD_EVP:
    {
        /* Accepted and traced, but this build has no AI packages, audio,
         * image-space or menu to act on.  The matrix marks these as no-ops. */
        uint32_t a = 0, b = 0;
        arg_form(args, argc, 0, &a);
        arg_form(args, argc, 1, &b);
        notify(SCRIPT_COMMANDS[command].name, a, b, argc);
        *result = script_value_int(1);
        return true;
    }
    case SCRIPT_CMD_GET_DESTROYED:
    case SCRIPT_CMD_GET_PLAYER_TEAMMATE:
        return false;

    case SCRIPT_CMD_GET_RANDOM_PERCENT:
        s_rng = s_rng * 1664525u + 1013904223u;
        *result = script_value_int((int32_t)((s_rng >> 16) % 100u));
        return true;
    case SCRIPT_CMD_GET_SECONDS_PASSED:
        *result = script_value_float(s_seconds_passed);
        return true;
    case SCRIPT_CMD_GAME_HOUR:
        *result = script_value_float(s_game_hours - floorf(s_game_hours / 24.0f) * 24.0f);
        return true;
    case SCRIPT_CMD_GAME_DAYS_PASSED:
        *result = script_value_float(floorf(s_game_hours / 24.0f));
        return true;
    case SCRIPT_CMD_GET_CURRENT_TIME:
        *result = script_value_float(s_game_hours - floorf(s_game_hours / 24.0f) * 24.0f);
        return true;
    case SCRIPT_CMD_SET_QUEST_DELAY:
    {
        uint32_t form;
        float delay;
        if (!arg_form(args, argc, 0, &form) || !arg_float(args, argc, 1, &delay))
            return false;
        notify("SetQuestDelay", form, 0, (int32_t)(delay * 100.0f));
        *result = script_value_int(1);
        return true;
    }
    case SCRIPT_CMD_GET_BUTTON_PRESSED:
        /* No message box is open; the game returns -1 in that state. */
        *result = script_value_int(-1);
        return true;
    default:
        return false;
    }
}

/* --- conditions --------------------------------------------------------- */

typedef enum GmpVerdict
{
    GMP_COND_FALSE = 0,
    GMP_COND_TRUE = 1,
    GMP_COND_UNKNOWN = 2
} GmpVerdict;

typedef struct GmpEval
{
    uint32_t self_ref;
    uint32_t self_base;
    uint32_t target_ref;
    uint32_t player_ref;
} GmpEval;

static bool cond_decode(const uint8_t* raw, uint8_t* flags, float* value,
                        uint16_t* function, uint32_t* p1, uint32_t* p2,
                        int32_t* run_on, uint32_t* run_ref)
{
    *flags = raw[0];
    memcpy(value, raw + 4, 4);
    memcpy(function, raw + 8, 2);
    memcpy(p1, raw + 12, 4);
    memcpy(p2, raw + 16, 4);
    memcpy(run_on, raw + 20, 4);
    memcpy(run_ref, raw + 24, 4);
    return true;
}

static bool subject_base(uint32_t form, uint32_t* out)
{
    if (!s_world || !s_world->ref_base_form) return false;
    return s_world->ref_base_form(s_world->user, form, out) && *out != 0;
}

static GmpVerdict eval_condition_raw(const uint8_t* raw, const GmpEval* ctx)
{
    uint8_t flags;
    float value;
    uint16_t function;
    uint32_t p1, p2, run_ref;
    int32_t run_on;
    cond_decode(raw, &flags, &value, &function, &p1, &p2, &run_on, &run_ref);

    if (flags & 0x04u)   /* USE_GLOBAL: the right-hand side is a GLOB FormID */
        return GMP_COND_UNKNOWN;
    uint8_t op = (uint8_t)((flags >> 5) & 0x07);
    if (op > 5) return GMP_COND_UNKNOWN;

    uint32_t subject = 0;
    switch (run_on)
    {
    case 0: subject = ctx->self_ref; break;
    case 1: subject = ctx->target_ref; break;
    case 2: subject = run_ref; break;
    default: subject = 0; break;
    }

    double left = 0.0;
    bool have = false;
    switch (function)
    {
    case 72:   /* GetIsID: subject's base form */
    {
        uint32_t base = 0;
        if (subject && subject_base(subject, &base))
        {
            left = base == p1 ? 1.0 : 0.0;
            have = true;
        }
        break;
    }
    case 46:   /* GetDead */
        if (subject && s_world && s_world->ref_get_dead)
        {
            bool dead = false;
            if (s_world->ref_get_dead(s_world->user, subject, &dead))
            {
                left = dead ? 1.0 : 0.0;
                have = true;
            }
        }
        break;
    case 47:   /* GetItemCount */
        if (subject && s_world && s_world->item_count)
        {
            int32_t count = 0;
            if (s_world->item_count(s_world->user, subject, p1, &count))
            {
                left = (double)count;
                have = true;
            }
        }
        break;
    case 71:   /* InFaction */
        if (subject && s_world && s_world->ref_in_faction)
        {
            left = s_world->ref_in_faction(s_world->user, subject, p1)
                       ? 1.0 : 0.0;
            have = true;
        }
        break;
    case 427:  /* GetIsVoiceType */
    {
        uint32_t base = subject;
        uint32_t ref_base = 0;
        if (subject_base(subject, &ref_base)) base = ref_base;
        uint32_t voice = 0;
        for (int i = 0; i < s_form_count; ++i)
            if (s_forms[i].form == base) { voice = s_forms[i].voice; break; }
        if (voice == 0 && s_world && s_world->ref_voice_type)
            s_world->ref_voice_type(s_world->user, subject, &voice);
        if (voice != 0)
        {
            left = voice == p1 ? 1.0 : 0.0;
            have = true;
        }
        break;
    }
    case 67:   /* GetInCell */
        if (subject && s_world && s_world->ref_in_cell)
        {
            left = s_world->ref_in_cell(s_world->user, subject, p1)
                       ? 1.0 : 0.0;
            have = true;
        }
        break;
    case 58:   /* GetStage(quest) */
        if (gameplay_find_quest(p1))
        {
            left = (double)gameplay_get_stage(p1);
            have = true;
        }
        break;
    case 59:   /* GetStageDone(quest, stage) */
        if (gameplay_find_quest(p1))
        {
            left = gameplay_stage_done(p1, (uint16_t)p2) ? 1.0 : 0.0;
            have = true;
        }
        break;
    case 79:   /* GetObjectiveCompleted(quest, objective) */
        if (gameplay_find_quest(p1))
        {
            const GmpQuest* q = gameplay_find(p1);
            if (gameplay_objective_ordinal(q, p2) >= 0)
            {
                left = gameplay_objective_completed(p1, p2) ? 1.0 : 0.0;
                have = true;
            }
        }
        break;
    case 420:  /* GetObjectiveFailed(quest, objective) */
        if (gameplay_find_quest(p1))
        {
            const GmpQuest* q = gameplay_find(p1);
            if (gameplay_objective_ordinal(q, p2) >= 0)
            {
                left = gameplay_objective_failed(p1, p2) ? 1.0 : 0.0;
                have = true;
            }
        }
        break;
    case 421:  /* GetObjectiveDisplayed(quest, objective) */
        if (gameplay_find_quest(p1))
        {
            const GmpQuest* q = gameplay_find(p1);
            if (gameplay_objective_ordinal(q, p2) >= 0)
            {
                left = gameplay_objective_displayed(p1, p2) ? 1.0 : 0.0;
                have = true;
            }
        }
        break;
    case 575:  /* GetReputation(REPU record) */
        left = (double)gameplay_reputation(p1);
        have = true;
        break;
    default:
        /* 74 (global value) needs a globals table the pack does not carry;
         * the rest are not identified from data.  Unknown must not pass. */
        return GMP_COND_UNKNOWN;
    }
    if (!have) return GMP_COND_UNKNOWN;

    double right = (double)value;
    bool result;
    switch (op)
    {
    case 0: result = left == right; break;
    case 1: result = left != right; break;
    case 2: result = left > right; break;
    case 3: result = left >= right; break;
    case 4: result = left < right; break;
    default: result = left <= right; break;
    }
    return result ? GMP_COND_TRUE : GMP_COND_FALSE;
}

static GmpVerdict eval_conditions(const uint8_t* conds, uint16_t count,
                                  const GmpEval* ctx)
{
    GmpVerdict group[16];
    int group_len = 0;
    bool in_group = false;
    bool saw_unknown = false;
    for (uint16_t i = 0; i < count; ++i)
    {
        const uint8_t* raw = conds + (size_t)i * 28u;
        GmpVerdict verdict = eval_condition_raw(raw, ctx);
        bool is_or = (raw[0] & 0x01u) != 0;
        if (!in_group)
        {
            if (is_or)
            {
                in_group = true;
                group_len = 0;
                group[group_len++] = verdict;
            }
            else
            {
                if (verdict == GMP_COND_FALSE) return GMP_COND_FALSE;
                if (verdict == GMP_COND_UNKNOWN) saw_unknown = true;
            }
        }
        else
        {
            if (group_len < (int)(sizeof(group) / sizeof(group[0])))
                group[group_len++] = verdict;
            if (!is_or)
            {
                bool any_true = false;
                bool any_unknown = false;
                for (int g = 0; g < group_len; ++g)
                {
                    if (group[g] == GMP_COND_TRUE) any_true = true;
                    if (group[g] == GMP_COND_UNKNOWN) any_unknown = true;
                }
                if (!any_true)
                {
                    if (any_unknown) saw_unknown = true;
                    else return GMP_COND_FALSE;
                }
                in_group = false;
                group_len = 0;
            }
        }
    }
    if (in_group)
    {
        bool any_true = false;
        bool any_unknown = false;
        for (int g = 0; g < group_len; ++g)
        {
            if (group[g] == GMP_COND_TRUE) any_true = true;
            if (group[g] == GMP_COND_UNKNOWN) any_unknown = true;
        }
        if (!any_true)
        {
            if (any_unknown) saw_unknown = true;
            else return GMP_COND_FALSE;
        }
    }
    return saw_unknown ? GMP_COND_UNKNOWN : GMP_COND_TRUE;
}

/* --- dialogue ----------------------------------------------------------- */

static int info_ordinal(const GmpInfo* info)
{
    if (!info) return -1;
    return (int)(info - s_infos);
}

static bool info_was_said(const GmpInfo* info)
{
    int index = info_ordinal(info);
    if (index < 0) return false;
    return (s_info_said[index >> 5] & (1u << (index & 31))) != 0;
}

static void mark_info_said(const GmpInfo* info)
{
    int index = info_ordinal(info);
    if (index < 0) return;
    s_info_said[index >> 5] |= 1u << (index & 31);
}

static const GmpTopic* find_topic(uint32_t form)
{
    for (int i = 0; i < s_topic_count; ++i)
        if (s_topics[i].form == form) return &s_topics[i];
    return NULL;
}

static const GmpInfo* find_info(uint32_t form)
{
    for (int i = 0; i < s_info_count; ++i)
        if (s_infos[i].form == form) return &s_infos[i];
    return NULL;
}

static void eval_context(const GmpDialogueInternal* d, GmpEval* ctx)
{
    ctx->self_ref = d->speaker_ref;
    ctx->self_base = d->speaker_base;
    ctx->target_ref = d->player_ref;
    ctx->player_ref = d->player_ref;
}

static bool info_available(const GmpInfo* info, const GmpEval* ctx)
{
    if (!info || info->response_count == 0) return false;
    if (info->once && info_was_said(info)) return false;
    if (info->speaker && ctx->self_base && info->speaker != ctx->self_base)
        return false;
    return eval_conditions(info->conditions, info->condition_count, ctx)
           == GMP_COND_TRUE;
}

static const GmpInfo* topic_first_available(const GmpTopic* topic,
                                            const GmpEval* ctx)
{
    if (!topic) return NULL;
    for (int i = 0; i < topic->info_count; ++i)
        if (info_available(&topic->infos[i], ctx)) return &topic->infos[i];
    return NULL;
}

static void run_info_script(const GmpInfo* info, const GmpUnit* unit)
{
    if (!unit) return;
    GmpQuest* quest = quest_for(info->quest);
    GmpQuestState* state = state_for(info->quest);
    RunCtx ctx = { quest, state, s_dialogue.speaker_ref, s_depth };
    if (!run_unit(unit, &ctx, NULL))
    {
        snprintf(s_dialogue_error, sizeof s_dialogue_error,
                 "SCRIPT %.24s FAILED", unit->label ? unit->label : "INFO");
        if (s_world && s_world->notify)
            s_world->notify(s_world->user, "DialogueScriptFailed",
                            s_dialogue.speaker_ref, unit->uid, 0);
    }
}

static void play_info(const GmpInfo* info)
{
    s_dialogue.info = info;
    s_dialogue.response = 0;
    s_dialogue.end_script_ran = false;
    s_dialogue.awaiting_choice = false;
    s_dialogue.choice_count = 0;
    if (info->once) mark_info_said(info);
    run_info_script(info, info->begin_script);
}

bool gameplay_dialogue_begin(uint32_t speaker_ref, uint32_t speaker_base,
                             uint32_t player_ref)
{
    memset(&s_dialogue, 0, sizeof(s_dialogue));
    s_dialogue_error[0] = '\0';
    if (!s_loaded || s_topic_count == 0) return false;
    s_dialogue.speaker_ref = speaker_ref;
    s_dialogue.speaker_base = speaker_base;
    s_dialogue.player_ref = player_ref ? player_ref : 0x00000014u;
    GmpEval ctx;
    eval_context(&s_dialogue, &ctx);
    const GmpTopic* greeting = find_topic(0x000000C8u);
    const GmpInfo* info = topic_first_available(greeting, &ctx);
    if (!info)
    {
        s_dialogue.ended = true;
        return false;
    }
    play_info(info);
    s_dialogue.active = true;
    return true;
}

bool gameplay_dialogue_active(void) { return s_dialogue.active; }
bool gameplay_dialogue_ended(void) { return s_dialogue.ended; }

bool gameplay_has_dialogue_for(uint32_t base_form)
{
    if (base_form == 0) return false;
    for (int i = 0; i < s_info_count; ++i)
    {
        const GmpInfo* info = &s_infos[i];
        if (info->speaker == base_form) return true;
        for (int c = 0; c < info->condition_count; ++c)
        {
            const uint8_t* raw = info->conditions + (size_t)c * 28u;
            uint16_t function;
            uint32_t p1;
            memcpy(&function, raw + 8, 2);
            memcpy(&p1, raw + 12, 4);
            if (function == 72 && p1 == base_form) return true;
        }
    }
    return false;
}

bool gameplay_dialogue_begin_at(uint32_t info_form, uint32_t speaker_ref,
                                uint32_t speaker_base, uint32_t player_ref)
{
    memset(&s_dialogue, 0, sizeof(s_dialogue));
    if (!s_loaded) return false;
    const GmpInfo* info = find_info(info_form);
    if (!info || info->response_count == 0) return false;
    s_dialogue.speaker_ref = speaker_ref;
    s_dialogue.speaker_base = speaker_base;
    s_dialogue.player_ref = player_ref ? player_ref : 0x00000014u;
    play_info(info);
    s_dialogue.active = true;
    return true;
}

const char* gameplay_dialogue_line(void)
{
    const GmpInfo* info = s_dialogue.info;
    if (!s_dialogue.active || !info) return "";
    if (s_dialogue.response < 0 || s_dialogue.response >= info->response_count)
        return "";
    return info->responses[s_dialogue.response];
}

uint32_t gameplay_dialogue_info_form(void)
{
    return s_dialogue.active && s_dialogue.info ? s_dialogue.info->form : 0;
}

int gameplay_dialogue_response_index(void)
{
    return s_dialogue.active && s_dialogue.info ? s_dialogue.response : -1;
}

static void build_choices_from(const GmpInfo* info)
{
    GmpEval ctx;
    eval_context(&s_dialogue, &ctx);
    s_dialogue.choice_count = 0;
    if (!info) return;
    for (int i = 0; i < info->link_count &&
                    s_dialogue.choice_count < GMP_DIALOGUE_CHOICES; ++i)
    {
        const GmpTopic* topic = find_topic(info->links[i]);
        const GmpInfo* reply = topic_first_available(topic, &ctx);
        if (!reply) continue;
        bool duplicate = false;
        for (int c = 0; c < s_dialogue.choice_count; ++c)
            if (s_dialogue.choice_info[c] == reply) duplicate = true;
        if (duplicate) continue;
        s_dialogue.choice_topic[s_dialogue.choice_count] = topic;
        s_dialogue.choice_info[s_dialogue.choice_count] = reply;
        ++s_dialogue.choice_count;
    }
    s_dialogue.awaiting_choice = s_dialogue.choice_count > 0;
}

bool gameplay_dialogue_advance(void)
{
    if (!s_dialogue.active) return false;
    const GmpInfo* info = s_dialogue.info;
    if (!info) return false;
    if (s_dialogue.awaiting_choice)
        return s_dialogue.choice_count > 0;   /* the player must pick */
    if (s_dialogue.response + 1 < info->response_count)
    {
        ++s_dialogue.response;
        return true;
    }
    if (!s_dialogue.end_script_ran)
    {
        s_dialogue.end_script_ran = true;
        run_info_script(info, info->end_script);
    }
    for (int i = 0; i < info->next_count; ++i)
    {
        const GmpInfo* next = find_info(info->next[i]);
        GmpEval ctx;
        eval_context(&s_dialogue, &ctx);
        if (info_available(next, &ctx))
        {
            play_info(next);
            return true;
        }
    }
    build_choices_from(info);
    if (s_dialogue.choice_count == 0)
    {
        s_dialogue.active = false;
        s_dialogue.ended = true;
        return false;
    }
    return true;
}

int gameplay_dialogue_choice_count(void)
{
    return s_dialogue.active && s_dialogue.awaiting_choice
               ? s_dialogue.choice_count : 0;
}

const char* gameplay_dialogue_choice(int index)
{
    if (!s_dialogue.active || !s_dialogue.awaiting_choice || index < 0 ||
        index >= s_dialogue.choice_count)
        return "";
    const GmpTopic* topic = s_dialogue.choice_topic[index];
    if (topic && topic->prompt && topic->prompt[0])
        return topic->prompt;
    const GmpInfo* info = s_dialogue.choice_info[index];
    return info && info->response_count ? info->responses[0] : "";
}

bool gameplay_dialogue_choose(int index)
{
    if (!s_dialogue.active || !s_dialogue.awaiting_choice)
        return false;
    if (index < 0 || index >= s_dialogue.choice_count) return false;
    const GmpInfo* info = s_dialogue.choice_info[index];
    if (!info) return false;
    play_info(info);
    return true;
}

void gameplay_dialogue_end(void)
{
    s_dialogue.active = false;
    s_dialogue.ended = true;
    s_dialogue.info = NULL;
    s_dialogue.choice_count = 0;
}

const char* gameplay_dialogue_error(void)
{
    return s_dialogue_error[0] ? s_dialogue_error : NULL;
}

void gameplay_dialogue_clear_error(void)
{
    s_dialogue_error[0] = '\0';
}

/* --- persistent gameplay state ----------------------------------------- */

uint32_t gameplay_pack_fingerprint(void) { return s_pack_fingerprint; }
uint32_t gameplay_pack_size(void) { return (uint32_t)s_size; }

typedef struct GmpBuf
{
    uint8_t* p;
    uint32_t cap;
    uint32_t len;
    bool ok;
} GmpBuf;

static void gb_u8(GmpBuf* b, uint8_t v)
{
    if (!b->ok || b->len + 1 > b->cap) { b->ok = false; return; }
    b->p[b->len++] = v;
}

static void gb_u16(GmpBuf* b, uint16_t v)
{
    gb_u8(b, (uint8_t)(v & 0xFF));
    gb_u8(b, (uint8_t)(v >> 8));
}

static void gb_u32(GmpBuf* b, uint32_t v)
{
    gb_u16(b, (uint16_t)(v & 0xFFFF));
    gb_u16(b, (uint16_t)(v >> 16));
}

static void gb_u64(GmpBuf* b, uint64_t v)
{
    gb_u32(b, (uint32_t)(v & 0xFFFFFFFFu));
    gb_u32(b, (uint32_t)(v >> 32));
}

static void gb_f32(GmpBuf* b, float v)
{
    uint32_t bits;
    memcpy(&bits, &v, 4);
    gb_u32(b, bits);
}

typedef struct GmpCursor
{
    const uint8_t* p;
    uint32_t size;
    uint32_t pos;
    bool ok;
} GmpCursor;

static uint8_t gr_u8(GmpCursor* r)
{
    if (!r->ok || r->pos + 1 > r->size) { r->ok = false; return 0; }
    return r->p[r->pos++];
}

static uint16_t gr_u16(GmpCursor* r)
{
    uint16_t lo = gr_u8(r);
    uint16_t hi = gr_u8(r);
    return (uint16_t)(lo | (hi << 8));
}

static uint32_t gr_u32(GmpCursor* r)
{
    uint32_t lo = gr_u16(r);
    uint32_t hi = gr_u16(r);
    return lo | (hi << 16);
}

static uint64_t gr_u64(GmpCursor* r)
{
    uint64_t lo = gr_u32(r);
    uint64_t hi = gr_u32(r);
    return lo | (hi << 32);
}

static float gr_f32(GmpCursor* r)
{
    uint32_t bits = gr_u32(r);
    float v = 0.0f;
    memcpy(&v, &bits, 4);
    return v;
}

static bool state_fail(const char* message)
{
    snprintf(s_state_error, sizeof s_state_error, "%s",
             message ? message : "gameplay state rejected");
    s_save_ready = false;
    return false;
}

const char* gameplay_state_error(void) { return s_state_error; }

uint32_t gameplay_state_size(void)
{
    uint32_t size = 12u * 4u;   /* header fields below */
    if (!s_loaded) return size;
    for (int i = 0; i < s_quest_count; ++i)
    {
        size += 4 + 4 + 2 + 2 + 8 + 4 + 4 + 4;
        size += (uint32_t)s_states[i].var_count * 5u;
    }
    for (int i = 0; i < s_info_count; ++i)
        if (s_info_said[i >> 5] & (1u << (i & 31)))
            size += 4u;
    size += (uint32_t)s_reputation_count * 8u;
    return size;
}

bool gameplay_state_write(uint8_t* out, uint32_t capacity, uint32_t* out_size)
{
    GmpBuf b;
    int said = 0;
    if (!out || !out_size) return false;
    *out_size = 0;
    if (!s_loaded) return state_fail("no gameplay pack loaded");
    for (int i = 0; i < s_info_count; ++i)
        if (s_info_said[i >> 5] & (1u << (i & 31))) ++said;
    b.p = out;
    b.cap = capacity;
    b.len = 0;
    b.ok = true;
    gb_u32(&b, GMP_SAVE_VERSION);
    gb_u32(&b, SCRIPT_IR_VERSION);
    gb_u32(&b, s_pack_fingerprint);
    gb_u32(&b, (uint32_t)s_size);
    gb_u32(&b, (uint32_t)s_quest_count);
    gb_u32(&b, (uint32_t)s_info_count);
    gb_u32(&b, (uint32_t)s_topic_count);
    gb_u32(&b, (uint32_t)said);
    gb_u32(&b, (uint32_t)s_reputation_count);
    gb_u32(&b, (uint32_t)s_xp);
    gb_f32(&b, s_seconds_passed);
    gb_f32(&b, s_game_hours);
    for (int i = 0; i < s_quest_count; ++i)
    {
        const GmpQuestState* s = &s_states[i];
        uint32_t flags = 0;
        if (s->running) flags |= GMP_QUEST_STARTED;
        if (s->completed) flags |= GMP_QUEST_COMPLETED;
        if (s->failed) flags |= GMP_QUEST_FAILED;
        gb_u32(&b, s_quests[i].form);
        gb_u32(&b, flags);
        gb_u16(&b, s->stage);
        gb_u16(&b, s->var_count);
        gb_u64(&b, s->stages_done);
        gb_u32(&b, s->objectives_displayed);
        gb_u32(&b, s->objectives_completed);
        gb_u32(&b, s->objectives_failed);
        for (int v = 0; v < s->var_count; ++v)
        {
            uint32_t raw = 0;
            memcpy(&raw, &s->vars[v].u, 4);
            gb_u8(&b, s->vars[v].type);
            gb_u32(&b, raw);
        }
    }
    for (int i = 0; i < s_info_count; ++i)
        if (s_info_said[i >> 5] & (1u << (i & 31)))
            gb_u32(&b, s_infos[i].form);
    for (int i = 0; i < s_reputation_count; ++i)
    {
        gb_u32(&b, s_reputation[i].faction);
        gb_u32(&b, (uint32_t)s_reputation[i].value);
    }
    if (!b.ok)
    {
        *out_size = 0;
        return state_fail("gameplay state does not fit");
    }
    *out_size = b.len;
    return true;
}

bool gameplay_state_prepare(const uint8_t* data, uint32_t size)
{
    GmpCursor r;
    uint32_t version, ir, fingerprint, pack_size, quests, infos, topics;
    uint32_t said, reps;
    s_save_ready = false;
    s_state_error[0] = '\0';
    if (!s_loaded) return state_fail("no gameplay pack loaded");
    if (!data || size < 12u * 4u) return state_fail("truncated gameplay state");
    r.p = data;
    r.size = size;
    r.pos = 0;
    r.ok = true;
    version = gr_u32(&r);
    ir = gr_u32(&r);
    fingerprint = gr_u32(&r);
    pack_size = gr_u32(&r);
    quests = gr_u32(&r);
    infos = gr_u32(&r);
    topics = gr_u32(&r);
    said = gr_u32(&r);
    reps = gr_u32(&r);
    s_save_xp = (uint32_t)gr_u32(&r);
    s_save_seconds = gr_f32(&r);
    s_save_hours = gr_f32(&r);
    if (!r.ok) return state_fail("truncated gameplay state");
    if (version != GMP_SAVE_VERSION) return state_fail("unsupported gameplay state version");
    if (ir != SCRIPT_IR_VERSION) return state_fail("save was written for another script IR");
    if (fingerprint != s_pack_fingerprint || pack_size != (uint32_t)s_size)
        return state_fail("save belongs to a different gameplay pack");
    if (quests != (uint32_t)s_quest_count)
        return state_fail("save quest count does not match the pack");
    if (infos != (uint32_t)s_info_count || topics != (uint32_t)s_topic_count)
        return state_fail("save dialogue tables do not match the pack");
    if (said > (uint32_t)s_info_count)
        return state_fail("save has too many said-once flags");
    if (reps > GMP_MAX_REPUTATION)
        return state_fail("save has too many reputation entries");

    memset(s_save_states, 0, sizeof s_save_states);
    memset(s_save_said, 0, sizeof s_save_said);
    memset(s_save_reputation, 0, sizeof s_save_reputation);
    for (uint32_t qi = 0; qi < quests; ++qi)
    {
        GmpQuestState* s = &s_save_states[qi];
        uint32_t form = gr_u32(&r);
        uint32_t flags = gr_u32(&r);
        uint16_t stage = gr_u16(&r);
        uint16_t var_count = gr_u16(&r);
        uint64_t stages_done = gr_u64(&r);
        uint32_t displayed = gr_u32(&r);
        uint32_t completed = gr_u32(&r);
        uint32_t failed = gr_u32(&r);
        if (!r.ok) return state_fail("truncated quest state");
        if (qi >= (uint32_t)s_quest_count || form != s_quests[qi].form)
            return state_fail("save quest order does not match the pack");
        if (var_count > GMP_MAX_VARIABLES)
            return state_fail("quest variable count exceeds the limit");
        s->running = (flags & GMP_QUEST_STARTED) ? 1 : 0;
        s->completed = (flags & GMP_QUEST_COMPLETED) ? 1 : 0;
        s->failed = (flags & GMP_QUEST_FAILED) ? 1 : 0;
        s->stage = stage;
        s->stages_done = stages_done;
        s->objectives_displayed = displayed;
        s->objectives_completed = completed;
        s->objectives_failed = failed;
        s->var_count = (uint8_t)var_count;
        for (uint16_t v = 0; v < var_count; ++v)
        {
            uint8_t type = gr_u8(&r);
            uint32_t raw = gr_u32(&r);
            if (!r.ok) return state_fail("truncated quest variable");
            if (type > SCRIPT_VAL_STRING)
                return state_fail("bad quest variable type");
            s->vars[v].type = type;
            s->vars[v].u.i = 0;
            memcpy(&s->vars[v].u, &raw, 4);
        }
    }
    for (uint32_t i = 0; i < said; ++i)
    {
        uint32_t form = gr_u32(&r);
        const GmpInfo* info = find_info(form);
        int index;
        if (!r.ok) return state_fail("truncated said-once list");
        if (!info) return state_fail("said-once reply is not in the pack");
        index = info_ordinal(info);
        s_save_said[index >> 5] |= 1u << (index & 31);
    }
    s_save_reputation_count = (int)reps;
    for (uint32_t i = 0; i < reps; ++i)
    {
        s_save_reputation[i].faction = gr_u32(&r);
        s_save_reputation[i].value = (int32_t)gr_u32(&r);
    }
    if (!r.ok || r.pos != size)
        return state_fail("gameplay state size mismatch");
    s_save_quest_count = (int)quests;
    s_save_ready = true;
    return true;
}

bool gameplay_state_apply(void)
{
    if (!s_save_ready) return state_fail("no validated gameplay state");
    for (int i = 0; i < s_save_quest_count && i < s_quest_count; ++i)
        s_states[i] = s_save_states[i];
    memcpy(s_info_said, s_save_said, sizeof s_info_said);
    memcpy(s_reputation, s_save_reputation, sizeof s_reputation);
    s_reputation_count = s_save_reputation_count;
    s_xp = (int32_t)s_save_xp;
    s_seconds_passed = s_save_seconds;
    s_game_hours = s_save_hours;
    memset(s_quest_timer, 0, sizeof s_quest_timer);
    s_save_ready = false;
    return true;
}

void gameplay_state_discard(void)
{
    s_save_ready = false;
    s_state_error[0] = '\0';
}

bool gameplay_state_read(const uint8_t* data, uint32_t size)
{
    if (!gameplay_state_prepare(data, size)) return false;
    return gameplay_state_apply();
}

/* --- public quest mutation --------------------------------------------- */

static GmpQuestState* require_state(uint32_t form, GmpQuest** out_quest)
{
    int index = gameplay_find_quest(form);
    if (index < 0) return NULL;
    if (out_quest) *out_quest = &s_quests[index];
    return &s_states[index];
}

bool gameplay_start_quest(uint32_t form)
{
    GmpQuest* quest = NULL;
    GmpQuestState* state = require_state(form, &quest);
    if (!state || !quest) return false;
    if (state->running) return true;
    state->running = 1;
    notify("StartQuest", form, 0, 0);
    return true;
}

bool gameplay_stop_quest(uint32_t form)
{
    GmpQuest* quest = NULL;
    GmpQuestState* state = require_state(form, &quest);
    if (!state || !quest) return false;
    state->running = 0;
    notify("StopQuest", form, 0, 0);
    return true;
}

bool gameplay_complete_quest(uint32_t form)
{
    GmpQuest* quest = NULL;
    GmpQuestState* state = require_state(form, &quest);
    if (!state || !quest) return false;
    state->running = 0;
    state->completed = 1;
    notify("CompleteQuest", form, 0, 0);
    return true;
}

bool gameplay_fail_quest(uint32_t form)
{
    GmpQuest* quest = NULL;
    GmpQuestState* state = require_state(form, &quest);
    if (!state || !quest) return false;
    state->running = 0;
    state->failed = 1;
    notify("FailQuest", form, 0, 0);
    return true;
}

bool gameplay_set_stage(uint32_t form, uint16_t stage)
{
    GmpQuest* quest = NULL;
    GmpQuestState* state = require_state(form, &quest);
    if (!state || !quest) return false;
    int stage_index = -1;
    for (int i = 0; i < quest->stage_count; ++i)
        if (quest->stages[i].index == stage) { stage_index = i; break; }
    if (stage_index < 0) return false;

    state->stage = stage;
    if (stage_index < 64) state->stages_done |= (uint64_t)1 << stage_index;
    if (!state->running) state->running = 1;
    notify("SetStage", form, stage, 0);

    const GmpStage* st = &quest->stages[stage_index];
    if (st->flags & 0x01u) state->completed = 1;
    if (st->flags & 0x02u) state->failed = 1;
    return run_stage_script(quest, state, st);
}

bool gameplay_set_objective_displayed(uint32_t form, uint32_t objective,
                                      bool displayed)
{
    GmpQuest* quest = NULL;
    GmpQuestState* state = require_state(form, &quest);
    if (!state || !quest) return false;
    int ordinal = gameplay_objective_ordinal(quest, objective);
    if (ordinal < 0 || ordinal >= 32) return false;
    uint32_t bit = 1u << ordinal;
    if (displayed) state->objectives_displayed |= bit;
    else state->objectives_displayed &= ~bit;
    notify("ObjectiveDisplayed", form, objective, displayed ? 1 : 0);
    return true;
}

bool gameplay_set_objective_completed(uint32_t form, uint32_t objective,
                                      bool completed)
{
    GmpQuest* quest = NULL;
    GmpQuestState* state = require_state(form, &quest);
    if (!state || !quest) return false;
    int ordinal = gameplay_objective_ordinal(quest, objective);
    if (ordinal < 0 || ordinal >= 32) return false;
    uint32_t bit = 1u << ordinal;
    if (completed) state->objectives_completed |= bit;
    else state->objectives_completed &= ~bit;
    notify("ObjectiveCompleted", form, objective, completed ? 1 : 0);
    return true;
}

bool gameplay_set_objective_failed(uint32_t form, uint32_t objective,
                                   bool failed)
{
    GmpQuest* quest = NULL;
    GmpQuestState* state = require_state(form, &quest);
    if (!state || !quest) return false;
    int ordinal = gameplay_objective_ordinal(quest, objective);
    if (ordinal < 0 || ordinal >= 32) return false;
    uint32_t bit = 1u << ordinal;
    if (failed) state->objectives_failed |= bit;
    else state->objectives_failed &= ~bit;
    return true;
}

/* --- queries ------------------------------------------------------------ */

int32_t gameplay_get_stage(uint32_t form)
{
    GmpQuestState* state = state_for(form);
    return state ? (int32_t)state->stage : -1;
}

bool gameplay_stage_done(uint32_t form, uint16_t stage)
{
    GmpQuest* quest = quest_for(form);
    GmpQuestState* state = state_for(form);
    if (!quest || !state) return false;
    for (int i = 0; i < quest->stage_count && i < 64; ++i)
        if (quest->stages[i].index == stage)
            return (state->stages_done & ((uint64_t)1 << i)) != 0;
    return false;
}

bool gameplay_quest_running(uint32_t form)
{
    GmpQuestState* state = state_for(form);
    return state ? state->running != 0 : false;
}

bool gameplay_quest_completed(uint32_t form)
{
    GmpQuestState* state = state_for(form);
    return state ? state->completed != 0 : false;
}

bool gameplay_objective_displayed(uint32_t form, uint32_t objective)
{
    GmpQuest* quest = quest_for(form);
    GmpQuestState* state = state_for(form);
    if (!quest || !state) return false;
    int ordinal = gameplay_objective_ordinal(quest, objective);
    if (ordinal < 0 || ordinal >= 32) return false;
    return (state->objectives_displayed & (1u << ordinal)) != 0;
}

bool gameplay_objective_completed(uint32_t form, uint32_t objective)
{
    GmpQuest* quest = quest_for(form);
    GmpQuestState* state = state_for(form);
    if (!quest || !state) return false;
    int ordinal = gameplay_objective_ordinal(quest, objective);
    if (ordinal < 0 || ordinal >= 32) return false;
    return (state->objectives_completed & (1u << ordinal)) != 0;
}

bool gameplay_objective_failed(uint32_t form, uint32_t objective)
{
    GmpQuest* quest = quest_for(form);
    GmpQuestState* state = state_for(form);
    if (!quest || !state) return false;
    int ordinal = gameplay_objective_ordinal(quest, objective);
    if (ordinal < 0 || ordinal >= 32) return false;
    return (state->objectives_failed & (1u << ordinal)) != 0;
}

int32_t gameplay_reputation(uint32_t faction)
{
    for (int i = 0; i < s_reputation_count; ++i)
        if (s_reputation[i].faction == faction) return s_reputation[i].value;
    return 0;
}

int32_t gameplay_xp(void) { return s_xp; }
float gameplay_game_hour(void) { return s_game_hours; }

/* --- per-frame ---------------------------------------------------------- */

void gameplay_tick(float dt)
{
    if (!s_loaded) return;
    if (dt < 0.0f) dt = 0.0f;
    if (dt > 0.1f) dt = 0.1f;
    s_seconds_passed = dt;
    /* Fallout's default timescale is 30 game seconds per real second; using
     * the same number keeps the clock recognisable.  It is a setting, not a
     * proven constant, and is documented as such. */
    s_game_hours += dt * 30.0f / 3600.0f;

    for (int i = 0; i < s_quest_count; ++i)
    {
        GmpQuest* quest = &s_quests[i];
        GmpQuestState* state = &s_states[i];
        if (!state->running || !quest->script) continue;
        s_quest_timer[i] += dt;
        if (s_quest_timer[i] < GMP_QUEST_SCRIPT_INTERVAL) continue;
        s_quest_timer[i] = 0.0f;
        RunCtx ctx = { quest, state, quest->form, s_depth };
        run_unit(quest->script, &ctx, NULL);
    }
}
