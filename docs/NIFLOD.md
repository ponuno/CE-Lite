# NIF LOD + texture tooling: статус реализации

Дальнейший план и handoff для нового чата: `docs/NIFLOD-NEXT.md`.

Инструментарий для ТЗ `ai_nif_lod_agent_spec_full.md`. ИИ-агент **внешний**:
здесь только детерминированные операции, метрики, рендеры, рецепты и JSON API.
Основная документация и примеры — `tools/niflod/README.md`.

## Что уже работает

### Модели (`tools/niflod/converter.py`)

| Этап ТЗ | Статус | Где |
|---|---|---|
| Asset Graph / hash | NIF↔textures↔animations↔LOD, SHA-256, used_by | `asset_graph.py` |
| 0. Только статика | готово | skinned NIF отклоняется с понятной ошибкой |
| 1. Структура, откат | готово | `agent_api`/CLI, `history/`, `current.npz` |
| 2. Импорт NIF | готово для FNV/FO3 `20.2.0.7` | `importer.py`, `tools/assets/nif.py` |
| 3. Классификация | эвристика-подсказка | `agent_api.classify` |
| 4. Attribute-aware QEM | готово | `optimizer.py` |
| 5. Bethesda-данные | материалы/шейдеры/UV/цвета/нормали/тангесы/ноды сохраняются; коллизия — только по `simplify_collision` | `exporter.py` |
| 6. LOD-система | screen-space policy + hysteresis, LOD0–LOD3, `export-lods` | `lod.py`, `recipes.py` |
| 7. Рендерер | 9 камер, все режимы, difference, HTML viewer/gallery | `renderer.py`, `viewer.py` |
| 8. Метрики | triangle/vertex/material/vertex buffer/silhouette/normal/UV/bbox/area/draw-call | `metrics.py` |
| 9. JSON API | `api` + все операции ТЗ | `agent_api.py` |
| 10. Логика агента | **не входит**: внешняя модель выбирает; есть `candidates` без выбора победителя | `agent_api.py` |
| 11. Персонажи | policy-only (bone/partition/animation budgets); skinning-aware decimation — вне v1 | `character_lod.py` |
| 12. Скрытая геометрия | camera-sampling удаление, alpha-меши пропускаются | `visibility.py` |
| 13. Render optimization | vertex-cache reorder, material batches/HLOD, atlas_uv, impostors | `optimizer.py`, `hlod.py`, `atlas_uv.py`, `impostor.py` |
| 14–17. Рецепты/повтор/кэш | apply/verify/export-lods, hash mismatch — жёсткая ошибка | `recipes.py` |
| 18. Распространение | рецепты без абсолютных путей; ассеты не пишутся | — |
| 19. Версионирование | версии рецепта/инструмента + предупреждение | `recipes.version_warnings` |
| 20. Валидация | NIF health, re-import, материал/UV/bbox/текстуры/collision/hash | `validator.py` |
| 21. Проверка в игре | ручной шаг, `require_game_test: true` | — |
| 22. Collision LOD | real bhkBoxShape/bhkConvexVerticesShape/bhkCapsuleShape + packed mesh, MOPP bypass | `collision_write.py`, `nifpatch.py` |

Ключевое в оптимизаторе:

- позиции свариваются в топологию, UV/цвета/нормальные группы хранятся
  по corner-ам;
- UV-чарты и normal-чарты строятся через union-find, поэтому швы и hard edges
  не рвутся, а после схлопывания вершина снова получает единый UV в чарте;
- quadric-и включают границы, crease, UV-швы и material boundaries;
- `thin_parts`, `outer_silhouette`, `hard_edges`, `uv_seams` можно защищать;
- bbox сохраняется блокировкой крайних вершин;
- экспорт пишет только `NiTriShapeData`/`NiTriStripsData`, остальные блоки
  копируются байт-в-байт.

### Текстуры (`tools/niflod/texture_tool.py`)

