# Handoff: Fallout: New Vegas на New 3DS (2026-11-09)

Это краткая точка входа для нового чата. Полная история — `docs/continue.md`.

## Stage 5 M5b: world render fidelity (2026-11-10)

- **Земля:** `esm.py` читает `BTXT`/`ATXT`/`VTXT`/`VCLR`/`VNML`;
  `terrain_bake.py` композитит 4 базовых квадранта и до 6 альфа-слоёв в
  одну `textures/terrain/<gx>_<gy>.t3x` (тайлинг 2.0/квадрант, VCLR-
  модуляция). Это вернуло дороги, песок и щебень Goodsprings.
- **Деревья:** `TREE` со `.spt` превращается в две скрещённые плоскости
  по `OBND` с `textures/trees/billboards/<edid>.dds`; 311 REFR в регионе.
- **Небо:** `convert_world.py` кладёт `textures/sky/nv_wastelanduppersky.t3x`
  (+ horizon clouds). Runtime рисует градиентный купол, проецирует облачную
  текстуру на верхнюю полусферу и включает PICA-туман 1..60000.
- **Свет:** направление солнца фиксировано в мире и переводится в view-space
  каждый кадр; ambient поднят до 0.48.
- **DXT3/DXT5 alpha:** `dds.py` терял альфа-блок (цветовой блок перезаписывал
  alpha 255). Теперь прозрачность сохранена: кусты-билборды, вывески, окна и
  стекло рисуются с alpha-test/blend, а не сплошными прямоугольниками.
- **Detail-карта земли:** поверх запечённого атласа runtime подмешивает
  базовую текстуру квадранта, тайлящуюся 8× (TEV stage 1, 25%); `FLAG_DETAIL`
  в F3M, `normal_tex` = detail-карта.
- **FPS:** backface culling по `two_sided` + frustum culling ячеек/LOD.
- **Память:** `CTRU_HEAP_SIZE` 72 МиБ (stage 3 требует запас), `CTRU_LINEAR_SIZE`
  12 МиБ; сумма 84 МиБ из 96 МиБ heap-области. 64/16 и 68/12 давали
  длительную паузу stage 3 на `LoadForm ~62k`, поэтому heap возвращён к 72,
  а linear увеличен за счёт VirtualAlloc-арены (она не используется).
- **Регион Goodsprings 30 ячеек** (512 terrain, 128 textures, cell budget
  25000): 808k треугольников, 16 LOD, ~35 МиБ на SD; Azahar 400% CPU:
  5 resident + 1 LOD, ~38 текстур, 3,5 МиБ linear free, **~30 FPS**.
- **Режимы:** `worldonly.txt` — free-fly; `worldgame.txt` (вместе с
  `worldonly.txt`) — тот же каталог, но с капсулой игрока, гравитацией и
  коллизией по resident-ячейкам. Двери пока не активируются.
- **Не сделано:** весь WastelandNV, погодные `WTHR`-пресеты, NPC, вода
  `NNAM`, object LOD, world-game переходы в интерьеры (двери уже пишутся
  в `.game`, но в `worldgame` не активируются).
- **Stage 3:** финальная сборка проходит `LoadDataFiles returned 1` на
  `FalloutNV.min.esm` (11,2 с, Azahar). Полный ESM в Azahar снова упирается
  в известное долгое чтение на `LoadForm 61591` (одинаково при 64/68/72 МиБ
  heap), поэтому heap возвращён к 72 МиБ; полный прогон на железе — за
  пользователем.
