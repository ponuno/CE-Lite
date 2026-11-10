# niflod: план дальнейшего развития (handoff для нового чата)

Дата: 2026-11-11. Последний функциональный коммит: `9197191`
(`niflod: HLOD foliage billboards and version migration docs`), ветка `main`,
remote `git@github.com:ponuno/CE-Lite.git`. Точную вершину смотрите через
`git log -1` (после него могут идти только docs-коммиты).

Основная документация: `tools/niflod/README.md`, `docs/NIFLOD.md`,
промпт агента: `docs/AGENT_PROMPT.md`.

## 0. Статус выполнения

- **M0 — сделано**: `.gitattributes`, безопасный
  `tools/niflod/tools/normalize_eol.py`, `--dry-run`/`--backup` для batch
  `optimize`/`apply-folder`, GitHub Actions на Python 3.13, предупреждения в
  README.
- **M1 — сделано**: `scan --include-bsa/--hash-bsa`, кэш графа по mtime+size,
  `--jobs N` с детерминированным порядком, `asset-tool pipeline`,
  `manual_review` по hash mismatch/import error/validation fail, stale recipes,
  отчёт экономии bytes/triangles/draw calls/VRAM.
- **M2 — в основном сделано**: `texture-tool atlas` собирает атлас + mapping,
  `atlas_uv` переписывает UV и `BSShaderTextureSet`-ссылки, есть clamp policy и
  UV-seam check; `merge_materials`, `material_analysis.atlas_groups` и
  draw-call метрики по material state. Осталось прогнать приёмку на 3–5
  реальных объектах и связать атлас с HLOD.
- **M3 — в основном сделано**: реальные `bhkBoxShape`,
  `bhkConvexVerticesShape`, `bhkCapsuleShape`, packed box/simplified mesh,
  сохранение transform/Havok scale/filter/material, обход stale MOPP,
  `simplify_collision`, collision-проверки в validator и
  `collision_recipe.json` в отчёте. Осталось: перестройка MOPP вместо обхода и
  проверка загрузчиком игры.
- **M4 — частично**: `skinning.py` читает `NiSkinInstance`/`NiSkinData`/
  `NiSkinPartition`, проверяет веса, unweighted vertices, influences и
  bone-index ranges; `character-lod --nif` добавляет анализ в policy;
  importer работает в explicit read-only режиме, а exporter отказывается
  менять vertex/triangle count у skinned-модели. Осталось: decimation внутри
  partitions, перенос/нормализация весов, регенерация partitions и animation
  LOD runtime.
- **M5 — в основном сделано**: `runtime-lod` экспортирует `lods[]` в JSON и
  C header со state machine; есть reference hysteresis, `ingame-report` для
  CSV/JSONL (FPS, frame time, draw calls, CPU/GPU, VRAM, stalls, transitions,
  oscillations) и A/B verdict. Осталось: реальные замеры на 3DS/Azahar.
- **M6 — в основном сделано**: multi-view impostor atlas + UV mapping +
  silhouette/alpha coverage, alpha-aware particle atlas, overdraw estimate,
  spawn-rate policy, foliage LOD policy и `hlod --billboard-foliage` для
  alpha-листвы. Runtime shader — следующий шаг.
- **M7 — сделано**: детерминированный orchestrator (classifier → planner →
  candidates → metrics/validator critics), лимиты времени/кандидатов,
  decision history, manual review и повторный запуск без кандидатов при
  совпадении source/output hash. ИИ остаётся внешним (0 вызовов).
- **M8 — в основном сделано**: единый `report/index.html` (graph, hotspots,
  assets, savings, candidates, manual review, artifacts), examples без
  абсолютных путей, README/docs обновлены. Осталось: package/version
  migration polish.

## 1. Где мы сейчас

Инструмент — детерминированный asset pipeline, ИИ только анализирует и
выбирает параметры. Уже работают:

- импорт/экспорт статических NIF `20.2.0.7` (FNV/FO3);
- attribute-aware QEM с UV-чартами, normal-чартами, hard edges, vertex colors,
  tangents, material boundaries, `preserve_bbox`;
