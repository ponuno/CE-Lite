/* CES1 versioned save format.
 *
 * The writer and reader are platform-neutral: they only touch a caller-owned
 * byte buffer.  That lets the host tests exercise every section and every
 * bounds check without libctru, and it keeps save/load independent from the
 * renderer, the physics solver and the UI.
 *
 * File layout (little-endian):
 *
 *   char magic[4]        "CES1"
 *   u32  format_version
 *   u32  header_size     44
 *   u32  flags
 *   u32  game_id
 *   u32  world_id
 *   u64  save_timestamp
 *   u32  payload_size
 *   u32  payload_crc32
 *   u32  header_crc32    CRC over the first 40 header bytes
 *
 *   section:
 *   u32  section_type
 *   u32  section_version
 *   u32  section_size
 *   u8   payload[section_size]
 *
 * Core sections carry SAVE_SECTION_REQUIRED.  A reader skips an unknown
 * optional section when its size is valid and fails with SAVE_BAD_SECTION for
 * an unknown required section.
 */
#ifndef FNVLOAD_SAVE_FORMAT_H
#define FNVLOAD_SAVE_FORMAT_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SAVE_MAGIC "CES1"
/* Version 2 adds the GAMEPLAY section (quests, dialogue said-once flags,
 * variables).  Version 1 files remain readable: the gameplay section is
 * optional there because the state simply did not exist in that runtime. */
#define SAVE_FORMAT_VERSION 2u
#define SAVE_FORMAT_VERSION_LEGACY 1u
#define SAVE_HEADER_SIZE 44u
#define SAVE_SECTION_HEADER_SIZE 12u
#define SAVE_MAX_SECTIONS 24
#define SAVE_GAME_ID 0x464E5600u /* "FNV" + 0 */

/* Compile-time ceilings.  The runtime still validates every count it reads
 * against these; a corrupted file cannot make a section allocate or walk past
 * its payload.  Builds may override them but must keep the file format
 * compatible (the limits are not stored in the file). */
#ifndef SAVE_MAX_FILE_SIZE
#define SAVE_MAX_FILE_SIZE (128u * 1024u)
#endif
#ifndef SAVE_MAX_INVENTORY
#define SAVE_MAX_INVENTORY 192
#endif
#ifndef SAVE_MAX_WORLD_REFERENCES
#define SAVE_MAX_WORLD_REFERENCES 512
#endif
#ifndef SAVE_MAX_QUESTS
#define SAVE_MAX_QUESTS 64
#endif
#ifndef SAVE_MAX_DYNAMIC_OBJECTS
#define SAVE_MAX_DYNAMIC_OBJECTS 128
#endif
#ifndef SAVE_MAX_NPCS
#define SAVE_MAX_NPCS 64
#endif
#ifndef SAVE_MAX_STATUS_EFFECTS
#define SAVE_MAX_STATUS_EFFECTS 8
#endif
#ifndef SAVE_MAX_APPAREL
#define SAVE_MAX_APPAREL 8
#endif
#ifndef SAVE_MAX_GAMEPLAY
#define SAVE_MAX_GAMEPLAY 32768
#endif
#define SAVE_LOCATION_MAX 48
#define SAVE_METADATA_VERSION 1u

typedef enum SaveResult
{
    SAVE_OK = 0,
    SAVE_NO_SPACE,
    SAVE_IO_ERROR,
    SAVE_BAD_MAGIC,
    SAVE_BAD_VERSION,
    SAVE_BAD_SIZE,
    SAVE_BAD_CRC,
    SAVE_BAD_SECTION,
    SAVE_MISSING_WORLD,
    SAVE_MISSING_REFERENCE,
    SAVE_INTERNAL_ERROR
} SaveResult;

