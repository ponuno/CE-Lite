/* QUEST and TIME section serialization. */

#include <string.h>

#include "save_quests.h"

SaveResult save_quest_write(SaveWriter* w, const SaveQuestState* quests,
                            int count)
{
    int i;
    if (!w || count < 0 || count > SAVE_MAX_QUESTS)
        return SAVE_INTERNAL_ERROR;
    if (count > 0 && !quests)
        return SAVE_INTERNAL_ERROR;
    if (!save_writer_section_begin(w, SAVE_SECTION_QUEST, SAVE_QUEST_VERSION))
        return w->error;
    save_writer_u32(w, (u32)count);
    for (i = 0; i < count; ++i)
    {
        if (quests[i].quest_form_id == 0)
        {
            w->error = SAVE_BAD_SECTION;
            return w->error;
        }
        save_writer_u32(w, quests[i].quest_form_id);
        save_writer_i32(w, quests[i].stage);
        save_writer_u32(w, quests[i].flags);
    }
    if (!save_writer_section_end(w))
        return w->error;
    return SAVE_OK;
}

SaveResult save_quest_read(SaveReader* r, u32 section_version,
                           u32 section_size, SaveQuestState* out,
                           int capacity, int* out_count)
{
    u32 count;
    u32 i;
    if (!r || !out_count)
        return SAVE_INTERNAL_ERROR;
    *out_count = 0;
    if (section_version != SAVE_QUEST_VERSION)
        return SAVE_BAD_VERSION;
    if (section_size < 4u)
        return SAVE_BAD_SECTION;
    if (!save_reader_u32(r, &count))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    if (count > SAVE_MAX_QUESTS || (int)count > capacity)
        return SAVE_BAD_SECTION;
    if (r->size - r->pos != count * SAVE_QUEST_RECORD_SIZE)
        return SAVE_BAD_SECTION;
    if (count > 0 && !out)
        return SAVE_INTERNAL_ERROR;
    for (i = 0; i < count; ++i)
    {
        memset(&out[i], 0, sizeof out[i]);
        save_reader_u32(r, &out[i].quest_form_id);
        save_reader_i32(r, &out[i].stage);
        save_reader_u32(r, &out[i].flags);
        if (out[i].quest_form_id == 0)
            return SAVE_BAD_SECTION;
    }
    if (!save_reader_exhausted(r))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    *out_count = (int)count;
    return SAVE_OK;
}

SaveResult save_time_write(SaveWriter* w, const SaveTimeState* time)
{
    if (!w || !time)
        return SAVE_INTERNAL_ERROR;
    if (!save_writer_section_begin(w, SAVE_SECTION_TIME, SAVE_TIME_VERSION))
        return w->error;
    save_writer_u64(w, time->seconds);
    save_writer_u32(w, time->day);
    save_writer_u32(w, time->flags);
    if (!save_writer_section_end(w))
        return w->error;
    return SAVE_OK;
}

SaveResult save_time_read(SaveReader* r, u32 section_version,
                          u32 section_size, SaveTimeState* out)
{
    if (!r || !out)
        return SAVE_INTERNAL_ERROR;
    if (section_version != SAVE_TIME_VERSION)
        return SAVE_BAD_VERSION;
    if (section_size != SAVE_TIME_RECORD_SIZE)
        return SAVE_BAD_SECTION;
    memset(out, 0, sizeof *out);
    save_reader_u64(r, &out->seconds);
    save_reader_u32(r, &out->day);
    save_reader_u32(r, &out->flags);
    if (!save_reader_exhausted(r))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    return SAVE_OK;
}