- material rules (`metal/glass/skin/text/dirt/wood/fabric`);
- hidden-geometry removal по camera sampling (64 направления / 128×128);
- screen-space LOD policy + hysteresis (`lod-policy`);
- HLOD merge по материалам + standalone NIF/OBJ;
- impostors (crossed/single billboard);
- texture pipeline: DDS/PNG/TGA, semantic resize, normal-aware mips,
  DDS BC1/BC2/BC3/BC5, recipes, linked texture LOD, atlas packer;
- HTML NIF viewer + gallery выбора моделей, HTML texture viewer;
- Asset Graph, profiling, material analysis, planner, collision analysis;
- batch `asset-tool scan/profile/generate-candidates/optimize/validate/report`;
- recipe system с проверкой `source_sha256`/output hash и версиями.

Тесты на момент коммита:

```text
tools/assets                          110 OK
tools/niflod/tests                     71 OK
tools/niflod/texture/tests             18 OK
```

## 2. Важное состояние репозитория

- Рабочий Python: `py -3.13` (у devkitPro `python` нет numpy).
- Не запушить: `tools/decompcc/cc1_target.json` (посторонняя локальная правка)
  и случайный untracked-файл `", x[source], f[size])\nEOF"`.
- Сгенерированные артефакты в `tools/niflod/variants`/`outputs` не входят в git.
  Часть JSON/логов там была обнулена при аварии с нормализацией переводов строк;
  бинарные NIF/текстуры/рендеры и stage-логи уцелели. Рецепт utility pole можно
  пересобрать из `variants/fnv/utilitypolewsingle01/stage9.jsonl`.
- **Никогда не нормализовать переводы строк через
  `open(p,'wb').write(open(p,'rb').read()...)`** — это сначала обнуляет файл.
  Читать в память, закрывать, потом писать. `.gitattributes` уже добавлен;
  для ручных правок использовать `tools/niflod/tools/normalize_eol.py`.
- NIF reader поддерживает только FNV/FO3 stream (`20.2.0.7`, BSVER 34).
  Oblivion `20.0.0.5` пока не читается.

## 3. Следующие приоритеты

Порядок учитывает уже сделанное и твой приоритет «draw calls и реальная
стоимость важнее слепого decimate».

### M0. Стабилизация и защита данных (1–2 дня) — сделано

Задачи:

- добавить `.gitattributes` (LF для текста, binary для ассетов);
- добавить скрипт безопасной нормализации `tools/niflod/tools/normalize_eol.py`
  (read → close → write), без truncation;
- добавить `--dry-run`/backup для batch-команд;
- CI: GitHub Actions на `py -3.13`, установка `numpy/Pillow/scikit-image`,
  прогон трёх test suites;
- зафиксировать в README предупреждение про generated artifacts и `py -3.13`.

Приёмка: CI зелёный; `git diff --check` чистый; тесты 154+.

### M1. Asset Graph: BSA, кэш, полный batch (3–5 дней) — сделано

Сейчас `asset_graph.py` сканирует loose-файлы. Нужно:

- `scan --game DATA --include-bsa` через `gamefs.GameFiles`:
  индексировать NIF/текстуры/анимации из BSA, опционально хэшировать;
- кэш графа по mtime+size, чтобы не перечитывать гигабайты;
- `asset-tool pipeline input/ --out build/`: scan → profile → hottest → optional
  candidates → optimize → validate → report одной командой;
- параллельные jobs (`--jobs N`) с детерминированным порядком отчёта;
- очередь `manual_review` по hash mismatch/import error/validation fail;
- отчёт: сэкономленные bytes/VRAM/triangles/draw calls, stale recipes.

Файлы: `asset_graph.py`, `asset_tool.py`, `profiling.py`, новый `pipeline.py`.
Приёмка: папка/`Data` сканируется; отчёт воспроизводим; повторный scan из кэша
быстрее; ни один ассет не оптимизируется при несовпадении hash.

### M2. Material batching, atlas и UV rewrite (5–7 дней) — в основном сделано

Самое ценное после LOD: уменьшить draw calls.

- группировать меши по полному material state (shader/alpha/wrap/blend);
- `merge_materials` как детерминированная операция рецепта;
- texture atlas только для совместимых материалов;
- **UV rewrite в NIF**: `uv' = uv * scale + offset` для каждого меша;
- проверка новых UV-швов/материалов/текстур после atlas;
- обновить `material_analysis.py` и `hlod.py`, чтобы HLOD использовал atlas;
- валидатор: draw calls до/после, texture references, UV seams.

