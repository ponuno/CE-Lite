# Этап 5: от рендера к игре

Текущее состояние: stage 3 загружает ESM, stage 4 рисует заранее собранные
F3M1/F3M2-сцены, есть free-fly камера и streaming 3×3 ячеек. Игры пока нет:
нет игрока, гравитации, столкновений, взаимодействий, HUD и перехода между
ячейками.

Цель этапа 5 — **играбельный вертикальный срез** на New 3DS:

> заспавниться в Goodsprings, пройтись от первого лица, упереться в стены,
> войти в салун через дверь, выйти обратно, увидеть HUD и не упасть/не
> вылететь за 10 минут.

Это ещё не «вся Fallout». Рендер и данные остаются предварительно
сконвертированными (F3M2 + сайдкар), а не читаются из ESM/NIF на лету.
Живые ESM/NIF, скрипты, AI и Jolt — этап 6.

После играбельного среза M4 следующий шаг (M5) — **полный мир**: все
внешние ячейки и все renderable-объекты, потоково по одной ячейке с SD,
с общим кэшем текстур и LOD. Это ещё офлайн-конвертация, но уже не
«Goodsprings 3×3».

## 1. Что оставляем и что меняем

Оставляем:
- stage 0–3 и `TESDataHandler::LoadDataFiles`;
- F3M1/F3M2 и `convert_area.py --stream`;
- citro3d, PICA200-материалы, normal maps, alpha test;
- streaming-кольцо ячеек и LOD;
- `renderonly.txt` / `autocycle.txt` для быстрых прогонов.

Меняем:
- `render_test.c` перестаёт быть монолитным тестом: рендер, streaming,
  игрок, столкновения и HUD разъезжаются по модулям;
- камера перестаёт быть свободной: появляется капсула игрока с гравитацией;
- к F3M2 добавляется сайдкар `area.game` с коллизией, дверями и спавном;
- монолитный `area.f3m` на 3×3 уступает место каталогу per-cell сцен
  (`convert_world.py`) с общим texture cache и `world.idx`;
- stage 4 становится отладочным режимом, игра — отдельным режимом stage 5.

## 2. Архитектура

```
tools/assets/
  esm.py                 + XTEL (двери), все exterior CELL/REFR и отчёт о пропусках
  nif.py                 + bhk* (коллизия), иначе fallback по render-mesh
  convert_area.py        + --game-data: area.game
  convert_world.py       новый: per-cell F3M/G5M + world.idx (M5)
  game_data.py           новый writer/reader G5M
platform/fnvload/
  render_f3m.c/.h        загрузка F3M1/F3M2, GPU, draw, frustum culling
  stream.c/.h            каталог ячеек, texture cache, LOD ring, память
  collision.c/.h         капсула, треугольники, примитивы, BVH
  player.c/.h            ввод, движение, камера, стойка
  interact.c/.h          луч, двери, контейнеры, prompts
  hud.c/.h               верхний crosshair, нижний экран
  game.c/.h              fixed-step loop, переходы сцен, режим world
  main.cpp               + режим play.txt / gameonly.txt / worldonly.txt
```

`render_test.c` остаётся точкой входа отладочного просмотрщика; игровые
модули используют тот же `render_f3m`/`stream`. Это позволяет не ломать
текущие проверки ассетов.

## 3. Формат `area.game` (G5M)

JSON на 3DS парсить не хочется, поэтому бинарный little-endian, версионируемый:

```
char magic[4] = "G5M1"
u32 version = 1
u32 scene_count
per scene:
  u32 form_id, i32 grid_x, i32 grid_y
  u32 flags                 # exterior/interior, has_water
  f32 water_height
  f32 spawn[3], f32 spawn_yaw
  u32 cell_count
  per cell:
    u32 form_id, i32 gx, i32 gy
    f32 terrain[33*33]      # или ссылка на F3M terrain
    u32 door_count
    per door: form_id, pos[3], yaw, aabb[6],
              dest_scene, dest_cell, dest_pos[3], dest_yaw, locked
    u32 static_shape_count
    per shape: type, transform, dims/вершины/индексы
  u32 lod_aabb[6]
```

Почему так:
- `G5M` грузится по ячейке вместе с её F3M-геометрией и выгружается вместе с ней;
- terrain 33×33 — 4,3 КиБ на ячейку, дешевле полноценного triangle-mesh;
- двери и статические примитивы не требуют парсинга ESM в runtime;
- один файл на area/property, версия и magic для ошибок.