/* Section types.  The high bit marks the section as required. */
#define SAVE_SECTION_REQUIRED 0x80000000u
#define SAVE_SECTION_PLAYER (SAVE_SECTION_REQUIRED | 0x0001u)
#define SAVE_SECTION_INVENTORY (SAVE_SECTION_REQUIRED | 0x0002u)
#define SAVE_SECTION_QUEST (SAVE_SECTION_REQUIRED | 0x0003u)
#define SAVE_SECTION_WORLD (SAVE_SECTION_REQUIRED | 0x0004u)
#define SAVE_SECTION_DYNAMIC_OBJECTS (SAVE_SECTION_REQUIRED | 0x0005u)
#define SAVE_SECTION_TIME (SAVE_SECTION_REQUIRED | 0x0006u)
#define SAVE_SECTION_METADATA (SAVE_SECTION_REQUIRED | 0x0007u)
#define SAVE_SECTION_NPCS (SAVE_SECTION_REQUIRED | 0x0008u)
/* Opaque payload owned by gameplay.c.  Required for format 2; a version-1
 * save does not have it and is migrated as "no imported state". */
#define SAVE_SECTION_GAMEPLAY (SAVE_SECTION_REQUIRED | 0x0009u)

/* Player flags. */
#define SAVE_PLAYER_FLAG_PLACEHOLDER 0x00000001u
#define SAVE_PLAYER_FLAG_CROUCHED 0x00000002u
#define SAVE_PLAYER_FLAG_RUNNING 0x00000004u

/* Inventory flags. */
#define SAVE_ITEM_FLAG_EQUIPPED 0x00000001u
#define SAVE_ITEM_FLAG_FAVORITE 0x00000002u
#define SAVE_ITEM_FLAG_OWNED 0x00000004u
#define SAVE_ITEM_FLAG_MISSING 0x00000008u

/* World reference state flags.  The high bit only says that the optional
 * transform follows the compact record. */
#define SAVE_REF_FLAG_HAS_TRANSFORM 0x80000000u

#define SAVE_REF_OPEN 0x00000001u
#define SAVE_REF_UNLOCKED 0x00000002u
#define SAVE_REF_PICKED 0x00000004u
#define SAVE_REF_DISABLED 0x00000008u
#define SAVE_REF_BROKEN 0x00000010u
#define SAVE_REF_ACTIVATED 0x00000020u
#define SAVE_REF_SCRIPTED 0x00000040u
#define SAVE_REF_OWNED 0x00000080u

/* Quest flags. */
#define SAVE_QUEST_COMPLETED 0x00000001u
#define SAVE_QUEST_FAILED 0x00000002u
#define SAVE_QUEST_ACTIVE 0x00000004u

/* Status-effect flags. */
#define SAVE_EFFECT_ACTIVE 0x00000001u

/* Persistent physics object flags.  These mirror PHYSICS_FLAG_* but the
 * persistence layer deliberately does not include physics headers. */
#define SAVE_OBJECT_FLAG_PERSISTENT 0x00000020u
#define SAVE_OBJECT_STATE_MAX 10u

typedef struct SaveHeader
{
    char magic[4];
    u32 format_version;
    u32 header_size;
    u32 flags;
    u32 game_id;
    u32 world_id;
    u64 save_timestamp;
    u32 payload_size;
    u32 payload_crc32;
    u32 header_crc32;
} SaveHeader;

typedef struct SaveSectionView
{
    u32 type;
    u32 version;
    u32 size;
    u32 payload_offset;
} SaveSectionView;

typedef struct SaveFileView
{
    SaveHeader header;
    SaveSectionView sections[SAVE_MAX_SECTIONS];
    int section_count;
    u32 size;
} SaveFileView;

typedef struct SaveWriter
{
    u8* data;
    u32 capacity;
    u32 size;
    SaveResult error;
    int section_count;
    u32 section_offset;
    bool in_section;
} SaveWriter;

typedef struct SaveReader
{
    const u8* data;
    u32 size;
    u32 pos;
    SaveResult error;
} SaveReader;

typedef struct SaveStatusEffect
{
    u32 id;
    s32 magnitude;
    u32 flags;
} SaveStatusEffect;

typedef struct SavePlayerState
{
    u32 actor_form_id;
    u32 world_id;
    u32 cell_id;
    float position[3];
    float rotation[4];
    float hp;
    float max_hp;
    float ap;
    float max_ap;
    float radiation;
    u32 flags;
    u32 effect_count;
    SaveStatusEffect effects[SAVE_MAX_STATUS_EFFECTS];
} SavePlayerState;