- **Сборка:** `2026-11-10T04:56:51Z-b282b7e056b5`; `fnvload.3dsx` SHA256
  `1C4570B417CC7BA9DB6887EDE07F9BB246E8A3AC08394E49F474EC3392532FB8`.
  Артефакты: `%LOCALAPPDATA%\Temp\opencode\fnv-m5b-2026-11-10T04-56-51Z-b282b7e056b5\`.
  Готовый регион: `D:\fnv-world-goodsprings` (258 файлов, 34,6 МиБ).
- Тесты: `python -B -m unittest discover -s tools/assets -p 'test_*.py'`
  — 96 тестов.

## Stage 5 M5: per-cell world (2026-11-10)

- `tools/assets/convert_world.py` конвертирует exterior WRLD в
  `cells/<gx>_<gy>.f3m` (F3M1) + `.game` (G5M1), `lod/<bx>_<by>.f3m`
  и `world.idx` (`W5M1`, writer/reader — `world_index.py`). ESM и BSA
  открываются один раз, модели/текстуры кэшируются между ячейками;
  `_world_cache.json` пропускает неизменившиеся ячейки, `--rebuild` —
  форсирует. Terrain-швы сглаживаются по соседним `LAND` без хранения
  всех мешей (`TerrainEdges`).
- Runtime: `world.c/.h` читает индекс, держит плюс-образный ring из
  5 ячеек и один LOD-блок, выгружает дальние до загрузки новых.
  `render_f3m` получил `f3m_load_cell_file`/`f3m_reload_cell_file` и
  path-keyed texture cache с refcount (общий для всех resident-ячеек).
  `game_data_read_scene`/`game_data_scene_free` дают per-cell G5M без
  глобального singleton; `collision_set_cell_source` направляет
  коллизию в resident-ячейки.
- Режим: `sdmc:/3ds/fnv/worldonly.txt` (пустой — каталог по умолчанию,
  строка с `/` — свой путь) запускает free-fly `world_run.c`.
  `spawn.txt` — `x y z yaw_deg [pitch_deg]`; `autoplay.txt` `look`
  стоит и вращается, иначе летит вперёд (1800 кадров).
- Проверено в Azahar (сборка `2026-11-10T02:08:42Z-86f517d0b697`):
  Goodsprings 30 ячеек (`--region=-20,-2,-15,2`), 16 LOD-блоков,
  ~19 МиБ на SD, 5 resident + 1 LOD, 28–31 текстура, linear free
  **2,0–2,5 МиБ**, ~23 FPS при 400% CPU; финальный прогон — 1800 кадров,
  `world: flew 1800 frames`, без падений. Дома (SCOL
  `SCOLgsDocHouse02`) и дороги рисуются.
- Ограничение: ячейка грузится целиком, а `--max-cell-triangles`
  (по умолчанию 20 000) отбрасывает часть объектов в плотных ячейках.
  Приоритет: SCOL/architecture (дома) → ACTI/CONT/TERM/FURN → декор;
  `--max-model-triangles` (40 000) отсекает гигантские SCOL (кукуруза,
  заборы). Следующий шаг — разделить terrain/props или резать props на
  под-чанки, чтобы держать все объекты при 1,5–2 МиБ запаса.
- Тесты: `python -B -m unittest discover -s tools/assets -p 'test_*.py'`
  — 86 тестов, включая `test_world_index.py` и `test_world_convert.py`.
- Опции: `convert_world.py --dry-run` перечисляет ячейки;
  `--cell-reports` пишет JSON на ячейку; `--no-normal-maps`,
  `--max-texture 64`, `--lod-max-texture 64` — рабочий бюджет для 3DS.

## Stage 5 M1/M2 (2026-11-10, играбельный terrain-срез)

- `esm.py` читает `REFR.XTEL` (`RefInfo.teleport`: form ID, позиция,
  поворот, flags) и держит `refs_by_id`; `RefInfo.teleport` покрыт тестом.
- `tools/assets/game_data.py` — writer/reader `G5M1`: terrain 33×33 на
  ячейку, spawn, двери (`XTEL`) и зарезервированные static shapes.
  `convert_area.py --game-data [--spawn x,y,z[,yaw]]` пишет `area.game`
  рядом с `area.f3m`; двери ищутся по мировой позиции (persistent REFR).
- Runtime разделён: `render_f3m.c/.h` (F3M1/F3M2 + GPU + draw),
  `stream.c/.h` (кольцо 3×3 + lod), `game_data.c/.h` (G5M1),
  `collision.c/.h` (terrain heightfield), `player.c/.h` (капсула,
  гравитация, ввод), `hud.c/.h` (нижний экран), `game.c/.h` (fixed step).
  `render_test.c` остался debug-просмотрщиком.
- Режимы: `play.txt` — stage 5 после stage 3; `gameonly.txt` — сразу
  stage 5; `renderonly.txt` — stage 4; `autoplay.txt` — unattended
  (1800 кадров, идёт вперёд и поворачивает).
- Проверено в Azahar (сборка `2026-11-10T…`, Goodsprings 3×3,
  `area.game` 40 504 байт, 14 дверей): 600 кадров, игрок на terrain,
  `grounded 1`, streaming 10 resident, linear free 6,77 МиБ → 1,05 МиБ,
  FPS ~30 на 100% CPU. Stage 4 после refactor тоже 600 кадров без ошибок.
- Ограничение этой вехи: статика (стены/дома) и двери ещё не
  обрабатываются — M3 (bhk) и M4 (`interact.c` + interior scene) дальше.

### Stage 5 M3 (2026-11-10, static collision)

- `nif.py` читает bhk: `bhkCollisionObject` → `bhkRigidBody(T)` →
  `bhkMoppBvTreeShape` → `bhkPackedNiTriStripsShape`/`hkPackedNiTriStripsData`,
  а также box/convex/capsule/sphere/list/transform. Havok-геометрия
  масштабируется на `HAVOK_SCALE = 7.0`; convex/capsule/sphere сводятся к OBB,
  packed tri-strips остаются треугольниками.
- `convert_area.py --game-data` пишет в `area.game` 61 shape / 3852
  треугольника для Goodsprings 3×3; каждый shape имеет world AABB.
- Для финальной площади `--include-ref 0x1055e0` (салун) и
  `--include-ref 0x10636f` (дверь) добавляют persistent-REF, которые не
  попадают в `--max-refs`: 8 ячеек, 70 shape / 4602 треугольника,
  `area.f3m` 4,35 МиБ, `area.game` 128 552 байта, budget OK.
- `collision.c`: OBB против AABB игрока (15-осевой SAT) и triangle mesh
  (sphere samples вдоль капсулы); горизонтальные поверхности выше terrain
  поддерживают полы зданий, дороги остаются за terrain heightfield.
- Проверено в Azahar: спавн на полу салуна (`spawn.txt`), игрок упирается
  в стену и скользит вдоль неё, сквозь стену не проходит. В финальной
  площади спавн в Goodsprings (`-71680, 2048`) стоит на terrain.
- Сборка `2026-11-09T22:25:45Z-4bffe17c10c6`, `fnvload.3dsx` SHA256
  `B87F73D6737CC97A0715905C3744BDC506683D290D627B5A1DAECFC1A2518FA2`.
  Azahar: Goodsprings, 7 resident, linear free ~1,9 МиБ, FPS ~20 при
  100% CPU (финальная площадь больше прежней 3×3).

### Stage 5 M4 (2026-11-10, двери и interior)

- `convert_area.py --interior <cell>` собирает `interior.f3m` (F3M1) +
  `interior.game` (G5M interior-сцена). Для салуна: `GSProspectorSaloonInterior`,
  `--center 470,492 --radius 800 --signatures STAT,FURN,DOOR,ACTI,CONT,TERM`,
  `interior.f3m` 2,79 МиБ, `interior.game` 110 254 байта, 123 shapes.
- `interact.c`: луч из камеры 128 units по AABB дверей; prompt «A: open»
  на нижнем экране; `A` запускает fade (12 кадров), загрузку второго мира
  и постановку игрока в `XTEL.dest_pos`/`dest_yaw+π`.
- `game.c`: exterior `area.f3m` ↔ interior `interior.f3m`; после перехода
  30 кадров cooldown и settle. Дверные bhk-боксы исключены из collision.
- `resolve_floors`: отдельный проход по горизонтальным треугольникам после
  статики; обнуляет `vel.z`, поэтому игрок стоит на полу интерьера.
- Проверено в Azahar: цикл `салун ↔ улица` несколько раз,
  `interior 1/0`, `grounded 1`, без падений и утечек; linear free
  ~1,9 МиБ после каждого перехода.
- **V-flip:** tex3ds/PICA200 используют bottom-left origin (`v=0` — низ
  текстуры), а NIF/Gamebryo — top-left (D3D). Поэтому V инвертируется
  (`v' = 1-v`) по умолчанию. Без этого атласные надписи берут не те
  строки атласа: «PROSPECTOR SALOON» на салуне превращалась в мусор.
  `--no-flip-v` оставлен для отладки. Ассеты пересобраны; проверено в
  Azahar — надпись на салуне читается.