Для вертикального среза достаточно одной внешней area + одной внутренней
сцены. `convert_area.py --game-data` пишет `area.game` рядом с `area.f3m`;
`--interior <cell>` собирает `interior.f3m` + `interior.game`.

Для M5 формат остаётся per-cell: `cells/<gx>_<gy>.f3m` + `.game`, а
`world.idx` — бинарный индекс мира (world_id, сетка ячеек, bounds
каждой ячейки, LOD-блоки, spawn, корень текстур). Runtime
читает индекс один раз и дальше грузит только нужные ячейки; монолитный
`area.f3m` остаётся для отладочных срезов и старых прогонов.

Черновик `world.idx` (little-endian, версионируемый):

```
char magic[4] = "W5M1"
u32 version
u32 world_id
i32 grid_min[2], grid_max[2]
u32 cell_count
per cell: i32 gx, gy; f32 bounds_min[3], bounds_max[3];
          u32 flags (has_land/has_water/has_lod)
u32 lod_block_count, per block: i32 bx, by; f32 bounds[6]; u32 file_index
f32 spawn[3], f32 spawn_yaw
u32 texture_root_len, char texture_root[]
```

Имена файлов выводятся из grid (`cells/<gx>_<gy>.f3m`/`.game`), поэтому
смещения в индексе не нужны; LOD-блоки лежат отдельно (`lod/<bx>_<by>.f3m`)
и переиспользуются несколькими ячейками.

## 4. Данные из ESM

- `XTEL` у `REFR`: form ID назначения, позиция и поворот. Нужен для дверей.
- `XACT`/`XOWN`/`XCNT` — позже, для активации и контейнеров.
- `DOOR`/`CONT`/`ACTI`/`TERM` уже есть в `MODEL_RECORD_TYPES`; `MODL`
  читается.
- Для двери в destination cell нужно найти destination `REFR`, его `CELL`,
  координаты и угол. Если destination cell не входит в area — собрать её
  отдельной сценой (`--interior`).
- Спавн: явный `--spawn x,y,z[,yaw]` или первый `PlayerStart`/дверь; для
  первого среза — точка в Goodsprings.

## 5. Коллизия

Два уровня:

1. **Terrain**: высота из `G5M` (33×33 на ячейку). Игрок не проваливается,
   идёт по склонам; у воды пока просто нижняя граница/замедление.
2. **Статика**: примитивы из `bhk*` NIF-блоков:
   - `bhkBoxShape`, `bhkSphereShape`, `bhkCapsuleShape`,
   - `bhkConvexVerticesShape`, `bhkMoppBvTreeShape`/triangle mesh.
   - Если bhk не разобран — fallback: AABB из render-mesh (только для отладки;
     дверные проёмы так не сделать).
3. Broadphase: uniform grid по ячейке 4096×4096, ячейка сетки 256/512;
   narrowphase: капсула vs примитив/треугольник, slide, step-up 32, slope 50°.
4. Игрок: капсула radius 28, height 128 (стоя), 72 (присев), eye 108/64.
5. Гравитация: подобрать на железе; старт ~3000 units/s², terminal velocity
   ограничить.

Jolt на этом этапе **не нужен**: он понадобится для динамических объектов,
ragdoll и физики взрывов (этап 6). Свой capsule controller проще отладить и
предсказуем по памяти.

## 6. Игрок и управление

- Fixed timestep 60 Гц, рендер 60/30 с интерполяцией (можно без интерполяции
  на первом срезе).
- Ходьба ~200 u/s, бег ~400 u/s, прыжок ~300 u/s, ускорение/трение.
- Circle pad — движение; C-stick — обзор (New 3DS), D-pad — обзор на старой
  3DS; A — активация/дверь, B — прыжок, X — присед, Y — бег/шаг, L —
  прицеливание (позже), R — присед/крадучись, START — пауза.
- Камера от первого лица, pitch clamp ±85°, без крена.
- Fall damage, оружие, инвентарь и Pip-Boy — не в этом этапе, только
  заглушки состояния.

## 7. Двери и переходы

- Луч из камеры 128 units; сначала AABB двери, затем mesh (если нужно).
- Prompt «A: открыть» на верхнем/нижнем экране.
- По A: fade (2D quad), сохранить позицию/угол, освободить streaming-ячейки,
  загрузить destination scene (`interior.f3m`/`area.f3m`), поставить игрока
  в `dest_pos/dest_yaw`, восстановить HUD.
