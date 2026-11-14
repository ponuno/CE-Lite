/* The script command registry: one list, two consumers.
 *
 * `SCRIPT_COMMAND_TABLE` is expanded by the runtime to build its enum and its
 * dispatch switch, and parsed by `tools/gameref/commands.py` so the converter
 * can split arguments and refuse to emit a call this build cannot satisfy.
 * That is why the table lives in a header rather than in a C file: a command
 * that exists in one place and not the other is exactly the silent failure the
 * gameplay plan forbids.
 *
 * A command listed here is *implemented*.  The vanilla corpus uses ~325
 * distinct commands; this list is deliberately the subset the Goodsprings
 * slice needs, and the audit reports every other one as unsupported instead of
 * pretending it ran.  Adding a name is a claim that its arguments and side
 * effects are real, not that the name was seen in a script.
 *
 * Arity is (min, max).  Many commands have optional trailing arguments:
 * `SetEnemy A B` and `SetEnemy A B 1 0` both occur, and `Enable` is written
 * both as a bare statement (self) and on a reference.  The parser reads up to
 * `max` terms, and the command implementation re-checks the count because a
 * hand-written IR could still be malformed.
 */
#ifndef FNVLOAD_SCRIPT_HOST_H
#define FNVLOAD_SCRIPT_HOST_H

#include <stdbool.h>
#include <stdint.h>

#include "script_ir.h"