- Сборка `2026-11-09T23:46:33Z-3fbb48a0101b`, `fnvload.3dsx` SHA256
  `F6A142B209F376A264A32B605A449A512FC1FFE052C19481C1BB6045BAEE0785`.
- **Дальше — M5:** полный рендер мира. `convert_world.py` пишет per-cell
  `cells/<gx>_<gy>.f3m` + `.game` и `world.idx`, все renderable-объекты;
  runtime грузит ячейки из каталога с общим texture cache и LOD. План —
  `docs/PLAN-stage5.md`, §10 (M5).

## Cell pipeline (2026-11-09, stage 4 рисует настоящую ячейку)

- Добавлен офлайн-путь «ESM → NIF → F3M1»:
  - `tools/assets/esm.py` — минимальный TES4/ESM reader (GRUP, сжатие, XXXX,
    CELL/REFR/MODL);
  - `tools/assets/cell_probe.py` — инвентаризация ячеек;
  - `tools/assets/convert_cell.py` — сборка одной интерьерной ячейки;
  - `tools/assets/f3m.py` — общий writer/reader F3M1;
  - `tools/assets/gamefs.py` — единый индекс loose/BSA;
  - `nif.py` — подклассы NiNode, `NiAlphaProperty`, `NiStencilProperty`,
    `BSShaderNoLightingProperty`, fallback UV/normal, флаги alpha/unlit.
- Пилот `RanchHouseInterior03` (`0x0010561A`): 26 REFR, 25 с геометрией,
  10 базовых форм (AudioMarker пропускается), 5 текстур, 5206 вершин /
  9047 треугольников; `cell.f3m` 221 299 байт, текстуры 192 105 байт.
- `platform/fnvload` stage 4 выбирает `sdmc:/3ds/fnvviewer/cell.f3m`
  (fallback — `scene.f3m`), читает `camera.txt`, рисует opaque, затем
  transparent (`C3D_AlphaBlend`, без записи depth), `MAX_MESHES=64`.
- **Проверено в Azahar** (сборка `2026-11-09T12:54:28Z-5664f83dc605`):
  `LoadDataFiles returned 1`, `Stage 3 finished (258.3 s)`,
  `stage 4: scene sdmc:/3ds/fnvviewer/cell.f3m`,
  5 мешей (1 transparent), 600 кадров, `linear free 6775808 -> 5899008`.
- **Проверено на New 3DS** (та же сборка `5664f83dc605`):
  `LoadDataFiles returned 1`, `Stage 3 finished (900.2 s)`,
  `stage 4: scene sdmc:/3ds/fnvviewer/cell.f3m`, 5 мешей (1 transparent),
  `render: 3044 frames`, `linear free 6775808 -> 5899008`.
  Краш-дампа нет; в логе только ожидаемые `MISSING`-заглушки и
  `ClearIdleData: skipped`. Ячейка отрисована на железе.
- `fnvload.3dsx` SHA256:
  `9648828620F15CADA6C720D1AC58A9DC6ADA3194E9146B91E750590491D59AC7`.

Команды:

```bash
python tools/assets/cell_probe.py --game "D:/.../Fallout New Vegas enplczru" \
    --cell RanchHouseInterior03 --details
python tools/assets/convert_cell.py --game "D:/.../Fallout New Vegas enplczru" \
    --cell RanchHouseInterior03 --out D:/fnv-cell --max-texture 256
python tools/assets/test_assets.py
python tools/assets/test_esm.py
python tools/assets/test_cell.py
```

Ограничения MVP: только `FalloutNV.esm`; exterior/water/portals/LOD нет;
transparent-батчи не сортируются по треугольникам; зеркальные UV-острова
ломают handedness TBN (PICA200 выводит bitangent как `N x T`).

## Быстрые прогоны (2026-11-09)

Добавлены два opt-in режима, чтобы не ждать 15 минут на каждом изменении
`cell.f3m`/камеры/текстур:

- **`sdmc:/3ds/fnv/renderonly.txt`** — `main.cpp` пропускает стадии 0–3 и
  сразу вызывает stage 4. В Azahar это секунды; полный stage 3 не нужен.
  Удалить файл — вернуться к обычному запуску.
- **`sdmc:/3ds/fnv/master.txt`** — имя мастер-файла в `Data/` (одна строка).
  Позволяет держать на карте полный `FalloutNV.esm` и тестовый
  `FalloutNV.min.esm`, переключаясь без переименования 245 МиБ.
- **`tools/assets/trim_esm.py --minimal`** — мастер только с одной ячейкой:
  ~9,9 МиБ вместо 245 МиБ. Проверено:
  - native `fnvemu`: `LoadDataFiles returned 1`, 6 с (полный — 401 с);
  - Azahar: `LoadDataFiles returned 1`, `Stage 3 finished (18.1 s)`
    (полный — 258 с), stage 4 — 600 кадров.
  Это тестовый мастер, не для игры: нет WRLD и большинства групп.