Приёмка: тестовый набор из 3–5 объектов с общим материалом даёт меньше
draw calls; NIF открывается; UV/текстуры не ломаются; есть recipe-операция
`atlas_uv` с хэшем.

### M3. Collision LOD: запись, не только анализ (4–6 дней) — в основном сделано

Сейчас `collision.py` только читает bhk.

- парсить/писать `bhkPackedNiTriStripsData` (vertices, triangles, subparts);
- поддержать `bhkBoxShape`, `bhkConvexVerticesShape`, `bhkCapsuleShape`;
- collision LOD policy: near mesh / mid convex / far box;
- Havok scale (`7.0`) и transforms не терять;
- операция рецепта `simplify_collision` + `collision_recipe.json`;
- валидация: shape count/types, bbox, no degenerate triangles, NIF reimport.

Приёмка: render mesh не меняется; collision triangles уменьшаются; игра/загрузчик
принимает NIF; исходный файл не тронут.

### M4. Skinning / animation LOD (8–12 дней) — policy + read-only анализ

Самый рискованный блок, делать после статики.

- читать `NiSkinInstance`, `NiSkinPartition`, bone palette, weights;
- decimate только внутри совместимых partition/weight-групп;
- перенос/нормализация весов, повторная генерация partitions;
- `character_lod.py` уже даёт policy (bones/partitions/anim Hz/facial/cloth);
- отдельный LOD головы/лица; отключение facial/cloth на дистанции;
- animation LOD: снижение частоты обновления, а не только числа костей;
- validator: скелет, weights, partitions, animation refs, bbox.

Приёмка: NPC-модель открывается; анимации не ломаются; веса нормализованы;
skin partitions валидны; LOD-политика применяется детерминированно.

### M5. Runtime LOD и in-game profiling (5–7 дней) — в основном сделано

- экспортировать `lods[]` из recipe в C-заголовок/JSON для 3DS runtime;
- screen-size thresholds + hysteresis state machine (enter/exit px);
- связать с F3M/`platform/fnvload` (если следующий шаг — 3DS);
- in-game лог: FPS, frame time, draw calls, CPU/GPU, VRAM, streaming stalls;
- сравнение LOD-переходов в Azahar/на железе;
- сохранять замеры в `platform/results`/отчёт.

Приёмка: LOD переключается по размеру на экране, без дребезга; метрики
собираются; есть A/B отчёт.

### M6. Particles / foliage / impostors (3–5 дней) — в основном сделано

- octahedral impostor atlas вместо простых quads;
- alpha-aware mipmaps и coverage metrics для листвы;
- particle atlas, spawn-rate policy, overdraw estimate;
- billboard LOD для деревьев/кустов в HLOD;
- texture atlas для foliage с проверкой alpha coverage.

Приёмка: silhouette/alpha coverage в допуске; overdraw снижен; визуальное
сравнение без «дыр».

### M7. Автоматический оркестратор агента (4–6 дней) — сделано

Роли уже описаны в `docs/AGENT_PROMPT.md`; нужен оркестратор:

- Classifier → Planner → Candidates → Vision/Metrics critics → Validator;
- очередь hot assets из `profile_report.json`;
- лимиты времени/кандидатов/стоимости;
- автоматический `needs_review` при провале;
- сохранение decision history и рецепта;
- запрет менять файлы вне разрешённых операций.

Приёмка: один запуск на папку даёт отчёт + рецепты + очередь ручной проверки;
повторный запуск не вызывает ИИ, если рецепт и output hash совпали.

### M8. Полировка и распространение (2–3 дня) — в основном сделано

- единый `report/index.html`: asset graph, hotspots, кандидаты, viewers,
  savings, manual review;
- `docs/` обновить под новые команды;
- пример набора профилей и рецептов без абсолютных путей;
- package/requirements, версии рецептов, миграция.

## 4. Конкретные технические заметки

### Collision

