/* QUEST and TIME sections. */
#ifndef FNVLOAD_SAVE_QUESTS_H
#define FNVLOAD_SAVE_QUESTS_H

#include "save_format.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SAVE_QUEST_VERSION 1u
#define SAVE_QUEST_RECORD_SIZE 12u
#define SAVE_TIME_VERSION 1u
#define SAVE_TIME_RECORD_SIZE 16u

SaveResult save_quest_write(SaveWriter* w, const SaveQuestState* quests,
                            int count);
SaveResult save_quest_read(SaveReader* r, u32 section_version,
                           u32 section_size, SaveQuestState* out,
                           int capacity, int* out_count);

SaveResult save_time_write(SaveWriter* w, const SaveTimeState* time);
SaveResult save_time_read(SaveReader* r, u32 section_version,
                          u32 section_size, SaveTimeState* out);

#ifdef __cplusplus
}
#endif

#endif