- Fade и загрузка не должны блокировать VBlank; на первом срезе можно
  короткий чёрный экран + `gspWaitForVBlank`.
- Обратная дверь — та же логика; проверить цикл exterior → interior →
  exterior без утечки памяти.

## 8. HUD и поток запуска

- Верхний экран — 3D + crosshair (2D quad) + короткий prompt.
- Нижний экран — `consoleInit(GFX_BOTTOM)`: health/AP/ammo-заглушки, FPS,
  cell coords, resident cells, linear free.
- `play.txt` в `sdmc:/3ds/fnv/` включает stage 5 после stage 3.
- `gameonly.txt` — пропустить stage 3 для быстрой итерации на готовых
  ассетах (аналог `renderonly.txt`).
- `renderonly.txt` остаётся для просмотра F3M.
- `autoplay.txt` — сценарий ввода (вперёд/поворот/А) для unattended-прогонов
  в Azahar: 5–10 минут, проверка streaming, дверей и утечек.

## 9. Память и производительность

Сейчас stream 3×3 + lod в Goodsprings оставляет ~1,05 МиБ линейной кучи.
Для игры этого мало: нужны коллизия, HUD, звук/меню. Бюджет этапа 5:

| статья | цель |
|---|---|
| render-геометрия near + lod | ≤ 2,5 МиБ |
| текстуры ETC1 | ≤ 1,5 МиБ |
| коллизия G5M (примитивы + terrain) | ≤ 1,0 МиБ |
| HUD/шрифт/2D | ≤ 0,3 МиБ |
| запас линейной кучи | ≥ 2,0 МиБ |

Меры:
- `--max-texture 64` для exteriors, 128 только для интерьеров;
- `--max-refs` / отбор ближайших объектов;
- LOD-текстуры 64, одна на блок;
- collision — bhk-примитивы, не triangle soup;
- streaming radius 1, unload до загрузки новых ячеек (уже есть);
- профилировать `os_ticks`, выводить frame time и linear free в HUD.

Цель по FPS: стабильные 30+ (лучше 60) в Goodsprings на New 3DS при 804 МГц;
на старой 3DS — 20–30 с упрощёнными текстурами.

Для M5 бюджет меняется: near radius 2–3 ячейки, per-cell геометрия
≤ 150–250 КБ, общий texture cache ≤ 2–3 МиБ (refcount + LRU), LOD ≤ 1 МиБ.
Главный лимит — не суммарный размер мира на SD, а **resident-набор**:
ячейка выгружается сразу, как только вышла из радиуса, а текстуры
освобождаются по последнему пользователю. Цель — ≥1,5 МиБ линейной кучи
после прогрева в Goodsprings и в плотном Vegas.

## 10. Вехи

### M1. Разделение рендера и streaming (1 сессия)
- `render_f3m.c`, `stream.c`, заголовки; `render_test.c` остаётся обёрткой.
- Игровой цикл 60 Гц, free-fly камера через новый `player`.
- Критерий: старые F3M1/F3M2 и streaming рисуются как раньше.

### M2. Terrain collision + контроллер (1–2 сессии)
- `G5M` с terrain/spawn; гравитация, капсула, шаг, склон.
- Спавн в Goodsprings, ходьба по земле.
- Критерий: нельзя провалиться, можно подняться на склон, FPS в норме.

### M3. Static collision + streaming (1–2 сессии)
- `nif.py` bhk-примитивы (box/sphere/capsule/convex/mesh), fallback AABB.
- Broadphase по ячейке, капсула vs стены/дома.
- Критерий: стены салуна не проходятся, загрузка/выгрузка коллизии вместе с
  F3M, память не растёт.

### M4. Двери и интерьер (1–2 сессии)
- `XTEL` в `esm.py`, `DoorLink` в `area.game`, `--interior`.
- Луч, prompt, fade, переключение сцены, spawn.
- Критерий: Goodsprings ↔ салун, туда-обратно, без утечек и падений.

### M5. Полный мир: все объекты и per-cell streaming (2–3 сессии)
Цель: уйти от среза Goodsprings 3×3 к потоковому рендеру всего внешнего
мира (сначала регион Goodsprings → Primm → Novac → Freeside/Vegas, затем
весь WastelandNV) со всеми renderable-объектами.

Конвертация:
- `convert_world.py` обходит exterior-ячейки WRLD (или
  `--region x0,y0,x1,y1`) и пишет `cells/<gx>_<gy>.f3m` (F3M1) + `.game`
  (G5M) + `world.idx`;