#ifdef __cplusplus
extern "C" {
#endif

/* id, source name, min args, max args */
#define SCRIPT_COMMAND_TABLE(X)                                                \
    /* Quest state. */                                                         \
    X(SCRIPT_CMD_SET_STAGE,                  "SetStage",                 2, 2) \
    X(SCRIPT_CMD_GET_STAGE,                  "GetStage",                 1, 1) \
    X(SCRIPT_CMD_GET_STAGE_DONE,             "GetStageDone",             2, 2) \
    X(SCRIPT_CMD_SET_OBJECTIVE_DISPLAYED,    "SetObjectiveDisplayed",    3, 3) \
    X(SCRIPT_CMD_SET_OBJECTIVE_COMPLETED,    "SetObjectiveCompleted",    3, 3) \
    X(SCRIPT_CMD_SET_OBJECTIVE_FAILED,       "SetObjectiveFailed",       3, 3) \
    X(SCRIPT_CMD_GET_OBJECTIVE_DISPLAYED,    "GetObjectiveDisplayed",    2, 2) \
    X(SCRIPT_CMD_GET_OBJECTIVE_COMPLETED,    "GetObjectiveCompleted",    2, 2) \
    X(SCRIPT_CMD_START_QUEST,                "StartQuest",               1, 1) \
    X(SCRIPT_CMD_STOP_QUEST,                 "StopQuest",                1, 1) \
    X(SCRIPT_CMD_COMPLETE_QUEST,             "CompleteQuest",            1, 1) \
    X(SCRIPT_CMD_COMPLETE_ALL_OBJECTIVES,    "CompleteAllObjectives",    1, 1) \
    X(SCRIPT_CMD_FORCE_ACTIVE_QUEST,         "ForceActiveQuest",         1, 1) \
    X(SCRIPT_CMD_IS_QUEST_RUNNING,           "IsQuestRunning",           1, 1) \
    X(SCRIPT_CMD_GET_QUEST_RUNNING,          "GetQuestRunning",          1, 1) \
    X(SCRIPT_CMD_GET_QUEST_COMPLETED,        "GetQuestCompleted",        1, 1) \
    /* Inventory. */                                                           \
    X(SCRIPT_CMD_ADD_ITEM,                   "AddItem",                  2, 2) \
    X(SCRIPT_CMD_REMOVE_ITEM,                "RemoveItem",               2, 3) \
    X(SCRIPT_CMD_GET_ITEM_COUNT,             "GetItemCount",             1, 1) \
    X(SCRIPT_CMD_EQUIP_ITEM,                 "EquipItem",                1, 1) \
    /* References and actors. */                                               \
    X(SCRIPT_CMD_GET_DEAD,                   "GetDead",                  0, 0) \
    X(SCRIPT_CMD_ENABLE,                     "Enable",                   0, 1) \
    X(SCRIPT_CMD_DISABLE,                    "Disable",                  0, 1) \
    X(SCRIPT_CMD_KILL,                       "Kill",                     0, 1) \
    X(SCRIPT_CMD_MOVE_TO,                    "MoveTo",                   1, 1) \
    X(SCRIPT_CMD_SET_RESTRAINED,             "SetRestrained",            1, 1) \
    X(SCRIPT_CMD_RESET_AI,                   "ResetAI",                  0, 0) \
    X(SCRIPT_CMD_EVP,                        "Evp",                      0, 0) \
    X(SCRIPT_CMD_GET_SELF,                   "GetSelf",                  0, 0) \
    X(SCRIPT_CMD_GET_ACTION_REF,             "GetActionRef",             0, 0) \
    X(SCRIPT_CMD_IS_ACTION_REF,              "IsActionRef",              1, 1) \
    X(SCRIPT_CMD_GET_IS_ID,                  "GetIsID",                  1, 1) \
    X(SCRIPT_CMD_GET_IN_CELL,                "GetInCell",                1, 1) \
    X(SCRIPT_CMD_IS_IN_COMBAT,               "IsInCombat",               0, 0) \
    X(SCRIPT_CMD_GET_LOCKED,                 "GetLocked",                0, 0) \
    X(SCRIPT_CMD_UNLOCK,                     "Unlock",                   0, 0) \
    X(SCRIPT_CMD_SET_OPEN_STATE,             "SetOpenState",             1, 1) \
    X(SCRIPT_CMD_MARK_FOR_DELETE,            "MarkForDelete",            0, 0) \
    X(SCRIPT_CMD_GET_LINKED_REF,             "GetLinkedRef",             0, 0) \
    X(SCRIPT_CMD_PLAY_IDLE,                  "PlayIdle",                 1, 1) \
    X(SCRIPT_CMD_PLAY_GROUP,                 "PlayGroup",                2, 2) \
    X(SCRIPT_CMD_SET_SCALE,                  "SetScale",                 1, 1) \
    X(SCRIPT_CMD_GET_SCALE,                  "GetScale",                 0, 0) \
    X(SCRIPT_CMD_SET_PLAYER_TEAMMATE,        "SetPlayerTeammate",        1, 1) \
    X(SCRIPT_CMD_GET_PLAYER_TEAMMATE,        "GetPlayerTeammate",        0, 0) \
    X(SCRIPT_CMD_SET_IGNORE_FRIENDLY_HITS,   "SetIgnoreFriendlyHits",    1, 1) \
    X(SCRIPT_CMD_START_COMBAT,               "StartCombat",              1, 1) \
    X(SCRIPT_CMD_START_CONVERSATION,         "StartConversation",        1, 2) \
    X(SCRIPT_CMD_SAY_TO,                     "SayTo",                    2, 2) \
    X(SCRIPT_CMD_SET_ACTOR_VALUE,            "SetAV",                    2, 2) \
    X(SCRIPT_CMD_GET_ACTOR_VALUE,            "GetAV",                    1, 1) \
    X(SCRIPT_CMD_SET_ACTOR_VALUE_LONG,       "SetActorValue",            2, 2) \
    X(SCRIPT_CMD_GET_ACTOR_VALUE_LONG,       "GetActorValue",            1, 1) \
    X(SCRIPT_CMD_DAMAGE_ACTOR_VALUE,         "DamageAV",                 2, 2) \
    X(SCRIPT_CMD_RESTORE_ACTOR_VALUE,        "RestoreAV",                2, 2) \
    X(SCRIPT_CMD_GET_HEALTH_PERCENTAGE,      "GetHealthPercentage",      0, 0) \
    X(SCRIPT_CMD_SET_HEALTH_PERCENTAGE,      "SetHealthPercentage",      1, 1) \
    X(SCRIPT_CMD_SET_DESTROYED,              "SetDestroyed",             1, 1) \
    X(SCRIPT_CMD_GET_DESTROYED,              "GetDestroyed",             0, 0) \
    X(SCRIPT_CMD_SET_UNCONSCIOUS,            "SetUnconscious",           1, 1) \
    /* Factions and reputation. */                                             \
    X(SCRIPT_CMD_SET_ENEMY,                  "SetEnemy",                 2, 4) \
    X(SCRIPT_CMD_SET_ALLY,                   "SetAlly",                  2, 4) \
    X(SCRIPT_CMD_REMOVE_FROM_FACTION,        "RemoveFromFaction",        1, 1) \
    X(SCRIPT_CMD_ADD_TO_FACTION,             "AddToFaction",             2, 2) \
    X(SCRIPT_CMD_SET_CELL_OWNERSHIP,         "SetCellOwnership",         1, 1) \
    X(SCRIPT_CMD_ADD_REPUTATION,             "AddReputation",            3, 3) \
    X(SCRIPT_CMD_GET_REPUTATION,             "GetReputation",            2, 2) \
    X(SCRIPT_CMD_GET_FACTION_RANK,           "GetFactionRank",           1, 1) \
    /* Values and presentation. */                                             \
    X(SCRIPT_CMD_REWARD_XP,                  "RewardXP",                 1, 1) \
    X(SCRIPT_CMD_SHOW_MESSAGE,               "ShowMessage",              1, 1) \
    X(SCRIPT_CMD_GET_RANDOM_PERCENT,         "GetRandomPercent",         0, 0) \
    X(SCRIPT_CMD_GET_SECONDS_PASSED,         "GetSecondsPassed",         0, 0) \
    X(SCRIPT_CMD_GAME_HOUR,                  "GameHour",                 0, 0) \
    X(SCRIPT_CMD_GAME_DAYS_PASSED,           "GameDaysPassed",           0, 0) \
    X(SCRIPT_CMD_GET_CURRENT_TIME,           "GetCurrentTime",           0, 0) \
    X(SCRIPT_CMD_GET_DISTANCE,               "GetDistance",              0, 1) \
    X(SCRIPT_CMD_SET_QUEST_DELAY,            "SetQuestDelay",            2, 2) \
    X(SCRIPT_CMD_ADD_SCRIPT_PACKAGE,         "AddScriptPackage",         1, 1) \
    X(SCRIPT_CMD_REMOVE_SCRIPT_PACKAGE,      "RemoveScriptPackage",      0, 1) \
    X(SCRIPT_CMD_APPLY_IMAGE_SPACE_MODIFIER, "ApplyImageSpaceModifier",  1, 2) \
    X(SCRIPT_CMD_REMOVE_IMAGE_SPACE_MODIFIER,"RemoveImageSpaceModifier", 1, 1) \
    X(SCRIPT_CMD_PLAY_SOUND,                 "PlaySound",                1, 1) \
    X(SCRIPT_CMD_MESSAGE_BOX,                "MessageBox",               1, 1) \
    X(SCRIPT_CMD_GET_BUTTON_PRESSED,         "GetButtonPressed",         0, 0)

typedef enum ScriptCommandId
{
#define SCRIPT_CMD_ENUM(id, name, mn, mx) id,
    SCRIPT_COMMAND_TABLE(SCRIPT_CMD_ENUM)
#undef SCRIPT_CMD_ENUM
    SCRIPT_CMD_COUNT
} ScriptCommandId;

typedef struct ScriptCommandDef
{
    const char* name;
    uint8_t min_args;
    uint8_t max_args;
} ScriptCommandDef;

extern const ScriptCommandDef SCRIPT_COMMANDS[SCRIPT_CMD_COUNT];

/* Fingerprint of the table's names and arities, in enum order.  A G6M pack
 * stores command ordinals, so the loader refuses a pack built against a
 * different table instead of calling the wrong commands. */
uint32_t script_command_hash(void);
uint32_t script_command_count(void);

/* Looks a command up by its source name, case-insensitively.  Returns
 * SCRIPT_CMD_COUNT when the name is not implemented. */
ScriptCommandId script_command_lookup(const char* name);

#ifdef __cplusplus
}
#endif

#endif