На карте уже лежат `FalloutNV.min.esm` и `master.txt` с
`FalloutNV.min.esm`; полный `FalloutNV.esm` не тронут. Для полного прогона
удалить/переименовать `master.txt`. Актуальная сборка:
`2026-11-09T13:55:58Z-1a48b956305f`, SHA256 `fnvload.3dsx`
`6D7668490173A074D4FEDAC60F9100B97749DB9BE4750129DEF377EE03EAB703`.

## Несколько ячеек (F3M2, 2026-11-09)

- `tools/assets/convert_cells.py` собирает несколько ячеек в `cells.f3m`
  (контейнер F3M2) + общий `textures/`; `cell.f3m` остаётся fallback.
- `render_test.c` читает F3M2, держит в памяти только текущую ячейку и
  переключает L/R; `autocycle.txt` переключает каждые 240 кадров для
  unattended-прогонов.
- Проверено в Azahar: 3 ячейки (`RanchHouseInterior03`,
  `NovacMotelRoomQueen1`, `QJMachineShop`), 83 меша, все три загружаются и
  переключаются без ошибок; `cells.f3m` 2 619 258 байт, текстуры 2 788 580
  байт. F3M1 `cell.f3m` по-прежнему работает.
- Сборка `2026-11-09T14:17:37Z-88136f4ce963`, SHA256 `fnvload.3dsx`
  `50806A942C617563D255EAB54DDDE7713E4E56CD83EED0849B32435EB66D828F`.
  На железе multi-cell ещё не проверен.

## Материалы: alpha test, unlit, normal maps (2026-11-09)

- `NiAlphaProperty` теперь даёт не только blend, но и test + threshold +
  test function (биты 9, 10-12, следующий байт). Функция сохраняется в F3M
  (flags bits 16-19 как func+1; 0 = старые файлы, трактуется как GREATER) и
  маппится в `GPU_TESTFUNC` (порядок Gamebryo и PICA200 разный). Blend и test
  могут сочетаться.
- `BSShaderNoLightingProperty` больше не пропускается по умолчанию: runtime
  отключает fixed-function lighting и модулирует текстуру белым.
  `--skip-unlit` оставлен для сравнения; `--include-unlit` — no-op.
- Normal maps: слот 1 `BSShaderTextureSet` читается как normal map. Конвертер
  пишет их отдельно в RGB8 (`--max-normal`, по умолчанию 64 для ячеек и 256
  для одной модели) — блочное сжатие портит векторы. Tangent считается из
  позиций/UV при записи F3M.
- PICA200 делает bump в lighting unit: `C3D_LightEnvBumpSel(1)`,
  `GPU_BUMP_AS_BUMP`, normal map в texture unit 1. Vertex shader собран из
  `examples/3ds/graphics/gpu/normal_mapping` и выводит `texcoord1` +
  normal-quaternion.
- Формат F3M1/F3M2 поднят до версии 2: `u32 flags`, `u32 normal_length`,
  `char normal[]`, 11 float на вершину (`+ tx ty tz`). Runtime читает и
  версию 1 (без tangent — подставляется перпендикуляр к нормали).
- `DDS`: добавлены BC4/BC5 (ATI1/ATI2), Z восстанавливается из XY.
- Бюджет: `--max-texture 256`, `--max-normal 64`; для `NovacMotelRoomQueen1`
  это ~0,7 МиБ GPU на normal maps. `--max-normal 128` даёт ~2,9 МиБ и может
  не влезть в линейную кучу 8 МиБ вместе с геометрией и diffuse.
- Unlit-плоскости окон (`BSShaderNoLightingProperty`, пустая glow-карта,
  emissive = 1) теперь не выбрасываются: цвет берётся из
  `NiMaterialProperty.emissive`, runtime рисует их через `GPU_REPLACE` при
  **привязанном** light env. Маркеры (`*Marker*`) по-прежнему пропускаются.
- **Важный порядок отрисовки:** если unlit/untextured-меш нарисовать первым в
  TEV-проходе, PICA200 начинает отдавать белый цвет для последующих lit-мешей
  (диффузная текстура «исчезает»). Runtime рисует сначала все textured-меши,
  затем untextured; `f3m._draw_order` пишет файл в том же порядке. Проверено
  в Azahar: Ranch снова с обоями и окнами, без белой заливки.
- Проверено офлайн: `RanchHouseInterior03` (8 батчей, 6 normal maps,
  3 alpha-test, 1 unlit), `NovacMotelRoomQueen1` (50 батчей, 44 normal maps)
  и `QJMachineShop` (31 батч, 28 normal maps) собираются в F3M2; тесты
  `test_assets.py`/`test_cell.py` зелёные.
- Blend-режимы `NiAlphaProperty` (source/dest AlphaFunction) сохраняются в F3M
  (flags bits 20-23/24-27 как func+1) и применяются per-mesh: аддитивные
  эффекты (`SRC_ALPHA, ONE`) больше не рисуются как обычный alpha-blend.
- Unlit-textured модулируется константой (материальная alpha/tint),
  unlit-untextured — `GPU_REPLACE`; мип-фильтр текстур — linear.
- Собрано: `2026-11-09T15:27:10Z-1d3ffc90b36d`, `fnvload.3dsx` SHA256
  `463DB8258E1205FE71450DD5949AB8EB0C205CE88A040FA08408CD6089862C0A`.
  `cells.f3m` (v2, 3 380 882 байт) и текстуры разложены в `D:/fnv-cells` и
  Azahar SD; `fnvload.3dsx`/`fnvviewer.3dsx` — в Azahar. В Azahar Ranch
  проверен: обои, пол и окна на месте, белой заливки нет.