- включаются все base-типы с непустым MODL: STAT, FURN, ACTI, CONT, TERM,
  DOOR, TREE, FLOR, GRAS, MSTT, SCOL, IDLM, ADDN, PWAT, MISC/WEAP/ARMO/ALCH,
  LIGH с моделью (glow-меши); NPC_/CREA, маркеры и формы без модели
  пропускаются с counters в отчёте;
- `SCOL` разворачивается в дочерние STAT; `LVLI/LVLN` пока не
  рандомизируются (детерминированный первый вариант или пропуск — решить
  по замеру);
- текстуры дедуплицируются в общий `textures/`; для вывесок/атласов
  повышенный `--max-texture`, для остального 64/128; один manifest;
- LOD-блоки мира индексируются в `world.idx` отдельно от near-геометрии.

Runtime:
- `stream.c` грузит ячейки по grid из каталога: near radius 2–3
  (5×5/7×7), LOD radius 4–8; выгрузка за спиной и по бюджету памяти;
- общий texture cache с refcount/LRU: одна `.t3x` на путь, free только
  когда её не использует ни одна resident-ячейка;
- загрузка бюджетируется (N КБ/кадр), VBlank не блокируется; для больших
  ячеек — короткий fade/loading, но не на каждый шаг;
- `render_f3m` — frustum culling по ячейкам и батчам, distance culling;
- `game.c`/`main.cpp` — режим `worldonly.txt` (свободный полёт по миру без
  stage 3) и `world.txt` (игра); HUD: grid, resident cells, texture cache,
  linear free.

Критерий:
- свободный полёт Goodsprings → Primm → Novac → Vegas: ячейки
  подгружаются/выгружаются, linear free стабилен, без утечек;
- все распространённые объекты на месте (нет «missing model» кроме
  известных исключений), вывески читаемы, LOD и вода видны;
- двери/интерьеры M4 продолжают работать;
- 30+ FPS в Goodsprings и 20+ в плотном Vegas на New 3DS; ≥1,5 МиБ
  линейной кучи в запасе.

Риски: объём ассетов и время конвертации (сначала регион, потом мир),
память texture cache (LRU + меньшие текстуры), подвисания на границах
ячеек (бюджет загрузки), неполное покрытие типов (отчёт и fallback).

### M6. HUD и мелочи (1 сессия)
- Crosshair, health/AP/ammo-заглушки, debug-панель, пауза.
- Критерий: HUD не ломает TEV/текстуры, нижний экран читаем.

### M7. Железо (1 сессия)
- Сборка, SD-ассеты, 10-минутный прогон, замер frame time/памяти.
- Критерий: без дампа, 30+ FPS, дверной цикл.

## 11. Что осознанно откладываем на этап 6

- чтение ESM/NIF в runtime вместо предварительной конвертации;
- `TESObjectCELL`/`TESObjectREFR` как источник истины для форм и состояний;
- NPC/существа, скелетная анимация и ragdoll;
- рандомизация `LVLI/LVLN` и game-time состояние контейнеров;
- скрипты, CTDA, диалоги, квесты;
- AI/боёвка, оружие, урон, VATS;
- инвентарь, контейнеры, Pip-Boy, меню;
- Jolt и динамические объекты;
- звук, музыка, радио;
- save/load;
- DLC/моды и полноценный LOD/water shader.

## 12. Первые задачи в порядке выполнения

1. `esm.py`: разобрать `XTEL`, добавить `RefInfo.teleport` (M4 — готово).
2. `convert_area.py`: `--game-data` и `--spawn`; writer `G5M` (terrain,
   spawn, doors) + тесты roundtrip (M2–M4 — готово).
3. `esm.py` для M5: полный обход exterior-ячеек WRLD, все REFR-типы и
   отчёт о пропущенных формах/моделях.
4. `convert_world.py`: per-cell `cells/<gx>_<gy>.f3m` + `.game`,
   `world.idx`, дедупликация текстур, `--region`; тесты и прогон на
   Goodsprings.
5. `stream.c`: загрузка из каталога, texture cache с refcount/LRU,
   near/LOD-радиусы, бюджет загрузки; замер linear free.
6. `render_f3m.c`: frustum/distance culling по ячейкам и батчам.
7. `game.c`/`main.cpp`: `worldonly.txt`/`world.txt`, свободный полёт,
   HUD с grid/resident/cache.
8. Прогон региона Goodsprings → Primm → Novac → Vegas в Azahar, замеры;
   затем весь WastelandNV.