typedef struct SaveInventoryEntry
{
    u32 base_form_id;
    u32 instance_id;
    s32 count;
    float condition;
    u32 flags;
} SaveInventoryEntry;

typedef struct SaveWorldReference
{
    u32 form_id;
    u32 cell_id;
    u32 flags;
    u32 state;
    float position[3];
    float rotation[4];
} SaveWorldReference;

typedef struct SaveQuestState
{
    u32 quest_form_id;
    s32 stage;
    u32 flags;
} SaveQuestState;

typedef struct SaveTimeState
{
    u64 seconds;
    u32 day;
    u32 flags;
} SaveTimeState;

typedef struct SaveMetadata
{
    u32 player_level;
    u32 xp;
    u32 xp_next;
    u32 caps;
    u32 special[7];
    u32 play_time_seconds;
    char location[SAVE_LOCATION_MAX];
} SaveMetadata;

typedef struct PersistentObjectState
{
    u32 form_id;
    u32 base_form_id;
    u32 cell_id;
    u32 flags;
    u32 object_state;
    float position[3];
    float rotation[4];
    float linear_velocity[3];
} PersistentObjectState;

/* One placed actor.  ``flags`` carries the NPC_FLAG_* bits, including the
 * dead bit, so a killed actor stays dead across a load. */
typedef struct SaveNpcState
{
    u32 form_id;
    u32 cell_id;
    u32 flags;
    float health;
    float position[3];
    float yaw;
} SaveNpcState;

typedef struct SaveInfo
{
    int slot;
    u64 timestamp;
    int player_level;
    char location[SAVE_LOCATION_MAX];
    u32 play_time_seconds;
    u32 file_size;
    u32 format_version;
    u32 world_id;
    bool valid;
    SaveResult status;
} SaveInfo;

/* ---- CRC ----------------------------------------------------------------- */

u32 save_crc32_update(u32 crc, const void* data, u32 size);
u32 save_crc32(const void* data, u32 size);

/* ---- writer -------------------------------------------------------------- */

void save_writer_init(SaveWriter* w, u8* data, u32 capacity);
bool save_writer_ok(const SaveWriter* w);
bool save_writer_section_begin(SaveWriter* w, u32 type, u32 version);
bool save_writer_section_end(SaveWriter* w);
bool save_writer_finish(SaveWriter* w, u32 flags, u32 game_id, u32 world_id,
                        u64 timestamp);
void save_writer_u8(SaveWriter* w, u8 value);
void save_writer_u16(SaveWriter* w, u16 value);
void save_writer_u32(SaveWriter* w, u32 value);
void save_writer_i32(SaveWriter* w, s32 value);
void save_writer_u64(SaveWriter* w, u64 value);
void save_writer_f32(SaveWriter* w, float value);
void save_writer_bytes(SaveWriter* w, const void* data, u32 size);
/* Writes exactly SAVE_LOCATION_MAX bytes, zero padded and terminated. */
void save_writer_string(SaveWriter* w, const char* text, u32 field_size);

/* ---- reader -------------------------------------------------------------- */

void save_reader_init(SaveReader* r, const u8* data, u32 size);
bool save_reader_ok(const SaveReader* r);
bool save_reader_exhausted(const SaveReader* r);
bool save_reader_u8(SaveReader* r, u8* out);
bool save_reader_u16(SaveReader* r, u16* out);
bool save_reader_u32(SaveReader* r, u32* out);
bool save_reader_i32(SaveReader* r, s32* out);
bool save_reader_u64(SaveReader* r, u64* out);
bool save_reader_f32(SaveReader* r, float* out);
bool save_reader_bytes(SaveReader* r, void* out, u32 size);
/* Reads a fixed-size string.  Requires a terminating NUL inside the field. */
bool save_reader_string(SaveReader* r, char* out, u32 field_size,
                        u32 out_size);

/* ---- file view ----------------------------------------------------------- */

SaveResult save_format_parse(const u8* data, u32 size, SaveFileView* out);
const SaveSectionView* save_format_find_section(const SaveFileView* view,
                                                u32 type);
bool save_format_is_known_section(u32 type);
bool save_format_finite(const float* values, int count);
const char* save_result_name(SaveResult result);

#ifdef __cplusplus
}
#endif

#endif
