# CHQ1 — dialogue-tier character manifest

The world tier maps a base FormID to `characters/<key>.c3m` through
`characters.idx` (`CHR1`). The dialogue tier needs a second, independent asset
root because its textures are much larger; `characters_hq.idx` is that link.

| | |
|---|---|
| Magic | `CHQ1` |
| Version | 1 |
| Little-endian | yes |
| Writer | `tools/assets/character_hq.py` |
| Reader | `platform/fnvload/character_detail.c` |

```text
header:
  char magic[4] = "CHQ1"
  u16 version = 1
  u16 count

per row (48 bytes):
  u32 base_form_id
  char key[32]          # same key as the world C3M, NUL-padded
  u32 appearance_hash   # crc32(character.appearance_key())
  u32 outfit_hash       # crc32(normalised body model path)
  u16 max_texture       # 512 for the first delivery
  u16 flags             # bit 0: humanoid
```

## Asset root

```text
<root>/characters_hq.idx
<root>/characters/<key>.c3m
<root>/textures/...        # paths inside the C3M are relative to <root>
```

The runtime prefixes `<root>` to every texture path from the C3M and adopts the
loaded body into the normal character cache under the key `hq:<key>`. The
prefix prevents a collision with a world body and lets the same texture
preloader handle both tiers.

## Compatibility

A missing manifest is not an error; the conversation stays on the world tier.
A row whose C3M is missing or corrupt fails that variant, and the world body
continues to be drawn. The appearance/outfit hashes are stored for invalidation
when NPC outfit editing is implemented; the current runtime does not change an
NPC's worn outfit, so it cannot yet compare them at run time.