- **На железе step 1 подтверждён** (сборка `1d3ffc90b36d`): 3 ячейки,
  2246 кадров, текстуры на месте, краш-дампа нет. Скриншоты Luma —
  `H:/luma/screenshots/2011-01-04_14-28-56.803_top.bmp` и соседние.

## Exterior: `area.f3m` (2026-11-09)

- `esm.py`: читаются `WRLD` (EDID), exterior-`CELL` с `XCLC` (grid x/y),
  `world_id`, `exterior_cells()`, `world_by_edid()`, `cells_near(x,y,r)`.
  Exterior REFR уже попадали в общий `_refs_by_cell`, отдельный парсер не нужен.
- **Исправлен разбор VHGT.** Байтовые дельты накапливаются внутри строки, а
  первый vertex каждой строки отсчитывается от первого vertex предыдущей
  строки, а не от последнего. Старый плоский `cumsum` искривлял каждую строку:
  у Goodsprings медиана `|REFR.z - terrain|` была 9348 юнитов, после исправления
  — 19. Соседние ячейки теперь совпадают по форме общих рёбер (std 0); остаётся
  постоянный перепад высот на границе (до ~1.9 тыс. юнитов), его сглаживает
  усреднение общих вершин (рёбер и углов) в `convert_area.blend_terrain_edges`.
  После сглаживания шов между terrain-мешами — 0 юнитов.
- `convert_area.py`: выбирает exterior-ячейки в радиусе вокруг точки/ячейки,
  запускает `convert_cell.py` с фиксированным `--center/--radius` (фильтр по
  ближайшим REFR), сливает per-cell F3M1 в один `area.f3m` + общие текстуры,
  пишет `area.json` и камеру сверху/со стороны (не eye-level, иначе земля и
  объекты ниже фрустума).
- `--max-refs` теперь оставляет **ближайшие** REFR, а не первые по порядку ESM.
- Stage 4 порядок: `area.f3m` → `cells.f3m` → `cell.f3m` → `scene.f3m`.
  Чтобы вернуться к интерьерам, удалить/переименовать `area.f3m`.
- **Terrain:** `LAND`/`VHGT` → сетка 33×33 (128 юнитов), нормали из высот,
  UV тайлятся (`--land-uv`, по умолчанию 16). Базовая текстура —
  `LTEX.TNAM → TXST.TX00`. `convert_area` включает terrain по умолчанию,
  `--no-land` отключает.
- **Вода:** `CELL.XCLW` (высота; `+FLT_MAX` = воды нет) и `CELL.XCWT`
  (WATR). Из WATR читаются `NNAM` (normal/noise-карта), `ANAM` (opacity) и
  `DNAM` (shallow/deep/reflection RGB). Плоскость воды красится по shallow-цвету
  из DNAM (alpha-blend + two-sided); `NNAM` пока не используется, потому что
  в простом lit-проходе bump-карта без water-шейдера даёт красную плитку.
  Для ячеек без `XCWT` берётся `NVCleanWater`. `convert_area` включает воду по
  умолчанию (`--no-water`, `--water-alpha`, `--water-uv` — repeats для будущей
  normal-карты). Runtime рисует water-меши первыми в transparent-проходе;
  текстуры теперь с `GPU_REPEAT` (иначе тайлящиеся UV земли обрезаются).
- **ABGR:** TEV-константа на PICA200 хранится как ABGR, а `render_test.c`
  паковал RGBA. Белые/серые меши не выдавали ошибку, а зелёная вода
  рендерилась бордовой. Исправлены `load_mesh` и `C3D_TexEnvColor`.
- **LOD:** `meshes\landscape\lod\<world>\<world>.level4.xN.yN.nif` — блок 4×4
  ячейки, один меш и одна текстура на блок. `convert_area` берёт блоки вокруг
  выбранных ячеек (`--lod-rings`, по умолчанию 1), отбрасывает треугольники,
  целиком накрытые high-res ячейками (только там, где реально есть terrain;
  под ячейками без `LAND` LOD остаётся), и опускает LOD на `--lod-z-offset`
  (16) для борьбы с z-fighting. Текстуры LOD — ETC1, `--lod-max-texture 128`.
  `--no-lod`, `--lod-max-blocks 24`.
- **DDS:** исправлены смещения в `_uncompressed` (RGBBitCount читался из маски);
  вода в FNV — несжатый `RGB32`, раньше падала с «bit count 16711680».
- **Test Goodsprings 3×3** (`--radius 3000 --max-refs 10 --max-texture 128
  --max-normal 32 --lod-max-texture 64`): 9 ячеек, 39 батчей
  (после слияния материалов через границы ячеек), 76 001 вершина,
  162 584 треугольника; `area.f3m` 4 324 117 байт, текстуры 353 664 байта,
  оценка GPU 4,73 МиБ. Лимит площади поднят до 5 МиБ (файл) / 7 МиБ (оценка),
  чтобы LOD не считался ошибкой.
- **Вода, проверка на реальной ячейке** `0x000DDEE4` (Lake Mead, grid 7,14,
  XCLW 3000, NVCleanWaterNoReflect): 1 ячейка + 9 LOD-блоков, 13 батчей,
  12 237 вершин, 41 455 треугольников, `area.f3m` 788 551 байт.
- **Проверено в Azahar** (сборка `2026-11-09T20:04:13Z-f32f8686800d`,
  SHA256 `B99CDC4240B6F97865885D960BB17FA56E8EDEACAD0F4AD75A30E487F30B23E5`):
  Goodsprings 3×3 и Lake Mead грузятся, 600 кадров, `MISSING`/ошибок текстур
  нет. Снимки окна Azahar (PrintWindow) подтвердили: high-res terrain с
  объектами, LOD-горы на горизонте, вода — зелёная плоскость на XCLW.
  Найден и исправлен ABGR-баг TEV (вода была бордовой).
