/* DATA tab: quests, objectives, the event log, discovered locations and
 * simple statistics.  The provider is a placeholder until the gameplay quest
 * system exists; the UI only consumes this interface. */
#ifndef PIPBOY_DATA_H
#define PIPBOY_DATA_H

#include "pipboy_types.h"

#ifndef PIPBOY_HOST
#include "pipboy.h"
#include "pipboy_input.h"
#endif

#ifdef __cplusplus
extern "C" {
#endif

#define PIPBOY_QUEST_MAX 4
#define PIPBOY_OBJECTIVE_MAX 4
#define PIPBOY_LOG_MAX 16
#define PIPBOY_VISITED_MAX 8

typedef struct PipBoyObjective
{
    const char* text;
    bool done;
} PipBoyObjective;

typedef struct PipBoyQuest
{
    u32 id;
    const char* title;
    const char* location;
    PipBoyObjective objectives[PIPBOY_OBJECTIVE_MAX];
    int objective_count;
    bool active;
} PipBoyQuest;

typedef struct PipBoyLogEntry
{
    u32 id;
    char text[64];
    u32 frame;
} PipBoyLogEntry;

void pipboy_data_reset(void);
void pipboy_data_log(const char* text, u32 frame);
const PipBoyQuest* pipboy_data_quests(int* count);
const PipBoyLogEntry* pipboy_data_logs(int* count);
int pipboy_data_selected(void);
void pipboy_data_select(int index);
bool pipboy_data_placeholder(void);

void pipboy_data_visit(const char* name, int gx, int gy);
int pipboy_data_visited_count(void);
const char* pipboy_data_visited(int index);

void pipboy_data_note_door(void);
void pipboy_data_note_distance(float units);
int pipboy_data_doors(void);
float pipboy_data_distance(void);

#ifndef PIPBOY_HOST
void pipboy_data_ui_reset(void);
void pipboy_data_ui_update(const PipBoyInput* in);
void pipboy_data_ui_draw(const PipBoySnapshot* snap);
#endif

#ifdef __cplusplus
}
#endif

#endif