9. HUD, `play.txt`, `autoplay.txt`, дверной цикл.
10. Сборка и прогон на New 3DS.

## 13. Риски и решения

- **Память**: 3×3 + lod уже оставляет ~1 МиБ; без снижения текстур/refs и
  bhk-примитивов игра не влезет. Решение — бюджет из §9 и streaming
  коллизии.
- **bhk**: если разбор Havok-блоков затянется, временно использовать AABB
  для статики, но двери/проёмы делать из bhk или из ref-геометрии.
- **Fixed step vs VBlank**: на 3DS нельзя блокировать VBlank загрузкой;
  грузить по одной ячейке за кадр, fade во время перехода.
- **Скрипты/двери**: пока используется свой `XTEL`, а не движковые
  `Activate`/`Teleport`; это осознанный срез. Этап 6 заменит на живые
  функции.
- **OpenGL/PICA**: вода и LOD пока упрощены; не тратить этап 5 на
  water-шейдер, если он не мешает играбельности.
- **Железо**: Azahar не доказывает железо; M7 обязателен.
- **Объём мира (M5)**: полный WastelandNV — это тысячи ячеек и гигабайты
  ассетов; начинать с региона, кэшировать per-cell результат и не
  пересобирать неизменившиеся ячейки. Время конвертации важнее размера SD.
- **Texture cache (M5)**: без refcount/LRU текстуры разных ячеек быстро
  съедят линейную кучу. Одна текстура на путь, free по последнему
  пользователю, лимит на кадр.
- **Подвисания стриминга (M5)**: загрузка ячейки целиком на границе может
  дать фриз; грузить по бюджету за кадр и держать LOD-заглушку, пока
  near-геометрия не готова.
- **Покрытие типов (M5)**: `SCOL`, `LVLI`, `TREE` и movable static могут
  требовать отдельного разбора. Сначала отчёт `convert_world.py`, затем
  fallback/пропуск, а не молчаливая потеря объектов.

## 14. Статус (2026-11-10)

- **M1 выполнен:** рендер и streaming вынесены в `render_f3m.c`/`stream.c`;
  stage 4 проверен в Azahar (600 кадров, 10 entries, 4 resident).
- **M2 выполнен (terrain):** `G5M1` + `area.game`, капсула, гравитация,
  fixed step, спавн в Goodsprings; проверено в Azahar (600 кадров,
  `grounded 1`, FPS ~30 при 100% CPU).
- **M3 выполнен (static collision):** `nif.py` разбирает bhk
  box/convex/capsule/sphere/packed tri-strips/mopp/list/transform;
  `area.game` содержит 70 shape / 4602 треугольника для финальной площади
  (8 ячеек, `--include-ref` для салуна). `collision.c` — OBB SAT +
  triangle mesh sphere samples, полы зданий выше terrain поддерживаются.
  Проверено в Azahar: игрок стоит на полу салуна и не проходит сквозь
  стену (скользит вдоль неё); спавн в Goodsprings на terrain.
- **Данные для M4 готовы:** `XTEL` читается, двери пишутся в
  `area.game` (14 дверей в Goodsprings 3×3, включая persistent-дверь
  салуна `0x0010901D` → interior `0x00108BD6`).
- **M4 выполнен (двери/interior):** `convert_area.py --interior` собирает
  `interior.f3m` + `interior.game`; `interact.c` — луч/AABB, prompt,
  fade; `game.c` переключает exterior ↔ interior и ставит игрока в
  `XTEL.dest_pos`. Проверено в Azahar: цикл салун ↔ улица несколько раз,
  `grounded 1`, linear free ~1,9 МиБ. Дверные bhk-боксы исключены из
  collision; `resolve_floors` обнуляет `vel.z` на полу.
- **V-flip исправлен:** tex3ds/PICA200 используют bottom-left origin,
  NIF/Gamebryo — top-left (D3D). V снова инвертируется по умолчанию
  (`v' = 1-v`); без этого надписи из атласа берут чужие строки и
  превращаются в мусор. `--no-flip-v` — только для отладки. Ассеты
  пересобраны, проверено в Azahar.
- **M5, первая веха (per-cell world):** `convert_world.py` пишет
  `cells/<gx>_<gy>.f3m` + `.game`, `lod/<bx>_<by>.f3m` и `world.idx`
  (`W5M1`); `stream` runtime `world.c` держит плюс-образный ring 5 ячеек,
  один LOD-блок и общий texture cache с refcount. Проверено в Azahar:
  Goodsprings 30 ячеек, 16 LOD-блоков, 5 resident + 1 LOD, linear free
  1,97 МиБ, ~23 FPS при 400% CPU, 1800 кадров. Ограничение — ячейка
  грузится целиком, поэтому `--max-cell-triangles` режет часть объектов;
  следующий шаг — terrain/props split или под-чанки props.