`nif.py` читает `hkPackedNiTriStripsData`, `collision_write.py` пишет его
обратно. Сохраняются Havok scale, subpart filter/material, welding info (0) и
transform из `bhkRigidBodyT`. При изменении треугольников старый MOPP
становится невалидным, поэтому rigid body переключается напрямую на packed
shape, а MOPP-блок остаётся неиспользованным. Не менять collision, если в
recipe нет явной операции `simplify_collision`. Следующие шаги: настоящие
`bhkBoxShape`/`bhkConvexVerticesShape` блоки, перестройка MOPP и проверка
NIF в игре.

### Atlas и UV

`texture/atlas.py` отдаёт `uv_scale`/`uv_offset`. Реализовано в
`atlas_uv.py`: операция рецепта `atlas_uv` применяет mapping только к
материалам, чьи diffuse-текстуры вошли в атлас, поддерживает `clamp`
(`error`/`clamp`/`allow`), проверяет UV seams и меняет
`BSShaderTextureSet`-ссылки в копии NIF. Ограничения: переписывается только
первый UV set; normal/glow-каналы нужно включать в атлас отдельно или
оставлять без изменений; `merge_materials` меняет только нормализованную
модель, а не блоки NIF.

### Skinning

Нельзя сливать вершины с разными bone influences/weights/partitions. Сначала
разбить по skin partitions, decimate внутри, затем перенести веса и
перенормализовать. Morph targets/dismemberment — отдельные проверки.

### Runtime

Recipe уже содержит `enter_px`, `exit_px`, `min_distance`, `max_distance`,
`screen_error_limit`. Runtime должен хранить текущий LOD и переключать:
вниз при `size <= enter_px`, вверх только при `size >= exit_px`.

## 5. Тесты и приёмка

Перед каждым коммитом:

```powershell
python -B -m unittest discover -s tools/assets
py -3.13 -B -m unittest discover -s tools/niflod/tests
py -3.13 -B -m unittest discover -s tools/niflod/texture/tests
git diff --check
```

Добавлять тесты на:

- BSA scan/кэш;
- atlas UV rewrite + validation;
- collision patch/reimport;
- skin partition decimation;
- runtime LOD hysteresis;
- batch pipeline с hash mismatch/manual review.

## 6. Что нельзя ломать

- Исходные NIF/DDS не изменяются.
- Recipe применяется только при совпадении `source_sha256`/output hash.
- `material_changes`/`texture_changes` = 0, если это не явная atlas-операция.
- UV seams/hard edges/vertex colors/tangents сохраняются.
- NIF остаётся читаемым нашим parser и игрой.
- Все операции имеют rollback/историю.
- ИИ не редактирует бинарные NIF/DDS напрямую.

## 7. Первые шаги в новом чате

1. Прочитать `docs/NIFLOD-NEXT.md`, `tools/niflod/README.md`,
   `docs/NIFLOD.md`, `docs/AGENT_PROMPT.md`.
2. Проверить состояние:

```powershell
git status --short
git log -1 --oneline
py -3.13 -B -m unittest discover -s tools/niflod/tests
py -3.13 -B -m unittest discover -s tools/niflod/texture/tests
```

3. Не трогать `tools/decompcc/cc1_target.json`.
4. M0–M3 и M5–M8 закрыты в основном; M4 (skinning) — policy + read-only
   analysis с защитой от destructive export. Остались только пункты, которым
   нужны внешние условия: Havok MOPP rebuild, runtime shader для impostor,
   реальные замеры на 3DS/Azahar и skinning-aware decimation.
5. После каждого этапа — коммит + push в `origin/main`.

## 8. Шаблон первого сообщения для нового чата

```text
Продолжаем развивать niflod в C:\Users\vasya\Documents\CELite.

Сначала прочитай docs/NIFLOD-NEXT.md, tools/niflod/README.md,
docs/NIFLOD.md и docs/AGENT_PROMPT.md. Проверь git status и прогони
три набора тестов через py -3.13.

Текущая цель: следующий milestone из docs/NIFLOD-NEXT.md.
Работай только с tools/niflod/, docs/ и tools/assets/nif.py; не трогай
tools/decompcc/cc1_target.json и посторонние untracked-файлы.

ИИ остаётся внешним: добавляй детерминированные операции, метрики,
рецепты и тесты. После этапа — commit и push в origin/main.
```