- **Streaming по камере:** `convert_area.py --stream` пишет F3M2, по одной
  записи на ячейку (`cell_<gx>_<gy>`) плюс запись `lod`. Runtime распознаёт
  имена, держит кольцо `s_stream_radius=1` (3×3) вокруг камеры и `lod`,
  дальние ячейки выгружает. Камера свободная: circle pad — движение,
  D-pad/C-stick — поворот; `autocycle.txt` двигает камеру вперёд для
  unattended-прогонов. В Azahar: 600 кадров, resident 4 → 10 → 7 → 4,
  linear free 4,9 → 1,05 → 3,5 МиБ, ошибок нет; `D:/fnv-area-stream`
  (10 записей, 4 326 671 байт).
- Следующий шаг — проверка streaming на New 3DS и multi-layer terrain
  (`ATXT`/`VTXT`), если швы по текстурам будут мешать.




## Обновление upstream (2026-11-09, stage 3 восстановлен)

- Актуальный `fnv_decomp` `91e1b6e8d8bb` собран заново: **2887 из 2989** unit'ов
  (decompcc -> stitch -> dataextract -> make). Сборка `039b65ba23c9`
  (`2026-11-09T12:19:48Z`).
- **Stage 3 снова проходит на обоих стендах:**
  - native `fnvemu`: `LoadDataFiles returned 1`, `fnvemu: finished`,
    `result: exited normally`, 191 с;
  - Azahar (3DS): `LoadDataFiles returned 1`, `Stage 3 finished (464.6 s)`,
    следом stage 4 дорисовал тестовую модель.
- Причина серии падений — **потерянные при upstream-переименованиях обходы**, а не
  отдельные баги. Сравнение старых рабочих объектов (`fnvload/fnvload/obj`) с
  новыми показало, что ABI-патч `FNV_VSLOT_THIS` для виртуальных аллокаторов не
  перенесён на новые имена: `AllocateZeroedMemory` снова читал размер из `this`
  (vtable-указатель `0xC5B520`), поэтому каждый `AddString` выедал ~12.9 МиБ и
  stage 3 падал в `memset(NULL)`. Возврат: `tools/decompcc/forkfix/vslot_this.py`.
- Остальные guard'ы/обходы, добавленные после аудита:
  `tools/decompcc/forkfix/stage3_guards.py` (facegen reset, null `g_thePlayer` в
  `SortTopicList`/`CharacterProgression_InitializeData`), `platform/src/shims.c`
  (FormHeap zeroing, `TESDataHandler` 0x400→0x2000 в `main.cpp`/`emu_main.c`,
  dummy region manager, map `buckets==0`, `??_G` для `ExtraXTarget` и
  `TESPatrolPackageData`, `TESAmmo_GetAmmoEffectList`).
- Локальные правки upstream: `tools/decompcc/fork-patches/0100-upstream-2026-11-09-build-fixes.patch`
  плюс два скрипта выше (запускать после `0100`).
- Запуск отладчика: путь к игре в `run.sh` **обязательно в кавычках** (пробелы в
  `Fallout New Vegas enplczru`); иначе `FNV_ROOT` обрезается и master file «не найден».

## Статус

- **Stage 3 проходит на всех трёх стендах** (сборка `a440d72e6f4c`): Azahar
  (`LoadDataFiles returned 1`, `Stage 3 finished.`), native `fnvemu`
  (`LoadDataFiles returned 1`, `exited normally`, 465 с), **New 3DS**
  (`LoadDataFiles returned 1`, лог `H:\3ds\fnv\fnvplat.log`).
  На железе последний watchdog — `alive 399` (≈33 мин на `LoadForm 66552`),
  затем загрузка завершилась; нового crash-дампа нет.
- **Первый рендер на железе работает.** `platform/3dsviewer` загружает
  `scene.f3m` + `.t3x`, сконвертированные `tools/assets/convert_model.py`, и
  рисует статическую модель (проверено на `snowglobedisplay.nif`:
  366 вершин, 741 треугольник, текстура 512×512 ETC1).
- **Stage 4 работает на железе** (сборка `210f0f6c4484`): после
  `LoadDataFiles` тот же процесс инициализирует citro3d, грузит
  `sdmc:/3ds/fnvviewer/scene.f3m` и рисует модель. Пользователь подтвердил:
  рендер нормальный, артефактов нет.
- **Причина прежних зелёных артефактов — формат верхнего экрана, а не текстура.**
  `consoleInit(GFX_TOP)` в libctru переключает экран на **GSP_RGB565_OES**
  (2 байта на пиксель), а render target выводит **RGB8** (3 байта).
  Stage 4 теперь переносит консоль на нижний экран, возвращает верхнему
  `GSP_BGR8_OES`, включает двойную буферизацию и вызывает
  `gfxSwapBuffersGpu()`/`gspWaitForVBlank()` до первого кадра.
  Проверка порядка `C3D_Init` до импорта текстур (сборка `20f1510688b6`)
  проблему не решила.
- **Предыдущая сборка `1ec8fc75ff96` на железе упала** на `LoadForm 66552`:
  дамп 37, `PC=0x004cb764` (`TESForm::GetFormType`, `r0=0`),
  `LR=0x0051e6f8` (`InitReference`). Причина — шим `GetUsesLeveledTemplate`
  делал lazy-init значения из `+0x24`, не проверив, что это шаблон типа
  `0x2C/0x2D`. На консоли «мусор» прошёл эвристику (heap + vtable),
  в эмуляторах — нет.
- **Последняя железная проверка Stage 3 — сборка `a440d72e6f4c`**
  (`H:\3ds\fnvload.3dsx` тогда содержал её; лог —
  `fnvload build 2026-11-08T23:15:08Z-a440d72e6f4c`).