- **M5b — визуальная достоверность мира (2026-11-10):**
  `terrain_bake.py` композитит `BTXT`/`ATXT`/`VTXT`/`VCLR` в одну текстуру
  ячейки (дороги/песок/щебень на месте), `TREE`-`spt` заменены
  кросс-билбордами (311 REFR в Goodsprings), добавлены игровое небо с
  облаками, PICA-туман и мировое направление солнца, backface/frustum
  culling. Heap оставлен 72 МиБ ради stage 3, linear поднят до 12 МиБ.
  Регион 30 ячеек: 808 тыс. треугольников, ~30 FPS в Azahar, 3,5 МиБ
  linear free; `worldgame.txt` — ходьба с коллизией по resident-ячейкам.
- **M5g — стабильный стриминг (2026-11-10):** LOD больше не вырезается под
  near-ячейками и рисуется как подложка (9 блоков, floor-деление для
  отрицательных координат), ячейка читается по одному мешу за кадр с
  бюджетом 4 мс, ring имеет hysteresis 512 и грузит ячейку по направлению
  полёта. Исправлен refcount текстур (нулевая `F3mCell` освобождала слот 0
  для всех 160 мешей) и добавлен `C3D_FrameSync` перед освобождением.
  Azahar: 1800 кадров, 5 resident + 9 LOD, ~26–35 FPS, без дыр и крэшей.
  Осталось: крупные меши читаются с SD 50–350 мс — чанковые чтения или
  фоновый prefetch.
- **M5j — двери в мире и интерьеры (2026-11-11):** `convert_world.py`
  резолвит `XTEL` в `DOOR_SAME_CELL`/`DOOR_EXTERIOR`/`DOOR_INTERIOR` и
  пишет `dest_cell` (form ID). Для всех интерьеров, достижимых дверями
  региона, он собирает `interiors/<formid>.f3m` + `.game` (11 интерьеров
  Goodsprings, `--no-interiors` отключает). Runtime: `world_find_door` по
  resident-ячейкам, `enter_interior`/`leave_interior`, `world_release_cells`
  (интерьер и кольцо не конкурируют за linear), `world_draw_interior`.
  Игрок в мире переведён на fixed step 60 Гц: после загрузки интерьера
  `dt` достигал 0.25 с, и гравитация протаскивала капсулу сквозь пол.
  `collision.c` дедуплицирует ячейки в 3×3-обходе (интерьер отвечает на все
  grid-запросы). Проверено в Azahar: цикл салун ↔ улица три раза,
  `grounded 1` внутри, linear free 13,7 МиБ в интерьере и 7,3 МиБ в мире.
- **M6 — HUD и пауза (2026-11-11):** нижний экран показывает HP/AP/ammo-
  заглушки, FPS, prompt и управление; `L` скрывает/показывает отладочные
  строки (pos/cell/resident/linear free). `START` — пауза (`START`
  продолжить, `SELECT` выйти), HUD обновляется раз в 60 кадров. Прицел
  включён по умолчанию (`nocrosshair.txt` — opt-out). `autoplay.txt = doors`
  — unattended-цикл дверей (стоять, вращаться, A каждые 30 кадров).
- **M7 — Pip-Boy (2026-11-11):** нижний экран заменён на живой citro2d-
  Pip-Boy 320x240: статус-строка, вкладки STAT/ITEMS/DATA/MAP, touch и
  физическая навигация, темы, scanlines/flicker, уведомления, карта,
  инвентарь через `PipBoyInventoryOps`, настройки с отдельным
  `sdmc:/3ds/fnv/pipboy.cfg`. Пауза стала стеком причин
  (`game_pause.h`): инвентарь и настройки останавливают симуляцию, верхний
  экран затемняется, закрытие возвращает прежнюю live-вкладку. `L/R` —
  вкладки, `START` — настройки, `SELECT` — выход. Хост-тесты чистой логики:
  138 проверок (`make -C platform/fnvload/tests run`). Подробности:
  `docs/PIPBOY.md`. Железный soak и замеры кадра ещё впереди.
- **Дальше:** полный WastelandNV, погодные `WTHR`, вода `NNAM`, object LOD,
  затем M7 железо.
