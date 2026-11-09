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
- stage 4 становится отладочным режимом, игра — отдельным режимом stage 5.

## 2. Архитектура

```
tools/assets/
  esm.py                 + XTEL (двери), XACT/контейнеры
  nif.py                 + bhk* (коллизия), иначе fallback по render-mesh
  convert_area.py        + --game-data: area.game
  game_data.py           новый writer/reader G5M
platform/fnvload/
  render_f3m.c/.h        загрузка F3M1/F3M2, GPU, draw
  stream.c/.h            кольцо ячеек, память, LOD
  collision.c/.h         капсула, треугольники, примитивы, BVH
  player.c/.h            ввод, движение, камера, стойка
  interact.c/.h          луч, двери, контейнеры, prompts
  hud.c/.h               верхний crosshair, нижний экран
  game.c/.h              fixed-step loop, переходы сцен
  main.cpp               + режим play.txt / gameonly.txt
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

### M5. HUD и мелочи (1 сессия)
- Crosshair, health/AP/ammo-заглушки, debug-панель, пауза.
- Критерий: HUD не ломает TEV/текстуры, нижний экран читаем.

### M6. Железо (1 сессия)
- Сборка, SD-ассеты, 10-минутный прогон, замер frame time/памяти.
- Критерий: без дампа, 30+ FPS, дверной цикл.

## 11. Что осознанно откладываем на этап 6

- чтение ESM/NIF в runtime вместо предварительной конвертации;
- `TESObjectCELL`/`TESObjectREFR` как источник истины для форм и состояний;
- скрипты, CTDA, диалоги, квесты;
- AI/боёвка, оружие, урон, VATS;
- инвентарь, контейнеры, Pip-Boy, меню;
- Jolt и динамические объекты/ragdoll;
- звук, музыка, радио;
- save/load;
- DLC/моды и полноценный LOD/water shader.

## 12. Первые задачи в порядке выполнения

1. `esm.py`: разобрать `XTEL`, добавить `RefInfo.teleport`.
2. `convert_area.py`: `--game-data` и `--spawn`; writer `G5M` (terrain,
   spawn, doors) + тесты roundtrip.
3. Вынести `render_f3m`/`stream` из `render_test.c`, не меняя поведение.
4. `player.c`: капсула, гравитация, heightfield collision, ввод.
5. `nif.py`: bhk-примитивы; `--game-data` пишет collision shapes.
6. `interact.c` + `XTEL` + `--interior`; проверить дверной цикл.
7. HUD, `play.txt`, `autoplay.txt`, прогон в Azahar.
8. Сборка и прогон на New 3DS.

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
- **Железо**: Azahar не доказывает железо; M6 обязателен.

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
- **V-flip исправлен:** UV больше не инвертируются по умолчанию
  (PICA200/tex3ds top-left origin); `--flip-v` — legacy opt-in. Это должно
  исправить перевёрнутые плакаты и надписи.
- **Дальше:** M5 crosshair/HUD; M6 сборка и прогон на New 3DS.
