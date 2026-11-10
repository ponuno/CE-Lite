# T3X texture container contract

Status: repository-side usage contract. The container itself is produced by
devkitPro's `tex3ds`; this project does not redefine its byte layout.

## 1. Role

`.t3x` files are the runtime texture blobs referenced by F3M mesh records.

Producer chain:

```text
DDS/PNG/TGA -> convert_textures.py / convert_cell.py / convert_world.py
            -> tex3ds -> .t3x
```

Consumer:

```text
Tex3DS_TextureImportStdio() in platform/fnvload/render_f3m.c
```

## 2. Supported payloads

| Use | Format | Notes |
|---|---|---|
| Diffuse / detail | ETC1 or ETC1A4 | ETC1A4 when alpha is required |
| Normal map | RGB8 (24-bit) | no block compression |
| Sky cloud plane | ETC1 | optional |

The converter uses `tex3ds` to pad dimensions to powers of two and generate
mipmaps unless a command disables them. Mip policy is a runtime/debug concern;
see `mips.txt` / `nomip.txt`.

## 3. Memory and hardware rules

- Textures should live in VRAM. PICA200 sampling of compressed textures from
  linear memory is not a supported hardware path; Azahar may tolerate it while
  hardware hangs or renders incorrectly.
- If VRAM allocation fails, the loader may retry in linear memory, but this is
  a fallback and must be logged.
- Texture data is immutable after upload. The runtime never writes `.t3x`
  files.
- The path-keyed cache may share one texture between resident cells. Freeing a
  texture is deferred until no resident cell references it and a safe frame
  point has been reached.

## 4. Path rules

- F3M stores a path relative to the asset root, using `/` separators.
- The world catalog has one shared `textures/` root; per-cell files do not
  embed absolute paths.
- A missing texture is a recoverable runtime error: log it, use the fallback
  colour/white texture, and continue. It must not crash the world load.

## 5. Validation

A texture conversion is valid when:

1. the output file exists and is non-empty;
2. `Tex3DS_TextureImportStdio` (or the converter's tex3ds step) succeeds;
3. dimensions are within the configured maximum;
4. alpha is preserved for materials that require it;
5. normal maps remain RGB8 and are not ETC1-compressed.

## 6. Compatibility

The `.t3x` container version is owned by `tex3ds`. If a future devkitPro
release changes it, keep the current converter/runtime pair working until a
migration is recorded in `docs/decisions/`.