| Этап ТЗ | Статус | Где |
|---|---|---|
| T1. Импорт/классификация | DDS/PNG/TGA, diffuse/normal/specular/gloss/glow/mask/foliage/UI/sign_text | `texture/image.py`, `classify.py` |
| T2. Зависимости | NIF → material → texture, duplicates, unused | `texture/deps.py` |
| T3. Варианты разрешения | 100/75/50/25/12.5 %, linked model->texture LOD | `texture/recipes.py`, `texture/lod.py` |
| T4. Семантический resize | premultiplied alpha, normal vector + renormalize, channel-preserving | `texture/resize.py` |
| T5. Текст | OCR опционален; регионы от внешнего агента, `text_mask`, min resolution | `texture/text.py` |
| T6. Текстовые LOD | sharper filter в текстовых прямоугольниках, OCR-сравнение | `texture/text.py` |
| T7. Super-resolution | не реализовано (внешний отдельный режим) | — |
| T8. Сжатие | BC1/BC2/BC3/BC5 + uncompressed RGBA, полный mip chain | `texture/dds_write.py` |
| T9. Mipmaps | semantic-aware, alpha coverage/luminance/normal length stats | `texture/resize.py` |
| T10. Atlas | shelf packer + `atlas_mapping.json`; `atlas_uv` переписывает UV и `BSShaderTextureSet` | `texture/atlas.py`, `atlas_uv.py` |
| T11. Качество | pixel/PSNR/SSIM/alpha/normal/luminance/VRAM/OCR/file size | `texture/metrics.py` |
| T12. JSON API | `api` | `texture/api.py` |
| T13. Рецепты | `texture_recipe.json`, полный набор полей | `texture/recipes.py` |
| T14. Повтор без ИИ | apply/verify, hash mismatch | `texture/recipes.py` |
| T15. Связь с моделями | `manifest` (model/materials/textures/recipes) | `texture/deps.py` |
| T16. Batch | `apply-folder` + отчёт | `texture/recipes.py` |

## Asset Graph, профилирование и batch

- `asset_graph.py` — NIF → meshes/materials/textures/animations/collision/LOD,
  SHA-256, размеры, `used_by_models`, LOD-связи; loose-файлы и BSA-архивы,
  кэш метаданных по mtime+size, параллельный разбор (`--jobs`).
- `profiling.py` — triangles/vertices/draw calls/texture VRAM/animation/
  collision/streaming size, hotspots и рекомендации.
- `material_analysis.py` — material batches, near-duplicates, alpha modes,
  draw-call opportunities.
- `planner.py` — детерминированная цепочка операций с rationale; решение
  принимает внешний агент.
- `collision.py` — анализ bhk и collision-LOD policy (без записи collision в NIF).
- `asset_tool.py` — `scan/profile/generate-candidates/optimize/validate/report`.
- `pipeline.py` — вся цепочка одной командой, с отчётом экономии и очередью
  ручной проверки.

```powershell
py -3.13 tools/niflod/asset_tool_entry.py scan extracted/ --out build/asset_graph.json `
    --cache build/graph_cache.json --jobs 4
py -3.13 tools/niflod/asset_tool_entry.py scan --game "D:/FNV/Data" --include-bsa `
    --out build/game_graph.json
py -3.13 tools/niflod/asset_tool_entry.py profile --graph build/asset_graph.json --out build/profile_report.json
py -3.13 tools/niflod/asset_tool_entry.py generate-candidates extracted/ --out build/candidates --limit 5
py -3.13 tools/niflod/asset_tool_entry.py optimize extracted/ --recipes build/recipes --out build/optimized --dry-run
py -3.13 tools/niflod/asset_tool_entry.py optimize extracted/ --recipes build/recipes --out build/optimized --backup
py -3.13 tools/niflod/asset_tool_entry.py validate build/optimized --out build/validation --recipes build/recipes
py -3.13 tools/niflod/asset_tool_entry.py report build --out build/report
py -3.13 tools/niflod/asset_tool_entry.py pipeline extracted/ --out build --jobs 4 --recipes build/recipes
```

`pipeline` пишет `pipeline_report.json` с этапами, экономией
bytes/triangles/draw calls/VRAM, stale-рецептами и `manual_review`
(hash mismatch, import error, validation fail). `--dry-run` останавливается до
кандидатов и оптимизации; `--skip-candidates` полезен, если кандидаты уже
сделаны внешним агентом.

## Быстрый запуск

```powershell
# модель
py -3.13 tools/niflod/converter.py analyze model.nif --json
py -3.13 tools/niflod/converter.py simplify model.nif --out out/model `
    --ratio 0.5 --size 512 --export --recipe out/model/recipe.json
