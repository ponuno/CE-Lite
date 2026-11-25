/* Shared gameplay state: quests, dialogue selection and the host commands that
 * connect the two.
 *
 * This is the canonical state the gameplay plan asks for.  The pack
 * (`G6M1`, see docs/formats/G6M.md) carries the records; this module owns the
 * mutable side - a quest's stage, objectives, variables, running/completed
 * flags, reputation and clock - and the only code path that mutates them.
 *
 * The layer below is a `GmpWorld`: the actor/inventory/cell operations that
 * already exist in the renderer and physics world.  game.c supplies them.  A
 * NULL operation means "this build cannot do that"; the script then stops with
 * a structured failure instead of receiving a fake result.
 *
 * Commands that have no engine yet (AI packages, sounds, image-space
 * modifiers) are accepted and forwarded to `notify()` so they are visible in
 * the trace, but they do not claim an effect.  docs/GAMEPLAY-MATRIX.md lists
 * them; they are no-ops, not parity.
 */
#ifndef FNVLOAD_GAMEPLAY_H
#define FNVLOAD_GAMEPLAY_H

#include <stdbool.h>
#include <stdint.h>

#include "script_ir.h"
#include "script_vm.h"

#ifdef __cplusplus
extern "C" {
#endif

#define GMP_VERSION 2u
#define GMP_MAX_QUESTS 32
#define GMP_MAX_STAGES 512
#define GMP_MAX_OBJECTIVES 256
#define GMP_MAX_OBJECTIVE_TARGETS 8
#define GMP_MAX_UNITS 512
#define GMP_MAX_STRINGS 4096
#define GMP_MAX_FORMS 2048
#define GMP_MAX_VARIABLES 64
#define GMP_MAX_FACTION_PAIRS 32
#define GMP_MAX_REPUTATION 32
#define GMP_MAX_TOPICS 512
#define GMP_MAX_INFOS 4096
#define GMP_MAX_RESPONSES 4096
#define GMP_MAX_LINKS 8192
#define GMP_MAX_NEXT 8192
#define GMP_DIALOGUE_CHOICES 32
#define GMP_QUEST_SCRIPT_INTERVAL 0.25f

/* Persistent gameplay state.  Mutable quests (stage, flags, objective masks,
 * variables), reputation, XP, the dialogue clock and the said-once flags are
 * owned here; this module is also the only writer of their serialized form. */
#define GMP_SAVE_VERSION 1u
#define GMP_SAVE_MAX_BYTES 32768u

#define GMP_QUEST_STARTED 0x01u
#define GMP_QUEST_COMPLETED 0x02u
#define GMP_QUEST_FAILED 0x04u

/* --- pack view (read-only, points into the loaded file) ----------------- */

typedef struct GmpUnit
{
    uint32_t uid;
    uint16_t local_count;
    uint16_t flags;          /* bit0: runnable */
    const uint8_t* code;
    uint32_t code_size;
    const char* label;       /* diagnostic only, from the report */
} GmpUnit;

typedef struct GmpStage
{
    uint16_t index;
    uint8_t flags;
    const char* log;
    const GmpUnit* script;
    uint16_t condition_count;
    const uint8_t* conditions;   /* raw CTDA, 28 bytes each */
} GmpStage;

typedef struct GmpObjective
{
    uint32_t index;
    const char* text;
    uint16_t target_count;
    const uint32_t* targets;
    uint16_t condition_count;
    const uint8_t* conditions;
} GmpObjective;

typedef struct GmpQuest
{
    uint32_t form;
    const char* name;
    uint8_t flags;
    uint16_t priority;
    const GmpUnit* script;
    uint16_t stage_count;
    const GmpStage* stages;
    uint16_t objective_count;
    const GmpObjective* objectives;
} GmpQuest;

/* --- dialogue (pack section 8) ----------------------------------------- */

typedef struct GmpInfo
{
    uint32_t form;
    uint32_t topic;
    uint32_t speaker;        /* base form, 0 = any / from conditions */
    uint32_t quest;          /* owning quest, for the fragment variable table */
    uint8_t once;            /* say once */
    uint16_t response_count;
    const char* const* responses;
    uint16_t condition_count;
    const uint8_t* conditions;   /* raw CTDA */
    uint16_t link_count;         /* TCLT: player topic choices */
    const uint32_t* links;
    uint16_t next_count;         /* TCFU: the next line of the same speech */
    const uint32_t* next;
    const GmpUnit* begin_script;
    const GmpUnit* end_script;
} GmpInfo;

typedef struct GmpTopic
{
    uint32_t form;
    const char* prompt;
    float priority;
    uint8_t type;
    uint8_t flags;
    uint16_t info_count;
    const GmpInfo* infos;
} GmpTopic;

/* --- mutable state ------------------------------------------------------ */

typedef struct GmpQuestState
{
    uint8_t running;
    uint8_t completed;
    uint8_t failed;
    uint8_t var_count;
    uint16_t stage;
    uint64_t stages_done;
    uint32_t objectives_displayed;
    uint32_t objectives_completed;
    uint32_t objectives_failed;
    ScriptValue vars[GMP_MAX_VARIABLES];
} GmpQuestState;

typedef struct GmpWorld
{
    void* user;

    bool (*ref_get_dead)(void* user, uint32_t form, bool* out);
    bool (*ref_set_enabled)(void* user, uint32_t form, bool enabled);
    bool (*ref_kill)(void* user, uint32_t form);
    bool (*ref_move_to)(void* user, uint32_t form, uint32_t target);
    bool (*ref_set_restrained)(void* user, uint32_t form, bool value);
    bool (*ref_in_combat)(void* user, uint32_t form);
    bool (*ref_start_combat)(void* user, uint32_t form, uint32_t target);
    bool (*ref_in_cell)(void* user, uint32_t form, uint32_t cell);
    bool (*ref_in_faction)(void* user, uint32_t form, uint32_t faction);
    bool (*ref_voice_type)(void* user, uint32_t form, uint32_t* out);
    bool (*ref_get_locked)(void* user, uint32_t form);
    bool (*ref_unlock)(void* user, uint32_t form);
    bool (*ref_set_open_state)(void* user, uint32_t form, int32_t state);
    bool (*ref_set_scale)(void* user, uint32_t form, float scale);
    bool (*ref_get_scale)(void* user, uint32_t form, float* out);
    bool (*ref_base_form)(void* user, uint32_t form, uint32_t* out);
    uint32_t (*ref_action_ref)(void* user);
    bool (*ref_distance)(void* user, uint32_t from, uint32_t to, float* out);
    bool (*ref_get_actor_value)(void* user, uint32_t form, int32_t value,
                                float* out);
    bool (*ref_set_actor_value)(void* user, uint32_t form, int32_t value,
                                float amount);

    bool (*item_count)(void* user, uint32_t owner, uint32_t item,
                       int32_t* out);
    bool (*item_add)(void* user, uint32_t owner, uint32_t item, int32_t count);
    bool (*item_remove)(void* user, uint32_t owner, uint32_t item,
                        int32_t count);
    bool (*item_equip)(void* user, uint32_t owner, uint32_t item);

    /* Trace hook for presentation-only commands and state changes. */
    void (*notify)(void* user, const char* event, uint32_t a, uint32_t b,
                   int32_t c);
} GmpWorld;

/* --- lifecycle ---------------------------------------------------------- */

/* Loads and validates a gameplay pack.  Returns false and leaves a message in
 * gameplay_error() if the file is missing, truncated or from another IR
 * version.  Replaces any previously loaded pack. */
bool gameplay_load(const char* path);
void gameplay_unload(void);
bool gameplay_loaded(void);
const char* gameplay_error(void);

/* Clears runtime state (stage, objectives, variables) but keeps the pack.
 * Used when starting a new game or loading a different save. */
void gameplay_reset_state(void);
void gameplay_set_world(const GmpWorld* world);
const GmpWorld* gameplay_world(void);

/* --- queries ------------------------------------------------------------ */

int gameplay_quest_count(void);
const GmpQuest* gameplay_quest_at(int index);
const GmpQuestState* gameplay_quest_state_at(int index);
int gameplay_find_quest(uint32_t form);
const GmpQuest* gameplay_find(uint32_t form);
int gameplay_objective_ordinal(const GmpQuest* quest, uint32_t objective_index);

/* --- mutation ----------------------------------------------------------- */

bool gameplay_start_quest(uint32_t form);
bool gameplay_stop_quest(uint32_t form);
bool gameplay_complete_quest(uint32_t form);
bool gameplay_fail_quest(uint32_t form);
/* Sets a stage, marks earlier stages done, and runs the stage's script.  A
 * stage script that calls SetStage recurses; the depth is bounded. */
bool gameplay_set_stage(uint32_t form, uint16_t stage);
bool gameplay_set_objective_displayed(uint32_t form, uint32_t objective,
                                      bool displayed);
bool gameplay_set_objective_completed(uint32_t form, uint32_t objective,
                                      bool completed);
bool gameplay_set_objective_failed(uint32_t form, uint32_t objective,
                                   bool failed);

/* --- per-frame ---------------------------------------------------------- */

/* Advances the clock and runs each running quest's GameMode script at
 * GMP_QUEST_SCRIPT_INTERVAL.  `dt` is seconds. */
void gameplay_tick(float dt);

/* --- state used by saves and the UI ------------------------------------- */

int32_t gameplay_get_stage(uint32_t form);
bool gameplay_stage_done(uint32_t form, uint16_t stage);
bool gameplay_quest_running(uint32_t form);
bool gameplay_quest_completed(uint32_t form);
bool gameplay_objective_displayed(uint32_t form, uint32_t objective);
bool gameplay_objective_completed(uint32_t form, uint32_t objective);
bool gameplay_objective_failed(uint32_t form, uint32_t objective);

/* --- dialogue ----------------------------------------------------------- */

/* Starts a conversation with `speaker_ref` (a placed reference) whose base is
 * `speaker_base`.  Selection starts at GREETING and follows the shipped
 * conditions.  Returns false when the pack has no reply for this speaker. */
bool gameplay_dialogue_begin(uint32_t speaker_ref, uint32_t speaker_base,
                             uint32_t player_ref);
/* Diagnostic: start at a specific reply instead of the GREETING search.  Used
 * by the host tests and by the in-game debug trace to replay a known line; it
 * is not a player-facing entry point. */
bool gameplay_dialogue_begin_at(uint32_t info_form, uint32_t speaker_ref,
                                uint32_t speaker_base, uint32_t player_ref);
bool gameplay_dialogue_active(void);
bool gameplay_dialogue_ended(void);
/* True when the pack has at least one reply for this base form.  Used to pick
 * a conversation partner without guessing. */
bool gameplay_has_dialogue_for(uint32_t base_form);
/* Current NPC line, or "" when a choice is expected. */
const char* gameplay_dialogue_line(void);
/* INFO FormID and response index of the line currently shown, or 0/-1. */
uint32_t gameplay_dialogue_info_form(void);
int gameplay_dialogue_response_index(void);
/* Advances to the next line of the same reply.  When the reply is over it
 * runs the end script, follows the next-info chain, and otherwise builds the
 * player's choices.  Returns false when the conversation ended. */
bool gameplay_dialogue_advance(void);
int gameplay_dialogue_choice_count(void);
const char* gameplay_dialogue_choice(int index);
/* Selects a choice; the topic's first passing reply starts playing. */
bool gameplay_dialogue_choose(int index);
void gameplay_dialogue_end(void);
/* Last result-script failure in this conversation, or NULL.  The UI shows it
 * instead of claiming the reply's effects ran. */
const char* gameplay_dialogue_error(void);
void gameplay_dialogue_clear_error(void);

/* --- persistent state --------------------------------------------------- */

/* Fingerprint/size identify the pack a save belongs to.  Both are computed
 * once at load; a save made against another pack is rejected explicitly. */
uint32_t gameplay_pack_fingerprint(void);
uint32_t gameplay_pack_size(void);
/* Bytes needed by gameplay_state_write for the current state. */
uint32_t gameplay_state_size(void);
/* Serialize into `out`.  The writer is bounded; a short buffer returns false
 * instead of a truncated payload. */
bool gameplay_state_write(uint8_t* out, uint32_t capacity, uint32_t* out_size);
/* Parse and validate without touching the live state.  Returns false and sets
 * gameplay_state_error() when the pack, version or a count does not match.
 * gameplay_state_apply() commits a validated payload atomically and never
 * re-runs stage, quest or INFO scripts. */
bool gameplay_state_prepare(const uint8_t* data, uint32_t size);
bool gameplay_state_apply(void);
void gameplay_state_discard(void);
const char* gameplay_state_error(void);
/* Convenience for host tests: prepare + apply. */
bool gameplay_state_read(const uint8_t* data, uint32_t size);
int32_t gameplay_reputation(uint32_t faction);
int32_t gameplay_xp(void);
float gameplay_game_hour(void);

#ifdef __cplusplus
}
#endif

#endif