- **Логирование ручного режима исправлено в `2797b3a0c8d5`:** `wait_start()`
  теперь пишет сообщения через `SAY`, поэтому `Stage 3 finished` и приглашения
  попадают в `fnvplat.log` и без `auto.txt`.

## Успешная сборка

- ID: `2026-11-09T02:45:26Z-210f0f6c4484` (Stage 3 + Stage 4, экран RGB8)
- Артефакты:
  `%LOCALAPPDATA%\Temp\opencode\fnv-stage4-format-2026-11-09T024526Z-210f0f6c4484\`
- `fnvload.3dsx` на SD (`H:\3ds\fnvload.3dsx`), SHA256
  `D26A93521955100F7AD026C330D58C3169F64EE71CF6582F7AED921DA5CB243A`.
- **Проверено на железе:** Stage 3 `LoadDataFiles returned 1` (1816 с),
  Stage 4 — 1181 кадр, рендер без артефактов.

## Что было исправлено

1. **Сборка больше не превращает runtime в ловушки.**
   `platform/fnvload/tools/gen_named_traps.py` не мог открыть `libctru.a` по MSYS-пути
   внутри response-файла и молча делал trap из `initSystem`/`consoleInit`. Теперь пути
   нормализуются через `cygpath`, ошибка `nm` фатальна, а `tools/verify_boot.py`
   проверяет startup-символы и границы секций после линковки.

2. **Null-player getter.**
   `__fnv_F_0089f4e0` (`PlayerCharacter::GetGrabObject`) не падает при `g_thePlayer == 0`
   (дамп 35: `FAR=0x638`, деструктор `TESObjectREFR`).

3. **Azahar как быстрый стенд.**
   Локальный ESM (SHA256 `50991D...64E7C1`), `auto.txt` для запуска stage 3 без кнопок,
   `cpu_clock_percentage=400` (обязательно `\default=false`). GDB-стаб Azahar:
   `use_gdbstub=true`, порт 24689; обычные прогоны — `use_gdbstub=false`.

4. **3DS-специфичные bad-object guards** (`ce8b872`):
   - `__RTDynamicCast`: проверка vtable и первого слота — иначе прыжок в `defaultConsole`
     (`PC=0x00CBCB68`).
   - `FindIdleArrayEntry`: отклонение невалидного указателя списка (`0x1bb2`).
   - `--wrap __fnv_F_008a1760` (`Actor_GetCurrentWeaponAnimType`) и
     `--wrap __fnv_F_00445a10` (`QueueModelAnimations`): невалидный `actor=0x1bb2`
     не доходит до `HasHealth`/`GetActiveWeapon`.
   - `--wrap __fnv_F_00410020` (`BaseExtraList::RemoveExtra`): невалидный
     `apExtra=0x00C0E920` пропускается.
   - `--wrap __fnv_F_005f0b00` (`TESActorBase::GetHealth`): holder `this+0xb0 == 0`
     даёт 0 вместо `bx` в ноль.
   - `__fnv_F_00aa1460` заменён безопасным shim'ом с логом `delete begin/end`
     (диагностика освобождения списка анимаций).

5. **Native-эмулятор** (`e09fd30`): `tools/fnvemu/build.sh` передаёт те же четыре
   `--wrap`, иначе `__real_*` не линкуются.

6. **Проверка типа шаблона в `GetUsesLeveledTemplate`** (`a440d72`).
   Шим `__fnv_F_0047cdb0` брал `*(self+0x24)` и запускал `fnv_lazy_init_form`,
   если указатель лежал в heap и его первый word был похож на vtable. Этого мало:
   на железе в поле оказался reference, его `InitItem` ушёл в `InitReference`
   с нулевой базой (`crash_dump_00000037`: `PC=0x004cb764`, `r0=0`,
   `LR=0x0051e6f8`). Теперь шим читает реальный тип формы и делает lazy-init
   только для `0x2C/0x2D` — ровно тех типов, которые принимает оригинальный
   `0x0047cdd0`. Дополнительно `--wrap __fnv_F_00401170` (`GetFormType`):
   null-форма возвращает 0 с записью в лог. Поведение больше не зависит от
   содержимого памяти, поэтому эмуляторы и консоль сходятся.

Коммиты: `ce8b872`, `9bc15f4`, `e09fd30`, `2674b97`, `a440d72` (и более ранние — в `git log`).

## Как повторить

### Возврат обходов после upstream

```bash
python tools/decompcc/forkfix/vslot_this.py --decomp /path/to/fnv_decomp
python tools/decompcc/forkfix/stage3_guards.py --decomp /path/to/fnv_decomp
```

Оба скрипта идемпотентны (`--check` показывает изменения без записи). После них
пересобрать затронутые unit'ы (`bsniallocator.cpp`, `nistandardallocator.cpp`,
`bsfacegenmanager.cpp`, `tesrace.cpp`, `tesdatahandler.cpp`), сшить их через
`merge-one.py` и пересобрать платформу. Признак успеха — `LoadDataFiles returned 1`.

### 3DS

```bash
# devkitPro MSYS2
cd /c/Users/vasya/Downloads/fnvload/fnvload
make -j4 EXE='D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru/FalloutNV.exe' \
         UNITS='C:/Users/vasya/Downloads/units.json'