py -3.13 tools/niflod/converter.py apply-recipe model.nif out/model/recipe.json --out out/applied
py -3.13 tools/niflod/converter.py verify-recipe model.nif out/model/recipe.json
py -3.13 tools/niflod/converter.py lod-policy model.nif --out out/lod_policy.json
py -3.13 tools/niflod/converter.py hlod a.nif b.nif --out out/hlod --ratio 0.25
py -3.13 tools/niflod/converter.py impostor tree.nif --out out/impostor
py -3.13 tools/niflod/converter.py impostor-atlas tree.nif --out out/impostor --views 8
py -3.13 tools/niflod/converter.py particle-atlas smoke.dds spark.dds --out out/particles
py -3.13 tools/niflod/converter.py runtime-lod out/model/recipe.json --out out/runtime
py -3.13 tools/niflod/converter.py ingame-report base.csv cand.csv --out out/ingame.json --compare base.csv cand.csv
py -3.13 tools/niflod/converter.py orchestrate extracted/ --out build/orchestrator --ratios 0.5 0.3
py -3.13 tools/niflod/converter.py view model.nif --optimized out/applied/model.nif --out out/view --open
py -3.13 tools/niflod/converter.py gallery --session out/session --out out/gallery --open

# текстура
py -3.13 tools/niflod/texture_tool.py analyze texture.dds --json
py -3.13 tools/niflod/texture_tool.py optimize texture.dds --out out/tex `
    --ratio 0.5 --semantic diffuse --recipe out/tex/texture_recipe.json
py -3.13 tools/niflod/texture_tool.py verify-recipe texture.dds out/tex/texture_recipe.json
py -3.13 tools/niflod/texture_tool.py lod-plan texture.dds --out out/tex/texture_lod_plan.json
py -3.13 tools/niflod/texture_tool.py lod-export texture.dds --out out/tex/lods
py -3.13 tools/niflod/texture_tool.py atlas a.dds b.dds --out out/atlas `
    --atlas-path textures/atlas/props.dds
py -3.13 tools/niflod/texture_tool.py view texture.dds `
    --optimized out/tex/outputs/texture_512x512.dds --out out/tex_view --open

# API для внешней модели
py -3.13 tools/niflod/converter.py api model.nif --session out/session
py -3.13 tools/niflod/texture_tool.py api texture.dds --session out/tex_session
```

## Тесты

```powershell
py -3.13 -B -m unittest discover -s tools/niflod/tests
py -3.13 -B -m unittest discover -s tools/niflod/texture/tests
python -B -m unittest discover -s tools/assets
```

## Известные ограничения и следующий шаг

1. **Oblivion NIF `20.0.0.5`** — текущий reader поддерживает только
   FNV/FO3 `20.2.0.7` (BSVER 34). Нужен отдельный reader или надёжный
   конвертер; сейчас инструмент явно сообщает о неподдерживаемой версии.
2. **Атласы** — операция `atlas_uv` переписывает UV и
   `BSShaderTextureSet`-ссылки; сам атлас собирает texture-tool, а
   совместимость материалов проверяет `material_analysis.atlas_groups`.
3. **Скрытая геометрия** — camera-sampling pass есть; PVS/occlusion и
   alpha-cutout учёт не реализованы.
4. **HLOD** — материальные батчи + standalone NIF/OBJ; BSA/world links не
   выполняются, но `atlas_uv`/`merge_materials` можно применять до HLOD.
5. **Impostors** — crossed/single quads + multi-view atlas с UV mapping и
   coverage; runtime shader не генерируется.
6. **Character LOD** — policy + read-only `skinning` (NiSkinInstance/
   NiSkinData/NiSkinPartition, weights, partitions); skinning-aware decimation
   и перенос весов не включены, destructive export блокируется.
7. **Channel packing / super-resolution** — зарезервированы в рецептах, но
   детерминированно не применяются.
8. **Runtime LOD hysteresis** — `runtime-lod` экспортирует JSON/C header и
   reference state machine; in-game логи разбирает `ingame-report`, но сами
   замеры и A/B прогоны остаются ручными.
9. **OCR** — `pytesseract` опционален; внешний агент может передать регионы
   через API, инструмент проверит пиксельную ошибку и (при OCR) строку.
10. **Asset Graph** — `--include-bsa` индексирует архивы, но BSA-записи
    хэшируются только с `--hash-bsa` и не извлекаются автоматически.
11. **Collision** — `simplify_collision` пишет реальные
    `bhkBoxShape`/`bhkConvexVerticesShape`/`bhkCapsuleShape` или переписывает
    `hkPackedNiTriStripsData`, сохраняет transform/material и обходит stale
    MOPP. Перестройка MOPP и проверка загрузчиком игры ещё не сделаны.