```

Сборка: `C:\devkitPro\msys2\usr\bin\bash.exe /c/Users/vasya/AppData/Local/Temp/build3ds.sh`.
Не забыть синхронизировать `platform/src/*.c`, `platform/fnvload/Makefile`,
`platform/fnvload/tools/*` из репозитория в рабочую папку.

### Azahar

- SD: `%APPDATA%\Azahar\sdmc\3ds\fnv\`
  (`Data\FalloutNV.esm` — локальная копия, `Fallout.ini`, `auto.txt`;
  junction на `H:` больше не использовать).
- 3dsx: `%APPDATA%\Azahar\sdmc\3ds\fnvload.3dsx`.
- CPU: `cpu_clock_percentage\default=false`, `cpu_clock_percentage=400`.
- GDB: `use_gdbstub\default=false`, `use_gdbstub=true`, `gdbstub_port=24689`;
  `gdb-hang.cmd` делает `target remote localhost:24689` и блокирующий `continue`,
  затем `info registers`/`bt`.
- Лог приложения: `%APPDATA%\Azahar\sdmc\3ds\fnv\fnvplat.log`;
  лог Azahar: `%APPDATA%\Azahar\log\azahar_log.txt` (при исключении бывает ~100 МБ —
  удалять перед прогоном).

### Native fnvemu

```bash
wsl
cd ~/fnvemu
cp /mnt/c/Users/vasya/Documents/CELite/platform/src/shims.c \
   /mnt/c/Users/vasya/Documents/CELite/platform/src/msvcrt.c src/
./build.sh /mnt/c/Users/vasya/Downloads/fnvload/fnvload
FNVEMU_TIMEOUT=1100 ./run.sh "/mnt/d/SteamLibrary/steamapps/common/Fallout New Vegas enplczru"
```

`tools/fnvemu/build.sh` — источник истины для `--wrap`.

### Разбор аппаратного дампа

```bash
python tools/emu/luma_dump.py H:/luma/dumps/arm11/crash_dump_XXXXXXXX.dmp fnvload.elf
```

Печатает регистры (`pc`/`lr` с символами), ARM/Thumb-окно вокруг `pc` и адреса
стека, попавшие внутрь функций этого ELF. ELF и дамп должны быть от одной
сборки — сверять `fnvload build ...` в `fnvplat.log`. Добавить `--stack`,
чтобы увидеть все слова.

## Важные оговорки

- **Не считать Azahar доказательством железа.** Тайминги, неинициализированная память
  и SD могут отличаться; wrappers — защитные обходы, а не доказанная первопричина.
  Демонстрация: `1ec8fc75ff96` проходила оба эмулятора и падала на железе из-за
  мусорного указателя, который там прошёл эвристику `heap + vtable`. Проверять
  реальные типы/инварианты, а не «похоже на объект».
- **Долгая пауза ~33 минуты на `LoadForm 66552` — это реальное чтение**, не deadlock.
  Кэш чтения пробовали: он замедлил (`fnvemu` 847 с против 588 с; Azahar ~24 мин
  против ~13) и был откатан. Ускоряет `cpu_clock_percentage=400`.
- **`setvbuf` 64 КиБ не помогает** (проверено в Azahar, сборка `95bee43d4262`):
  загрузка не дошла до `LoadForm 66552` за 25 минут, тогда как с буфером по
  умолчанию доходила за 12–33 минуты. Доступ к ESM случайный, read-ahead только
  добавляет физических чтений. Следующий шаг — offset-keyed block cache с
  метриками (hit rate, число физических чтений), а не большой stdio-буфер.
  Stage 3 теперь печатает своё время: `Stage 3 finished (N.N s)`.
- **После `Stage 3 finished`** идут `MISSING` деструкторы (`_InitObj`, `AF3980`,
  `_obj_00af35e0` и т.п.) — это завершение процесса, к stage 3 не относится.
- **`auto.txt`** — opt-in. На аппаратном SD его может не быть; тогда приложение
  ждёт A/B. В Azahar он лежит в локальной папке.
- **`__fnv_F_00aa1460`** сейчас переопределён shim'ом, который зовёт игровой
  `__fnv_F_00401030`; в логе первые 20 `delete begin/end`. Если понадобится
  вернуть оригинал — убрать strong-определение и пересобрать, но сначала проверить,
  что stage 3 не откатится.
- **Текущая сборка подтверждена на железе** (`H:\3ds\fnvload.3dsx`).

## Следующие шаги

0. **План перехода к игре:** `docs/PLAN-stage5.md` — playable slice
   (игрок, коллизия, двери, HUD) на предварительно собранных F3M2 + `G5M`.
   Живые ESM/NIF, скрипты, AI и Jolt — этап 6.
1. **`cell.f3m` проверен на железе** (сборка `5664f83dc605`): stage 3
   `LoadDataFiles returned 1` за 900.2 с, stage 4 загрузил `cell.f3m` и отрисовал
   3044 кадра без дампа. Осталось визуально сверить комнату с игрой и решить,
   нужны ли правки камеры/материалов. Быстрый прогон с `FalloutNV.min.esm`
   и `master.txt` на железе ещё не проверен — ожидается ~минута вместо 15.
2. **Материалы готовы и проверены на железе** (alpha test, unlit, normal maps;
   см. раздел выше). Exterior: исправлен VHGT, добавлены вода и level4 terrain
   LOD; `area.f3m` собирается (Goodsprings 3×3 — 39 батчей / 162 тыс.
   треугольников / 4,3 МиБ) и проверен в Azahar (600 кадров, без missing).
   Streaming по камере (`--stream`, F3M2 + 3×3 ring) тоже проверен в Azahar.
   Осталось прогнать F3M1/stream на New 3DS и посмотреть швы/воду/LOD. Дальше —
   multi-layer terrain (`ATXT`/`VTXT`), если швы по текстурам будут мешать.
   Instancing не даёт выигрыша, пока ячейка укладывается в 5–50 draw calls.
3. Логирование ручного режима **исправлено** в `2797b3a0c8d5`.
4. Если железо снова упадёт: прислать `fnvplat.log` + дамп Luma, разобрать
   `tools/emu/luma_dump.py ... fnvload.elf`. Воспроизвести в Azahar
   (400%, локальный ESM), при необходимости включить GDB-стаб и снять `bt`.
5. После любого изменения снова прогнать native `fnvemu` и Azahar; не коммитить
   игровые ассеты/ESM/exe/`fnv_data.o`.
