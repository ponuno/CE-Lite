# Asset converter for the 3DS port

Инструменты подготовки ассетов Fallout: New Vegas для New 3DS. Работают
**только на ПК**, читают оригинальные ESM/BSA/DDS/NIF и пишут производный
набор в отдельный каталог. Игровые файлы не изменяются и в репозиторий не
попадают.

Поддерживаются:

- BSA v104/v105 (`bsa.py`);
- DDS DXT1/3/5, BC4/BC5 и несжатые RGB/RGBA (`dds.py`);
- статические NIF `20.2.0.7` / BSVER 34 (`nif.py`): diffuse + normal maps,
  alpha test/blend, unlit;
- ESM/TES4: ячейки, REFR и MODL базовых форм (`esm.py`);
- сборка одной интерьерной ячейки в статическую сцену `F3M1` (`convert_cell.py`).

## Быстрый старт: ячейка

```bash
python tools/assets/cell_probe.py \
    --game "D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru" \
    --cell RanchHouseInterior03 --details

python tools/assets/convert_cell.py \
    --game "D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru" \
    --cell RanchHouseInterior03 --out D:/fnv-cell --max-texture 256
```

`cell_probe.py --list --min-refs 10 --max-refs 60` показывает кандидатов;
`--json` сохраняет отчёт. `convert_cell.py` пишет:

```
<out>/cell.f3m                 статическая сцена F3M1
<out>/textures/.../*.t3x       уникальные диффузные текстуры
<out>/camera.txt               eye x y z + yaw/pitch в градусах
<out>/cell.json                отчёт: REFR, меши, текстуры, бюджет, ошибки
```

На SD (или в `%APPDATA%\Azahar\sdmc`):

```
sdmc:/3ds/fnvviewer/cell.f3m
sdmc:/3ds/fnvviewer/camera.txt
sdmc:/3ds/fnvviewer/textures/...
```

`fnvload` stage 4 сам выбирает `cell.f3m`; если его нет — рисует старую
`scene.f3m` и пишет `stage 4: scene ... (fallback: cell.f3m missing)`.

## ESM reader (`esm.py`)

Минимальный TES4-парсер, достаточный для извлечения ячейки:

- 24-байтовые record/group headers, вложенные `GRUP` (типы 0, 2, 3, 6, 8, 9,
  10);
- сжатые записи (`0x00040000`, zlib + 4-байтовый исходный размер);
- `XXXX` перед subrecord;
- `CELL` (`EDID`, `DATA`), `REFR`/`ACHR` (`NAME`, `DATA`, `XSCL`);
- `MODL` (и `MOD2`/`MOD3`/`MOD4` как fallback) базовых форм.

Неизвестные группы и записи пропускаются по объявленному размеру. API:

```python
esm = EsmFile("Data/FalloutNV.esm")
cell = esm.cell_by_edid("RanchHouseInterior03")
for ref in esm.refs(cell):
    form = esm.form(ref.base_id)
    print(ref.base_id, form.signature, esm.model_path(form))
```

Ограничения: только один master-файл; локализованные строки не
разворачиваются (EDID/MODL всегда обычные строки); отсутствующие формы и
формы из неподключённых мастеров попадают в отчёт, но не останавливают
конвертер.

## Быстрый тестовый ESM (`trim_esm.py`)

Полный `FalloutNV.esm` — 245 МиБ, из них 192 МиБ WRLD и 12 МиБ CELL. Для
итераций по одной интерьерной ячейке можно собрать маленький мастер:

```bash
python tools/assets/trim_esm.py \
    --esm "D:/.../Data/FalloutNV.esm" \
    --cell RanchHouseInterior03 \
    --out D:/fnv-quick/Data/FalloutNV.min.esm --minimal
```

Он копирует TES4-заголовок, все top-level группы кроме WRLD/CELL и только
поддерево выбранной ячейки. FormID и байты записей не меняются. `--minimal`
оставляет минимальный набор групп, на котором `LoadDataFiles` уже возвращает
1: ~9,9 МиБ, stage 3 в native `fnvemu` ~6 с вместо ~401 с, в Azahar ~18 с
вместо ~258 с. Без `--minimal` остаются все не-WRLD/CELL группы (~30 МиБ) —
полезно, если minimal-набор чего-то не хватает.

Это **тестовый** мастер: в нём одна ячейка и нет exterior-мира, играть на нём
нельзя. На SD удобно держать `FalloutNV.esm` и `FalloutNV.min.esm`, а выбор
делать файлом `sdmc:/3ds/fnv/master.txt`.

## Несколько ячеек (`convert_cells.py`)

`convert_cells.py` запускает `convert_cell.py` для списка ячеек, объединяет
деревья текстур и упаковывает всё в `cells.f3m` (F3M2). В приложении ячейки
переключаются **L/R**; в памяти держится только текущая ячейка, остальные
загружаются с SD по требованию.

```bash
python tools/assets/convert_cells.py \
    --game "D:/.../Fallout New Vegas enplczru" \
    --cell RanchHouseInterior03 \
    --cell NovacMotelRoomQueen1 \
    --cell QJMachineShop \
    --out D:/fnv-cells --max-texture 256
```

Выход: `cells.f3m`, `cells.json`, общий `textures/`. Формат:

```
char magic[4] = "F3M2"
u32 version = 1
u32 cell_count
per cell:
    u32 name_length
    f32 bounds_min[3], bounds_max[3]
    f32 camera_eye[3], f32 yaw, f32 pitch
    u32 mesh_count
    char name[name_length]
    per mesh: как в F3M1
```

`fnvload` выбирает `cells.f3m` → `cell.f3m` → `scene.f3m`. В тестовом режиме
`autocycle.txt` переключает ячейки каждые 240 кадров (для unattended-прогонов).

Расход линейной памяти: пилотные три ячейки — 83 меша, из них одновременно
загружается только одна. `RanchHouseInterior03` ~221 КиБ, `NovacMotelRoomQueen1`
~1,05 МиБ, `QJMachineShop` ~1,35 МиБ; текстуры на диске ~2,8 МиБ. При
переключении старая ячейка освобождается до загрузки новой.

## Exterior (`convert_area.py`)

`esm.py` читает `WRLD` и exterior-`CELL` (`XCLC` grid), `convert_area.py`
собирает кусок мира в один `area.f3m`:

```bash
python tools/assets/convert_area.py \
    --game "D:/.../Fallout New Vegas enplczru" \
    --cell Goodsprings --radius 3000 --max-refs 10 \
    --out D:/fnv-area --max-texture 128 --max-normal 32 \
    --lod-max-texture 64 --stream
```

- центр задаётся exterior-ячейкой (`--cell`) или точкой `--center x,y`
  (+ `--world` при необходимости);
- выбираются ячейки, чьи 4096-юнитовые квадраты пересекают радиус;
- для каждой ячейки `convert_cell.py` получает фиксированные `--center/--radius`
  и оставляет ближайшие REFR (`--max-refs` сортирует по расстоянию);
- per-cell F3M1 сливаются в `area.f3m`, текстуры — в общий `textures/`;
- камера по умолчанию смотрит на площадь сверху/со стороны, не eye-level.

Земля: `LAND`/`VHGT` → сетка 33×33 на ячейку (128 юнитов), нормали из высот,
базовая текстура через `LTEX.TNAM → TXST.TX00`. Дельты VHGT накапливаются
внутри строки, а первый vertex строки отсчитывается от первого vertex
предыдущей строки (плоский `cumsum` искривлял рельеф). И offset, и каждая
дельта — в единицах 8 (`LAND_DELTA_SCALE`); забыть множитель у дельт значит
сжать рельеф в 8 раз. `--land-uv` задаёт число повторов текстуры на ячейку
(по умолчанию 16).

Соседние VHGT-сетки после этого совпадают на общих рёбрах вплоть до 0 юнитов
(проверено на Goodsprings: 50 пар ячеек). Усреднение общих вершин
(`TerrainEdges`, `blend_terrain_edges`) остаётся страховкой, но ничего не
двигает, поэтому VNML-нормали сохраняются. Разные базовые текстуры на границе
пока видны: `ATXT`/`VTXT` (дополнительные слои) не конвертируются.

Вода: `CELL.XCLW` (высота; `+FLT_MAX` = воды нет), `CELL.XCWT` → `WATR`
(`NNAM` — ripple normal/noise map, `ANAM` — opacity, `DNAM` — shallow/deep/
reflection RGB). Плоскость на высоте XCLW красится shallow-цветом из DNAM,
рисуется с alpha-blend и two-sided; terrain выше неё перекрывает воду
depth-тестом. `NNAM` пока не используется: без water-шейдера bump-карта даёт
красную плитку. `--no-water`, `--water-alpha`, `--water-uv` (repeats для
будущей normal-карты).

LOD: level4-блоки `landscape\lod\<world>\<world>.level4.xN.yN.nif` (4×4
ячейки) вокруг выбранной площади. Треугольники, целиком накрытые ячейками с
high-res terrain, отбрасываются; под ячейками без `LAND` LOD остаётся, чтобы
не было дыр. LOD опускается на `--lod-z-offset 16`, чтобы не z-fighting'овать
с terrain. Текстуры — ETC1, `--lod-max-texture 128`.
`--no-lod`, `--lod-rings 1`, `--lod-max-blocks 24`.

Streaming: `--stream` пишет `area.f3m` как F3M2 — по записи на ячейку
(`cell_<gx>_<gy>`) плюс запись `lod`. Runtime держит кольцо 3×3 вокруг
камеры и `lod`, дальние ячейки выгружает (с проверкой свободной линейной
памяти). Камера свободная: circle pad — движение, D-pad/C-stick — поворот;
`autocycle.txt` двигает камеру вперёд для unattended-прогонов. Без
`--stream` файл остаётся F3M1 (все батчи слиты по материалам).

Stage 4 ищет `area.f3m` раньше `cells.f3m`. Бюджет площади — 5 МиБ файла и
7 МиБ оценки GPU (линейная куча 8 МиБ). Goodsprings `--radius 1500
--max-refs 60` с землёй даёт ~48 тыс. вершин / 90 тыс. треугольников и
`area.f3m` ~2,7 МиБ; `--radius 3000 --max-refs 10` — 9 ячеек, 39 батчей,
76 тыс. вершин / 163 тыс. треугольников, 4,3 МиБ (из них 12 LOD-блоков).

## Game data (`area.game`, G5M1)

`--game-data` пишет рядом с `area.f3m` бинарный сайдкар `area.game`:

- `REFR.XTEL` теперь читается (`RefInfo.teleport`: form ID назначения,
  позиция, поворот, flags). Двери — это `DOOR`-REFR с `XTEL`; они часто
  лежат в persistent-группе, поэтому `convert_area` ищет их **по мировой
  позиции** внутри выбранных ячеек, а не по группе CELL.
- terrain 33×33 на ячейку — те же высоты, что попали в terrain-меш после
  `blend_terrain_edges`; runtime интерполирует их тем же разбиением
  треугольников.
- spawn: `--spawn x,y,z[,yaw_deg]`, иначе первый REFR с `PlayerStart` в
  EDID, иначе центр первой ячейки на высоте terrain + 32.
- doors: позиция/yaw, AABB, `dest_scene`/`dest_cell` (0 = эта сцена, -1 =
  сцена не входит в файл), `dest_pos`/`dest_yaw` из `XTEL`.
- static shapes: bhk-примитивы из NIF (`bhkBoxShape`,
  `bhkConvexVerticesShape`, `bhkCapsuleShape`, `bhkSphereShape`,
  `bhkPackedNiTriStripsShape`/`bhkMoppBvTreeShape`, `bhkListShape`,
  `bhkTransformShape`). Convex/capsule/sphere приближаются OBB, packed
  tri-strips остаются треугольниками. Havok-геометрия умножается на
  `HAVOK_SCALE = 7.0` (Gamebryo units per Havok unit), затем на матрицу REFR.
  Каждый shape пишет world AABB (`bounds[6]`) для broadphase.

Формат и writer/reader — `game_data.py`; runtime-читатель —
`platform/fnvload/game_data.c`. Тесты: `test_game_data.py`,
`test_esm.py` (XTEL roundtrip).

Быстрый прогон stage 5:

```bash
python tools/assets/convert_area.py --game "D:/.../Fallout New Vegas enplczru" \
    --cell 0x000DAEB9 --center=-68500,3200 --radius 4000 \
    --max-refs 12 --include-ref 0x1055e0 --include-ref 0x10636f \
    --out D:/fnv-final --max-texture 64 --max-normal 32 \
    --lod-max-texture 64 --stream --game-data
```

`--include-ref` (repeatable) добавляет REFR, которые не попадают в
`--radius`/`--max-refs` или лежат в persistent-группе (салун и его дверь).
Итог: 8 ячеек, 70 collision shapes / 4602 треугольника, `area.f3m`
4,35 МиБ, `area.game` 128 552 байта.

Интерьер для дверного цикла:

```bash
python tools/assets/convert_area.py --game "D:/.../Fallout New Vegas enplczru" \
    --interior GSProspectorSaloonInterior --center 470,492 --radius 800 \
    --max-refs 0 --signatures STAT,FURN,DOOR,ACTI,CONT,TERM \
    --out D:/fnv-saloon-int --max-texture 128 --max-normal 32 --game-data
```

Выход: `interior.f3m` (F3M1) + `interior.game` (G5M, interior-сцена).
`--signatures` отбрасывает мелкий декор, `--center/--radius` оставляют
входную часть комнаты. Дверные bhk-боксы не попадают в collision: дверь —
интерактивный триггер, а не стена.

**V-координаты:** по умолчанию UV инвертируются по V (`v' = 1-v`):
tex3ds/PICA200 используют bottom-left origin, NIF/Gamebryo — top-left
(D3D). Без этого надписи из атласов (`nv_goodspringsfonts`) попадают в
чужие строки и превращаются в мусор. `--no-flip-v` — только для
отладки; `--flip-v` — устаревший no-op. Если ассеты собраны старым
конвертером, их нужно пересобрать.

## Полный мир (`convert_world.py`, M5)

`convert_world.py` конвертирует exterior-ячейки WRLD в каталог, который
runtime грузит по одной ячейке:

```
<out>/world.idx                 # W5M1: grid, bounds, spawn, LOD, пути
<out>/cells/<gx>_<gy>.f3m       # F3M1 на ячейку
<out>/cells/<gx>_<gy>.game      # G5M1: terrain, doors, collision
<out>/lod/<bx>_<by>.f3m         # baked level-4 terrain LOD (4x4 cell)
<out>/textures/...              # общий дедуплицированный t3x-кэш
<out>/textures/sky/...          # nv_wastelanduppersky + horizon clouds
<out>/world_report.json
<out>/_world_cache.json         # подпись ячейки -> повторный запуск
<out>/_textures.json            # кэш конвертации текстур
```

### Многослойная земля (`--bake-terrain`)

FNV-ячейка описывает землю четырьмя базовыми текстурами (`BTXT`, по одной
на квадрант) и до шести альфа-слоёв на квадрант (`ATXT` + `VTXT`, сетка
17×17). Раньше конвертер брал только первую базовую текстуру, поэтому
дороги, песок и щебень отсутствовали. Теперь `terrain_bake.py` композитит
все слои в одну текстуру на ячейку:

- базовая текстура квадранта тайлится `--terrain-tiling` раз (по умолчанию
  2.0, как `fLandTextureTilingMult` в `Fallout.ini`);
- альфа-слои накладываются по билинейной маске из `VTXT`;
- цвета `VCLR` модулируют результат, нормали `VNML` идут в террейн-меш;
- результат пишется в `textures/terrain/<gx>_<gy>.t3x` (ETC1 + mipmaps);
- `--terrain-bake-size` (512 по умолчанию; 1024 заметно резче, но 5
  resident-ячеек уже не влезают в 12 МиБ linear вместе с текстурами) —
  сторона атласа; `--terrain-texture-size` (128/256) — исходный размер
  плитки;
- поверх атласа runtime накладывает **detail-карту** — базовую текстуру
  квадранта, тайлящуюся 8× на ячейку (TEV stage 1, 25%); это возвращает
  крупный план, который теряется при запекании 4096 юнитов в 512/1024 px.
  `normal_tex` в F3M с флагом `FLAG_DETAIL` — это detail-карта, не normal
  map;
- `--no-bake-terrain` возвращает старое поведение (одна текстура, тайлинг);
  `--rebuild-terrain` форсирует пересборку; `--max-detail` (128) —
  сторона detail-карты.

`--bake-terrain` включён по умолчанию и в `convert_area.py`; для интерьеров
он ничего не делает.

### SpeedTree-билборды (`TREE`)

Модель `TREE` — это `\\Name.spt` (SpeedTree), а не NIF. Вместо пропуска
конвертер строит две скрещённые плоскости по `OBND` и берёт готовый
билборд `textures/trees/billboards/<edid>.dds`; alpha-test 128, two-sided.
Это возвращает кусты и юкки Goodsprings (312 REFR в регионе) без разбора
SPT. Кросс-билборды имеют приоритет выше мелкого декора в бюджете ячейки.

### Небо и туман

`convert_world.py` один раз конвертирует `textures/sky/nv_wastelanduppersky.dds`
и `nv_wastelandhorizonclouds.dds` в `textures/sky/`. Runtime `f3m_draw_sky`
рисует градиентный купол, а при наличии файла — проецирует облачную
текстуру на верхнюю полусферу (равнопромежуточная развёртка) и включает
PICA-туман (near 1, far 60000, density 9e-5). Цвет тумана и градиент —
ясный день Mojave; погодные `WTHR`-пресеты — следующий шаг.

В отличие от `convert_area.py`, ESM и индекс BSA открываются **один раз**,
`convert_cell.py` вызывается внутри процесса, модели и текстуры
переиспользуются между ячейками. Повторный запуск пропускает ячейки с той
же подписью (ESM mtime/size, настройки, form ID) и существующие `.f3m`/
`.game`; `--rebuild` форсирует пересборку.

Швы terrain сглаживаются по соседним `LAND`-записям (`TerrainEdges`), а не
усреднением всех мешей в памяти: ячейку можно записать и сразу освободить.

```bash
py -3 tools/assets/convert_world.py \
    --game "D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru" \
    --region=-20,-2,-15,2 --out D:/fnv-world \
    --max-texture 256 --no-normal-maps \
    --max-cell-triangles 25000 --terrain-bake-size 512 \
    --terrain-texture-size 128 --lod-rings 1 --lod-max-texture 128 \
    --spawn=-72700,-3000,0,97
```

`--region x0,y0,x1,y1` — включительный прямоугольник в координатах сетки;
без него берётся весь WastelandNV. `--dry-run` только перечисляет ячейки.
`--cell-reports` пишет `cells/<gx>_<gy>.json` для разбора.

`--mesh-bin N` делит слитые по материалу батчи на квадраты N×N юнитов
(по центроиду треугольника), пересобирая только используемые вершины.
Без этого AABB батча покрывает всю ячейку и per-mesh frustum culling в
runtime почти ничего не отбрасывает. Terrain и water не делятся (земля
нужна везде, а кромки terrain сшиваются между ячейками).

`--decimate K` — офлайн-упрощение каждого батча до доли K треугольников через
attribute-aware QEM из `tools/niflod` (`niflod/nif_adapter.py`). UV-швы,
hard edges и material boundaries входят в ошибку; geometry-only
`fast_simplification`-путь удалён. Terrain/water и батчи меньше 64
треугольников не упрощаются. Backend и triangle before/after пишутся в
`cell.json` (`decimation`). Опция остаётся opt-in: конкретный K всё ещё требует
визуальной проверки и `perf_report`.

**Авторский LOD.** По умолчанию `convert_world` пишет рядом с полной
ячейкой `cells/<gx>_<gy>.lod.f3m`: те же объекты, но для моделей с
`*_lod.nif` (дома, салун, магазин, школа и т.д.) берётся игровой
низкополигональный вариант; мелкий декор (< `--lod-drop-size`, по
умолчанию 96 юнитов) в дальних ячейках не пишется. Terrain и вода
копируются из полной ячейки без изменений. Runtime грузит полную
геометрию только для центральной ячейки, а кольцо — `.lod.f3m`;
при переходе через границу ячейки роль перезагружается. `--no-cell-lod`
отключает вариант. Это сохраняет качество вблизи и режет треугольники
на горизонте.

Мипы: с версии M5f непрозрачные текстуры писались без мипов, но cut-out
и terrain сохраняли их. На полном мире выборка мипов некоторых cut-out
текстур вешала GPU; runtime теперь по умолчанию берёт только уровень 0
(`sdmc:/3ds/fnv/mips.txt` включает мипы обратно).

В runtime `nocull.txt` выключает per-mesh culling, `nodist.txt` — отсечение
мелких дальних мешей, `nostate.txt` — кэш повторяющегося GPU-состояния.

Бюджеты (`--max-model-triangles`, `--max-cell-triangles`) нужны из-за
линейной кучи 3DS. Модели делятся на приоритеты: SCOL/architecture
(дома) → TREE-билборды → камни/растительность → ACTI/CONT/TERM/FURN →
мелкий декор. При переполнении ячейки крупные модели отбрасываются, а не
середина города; гигантские SCOL (кукуруза/заборы, 58–78 тыс.
треугольников) отсекаются `--max-model-triangles`.

`os_3ds.c` оставляет newlib-heap **72 МиБ** (stage 3 исторически требует
этот запас) и поднимает linear до **12 МиБ** из 96 МиБ heap-области; арена
VirtualAlloc не используется. Текущий срез (30 ячеек Goodsprings,
512-террейн, 256-текстуры, `--max-cell-triangles 25000`): 757 тыс.
треугольников, 16 LOD-блоков, ~35 МиБ на SD.

Текстуры импортируются в отдельный **VRAM-пул (6 МиБ)**, а не в linear;
при нехватке/фрагментации `render_f3m` откатывается в linear. Непрозрачные
диффузные текстуры кодируются **ETC1** (4 бита/тексель) и **без мипов**:
фильтрованные мипы этих атласов давали чёрные точки на дальних стенах
(`sdmc:/3ds/fnv/nomip.txt` подтверждает: только уровень 0 — точек нет).
Cut-out-текстуры (деревья, вывески, заборы) и terrain мипы сохраняют.
`dilate_rgb` перед кодированием заполняет RGB в alpha=0 и в чёрном padding
DXT1-атласов, чтобы мипы не темнели на краях UV-островов.

При стриминге `f3m_texture_cache_collect()` освобождает текстуры, на
которые больше не ссылается ни одна resident-ячейка. Итог в Azahar
(400 % CPU): 5 resident-ячеек вместо 2–3, `defer` нет, 51 текстура,
linear free ~0,94 МиБ, VRAM free ~2,3 МиБ, ~40 FPS в статике. Отсечение по
пирамиде видимости на ячейку и backface culling дают почти двукратный рост
FPS на плотных улицах.

Ограничение этого шага: ячейка грузится целиком, поэтому размер
`--max-cell-triangles` определяет, сколько объектов попадёт в кадр.
Следующий шаг — разделить terrain и props или резать props на под-чанки,
чтобы держать все объекты при меньшем resident-наборе.

Тесты: `test_world_index.py`, `test_world_convert.py` (region, bounds,
terrain edges, подпись кэша).

## NIF

`nif.py` читает `BSFadeNode`, `NiNode` и известные подклассы
(`BSMultiBoundNode`, `BSMultiBoundRoom`, `BSOrderedNode`, `NiLODNode`,
`NiSwitchNode`, `NiBillboardNode`, `NiBSPNode`): у них сначала идёт
унаследованная часть `NiNode` с массивом children, поэтому обход безопасен,
даже если хвостовые поля подкласса не разобраны.

Геометрия: `NiTriShape`/`NiTriStrips` + `NiTriShapeData`/`NiTriStripsData`.
Материалы:

- `BSShaderPPLightingProperty` + `BSShaderTextureSet` — слот 0 diffuse,
  слот 1 normal map;
- `BSShaderNoLightingProperty` — FileName glow-карты, флаг `unlit`;
- `NiMaterialProperty` — alpha и цвет;
- `NiAlphaProperty` — blend (bit 0), source/dest AlphaFunction (bits 1-4/5-8),
  test (bit 9), test function (bits 10-12), threshold (следующий байт);
- `NiStencilProperty` — two-sided.

Если нормалей или UV нет, подставляются `(0,0,1)` и `(0,0)`. Неизвестные
shader-свойства попадают в `cell.json` (`unsupported_properties`).

## Сборка ячейки (`convert_cell.py`)

1. Находит CELL по EDID/FormID, собирает REFR.
2. Пропускает ACHR/NPC, маркеры (`Marker*`, `AudioMarker`), формы без MODL и
   формы из отсутствующих мастеров.
3. Загружает каждый уникальный NIF один раз (loose `Data` → BSA,
   регистронезависимо; к MODL добавляется `meshes/`).
4. Применяет к вершинам и нормалям матрицу REFR:

   ```
   M = T(position) * Rz * Ry * Rx * S(XSCL)
   ```

   Порядок поворотов зафиксирован в `ref_matrix()` и покрыт тестом; если
   стены/пол окажутся повёрнуты, менять его нужно в одном месте.
5. Группирует треугольники по `(texture, alpha mode, alpha test, normal map,
   unlit, color)`, режет батч при 65535 вершинах (16-битные индексы F3M1).
6. Конвертирует только уникальные текстуры: diffuse — `auto-etc1` (256 px),
   normal maps — RGB8 без блочного сжатия (64 px по умолчанию), mipmaps в
   обоих случаях. `--max-normal 128` даёт больше деталей, но заметно больше
   GPU-памяти (128² RGB8 ≈ 64 КиБ на карту с mipmaps).
7. Считает бюджет: `cell.f3m` ≤ 2,5 МиБ, текстуры+нормали на диске ≤ 4 МиБ,
   оценка GPU ≤ 6 МиБ (линейная куча 8 МиБ). Превышение — предупреждение в
   `cell.json`, не падение.
8. Пишет `cell.f3m`, `textures/`, `camera.txt`, `cell.json`.

Полезные флаги: `--dry-run`, `--max-refs`, `--radius`,
`--skip-transparent`, `--skip-unlit`, `--no-normal-maps`, `--max-normal`,
`--no-textures`, `--no-flip-v`, `--camera auto|x,y,z,yaw,pitch`.

Unlit-геометрия (`BSShaderNoLightingProperty`, светящиеся плоскости окон)
включается по умолчанию. Runtime рисует её через `GPU_REPLACE`, не отвязывая
light env. Плоскости без текстуры, но с emissive-цветом (окна), сохраняются и
заливаются этим цветом; `*Marker*`/helper-плоскости пропускаются.
`--skip-unlit` оставлен для сравнения. Внутри каждого прохода textured-батчи
пишутся раньше untextured: иначе PICA200 отдаёт белый цвет для следующих
lit-мешей. Нормали каждого батча считаются автоматически из позиций и UV при
записи F3M.

## Формат F3M1 (`f3m.py`)

Little-endian, версия 5 (читатель по-прежнему принимает файлы версий 1–4):

```
char magic[4] = "F3M1"
u32 version = 5
u32 mesh_count
f32 bounds_min[3], bounds_max[3]
per mesh:
    u32 vertex_count, u32 index_count
    f32 color[4]                  # RGB + alpha (alpha < 1 = transparent)
    u32 flags                     # bit0 unlit, bit1 alpha test, bit2 two-sided,
                                  # bit3 terrain, bit4 water, bit5 detail,
                                  # bit6 alpha blend,
                                  # bits 8..15 alpha-test threshold,
                                  # bits 16..19 Gamebryo test func + 1,
                                  # bits 20..23 blend src + 1,
                                  # bits 24..27 blend dst + 1
    u32 texture_length
    u32 normal_length
    f32 origin[3]                 # центр AABB меша для квантования позиций
    f32 scale                     # шагов квантования на юнит мира
    char texture[texture_length]  # путь .t3x от asset root; пусто = без текстуры
    char normal[normal_length]    # normal map .t3x; пусто = без карты
    vertex[vertex_count]          # 24 байта:
                                  # s16 x y z 0 | f32 u v | s8 n n n 127 | s8 t t t 127
    u16 index[index_count]
```

Версия 3 добавила `FLAG_ALPHA_BLEND`: только такие батчи идут в
transparent-проход. Alpha-test-only материалы (деревья, вывески, окна) больше
не попадают в blend только из-за `alpha 0.99` — они рисуются в opaque-проходе
с depth write и `C3D_AlphaTest`. Старые файлы (v1/v2) по-прежнему трактуют
`alpha < 1` как blend, поэтому совместимы.

Версия 5 сжимает вершину с 44 до 24 байт: позиция — `int16` вокруг `origin`
(шаг `scale`, обычно 8 шагов/юнит), UV остаются float (в Gamebryo они бывают
±25000 после тайлинга), нормаль и тангент — `s8`. Вершинный шейдер разворачивает
позицию через uniforms `posScale`/`meshOrigin`; для старых файлов и неба
`posScale=1`, `meshOrigin=0`. PICA **не** нормализует byte/short атрибуты:
в шейдер приходит сырое целое как float, поэтому v5-шейдер сам умножает
позицию на `1/scale`, а нормали/тангенты нормализует существующий код.

`color[3] < 1.0` вместе с bit6 — alpha-blended batch: runtime рисует opaque
первыми, затем transparent без записи depth. В transparent-проходе water-батчи
(bit4) идут первыми, остальное стекло/эффекты — поверх них. Blend source/dest
берутся из `NiAlphaProperty`
(включая аддитивные `SRC_ALPHA, ONE`). Alpha-test-биты применяются через
`C3D_AlphaTest` с исходной Gamebryo test function и могут сочетаться с blend.
Unlit-батчи рисуются без fixed-function lighting. Normal map подключается к
texture unit 1; PICA200 lighting unit делает per-pixel bump по
касательному пространству, tangent считается конвертером и хранится в
вершине.

`camera.txt`: `eye_x eye_y eye_z yaw_deg pitch_deg`, `0/90` по yaw — +X/+Y.
Если файла нет, stage 4 использует старое авто-вращение `scene.f3m`.

## Текстуры (`convert_textures.py`)

```
BSA (или loose-файл) -> DDS -> уменьшение с сохранением пропорций
                     -> TGA -> tex3ds -> .t3x
```

- Декодирует DXT1/2/3/4/5, BC4/BC5 (ATI1/ATI2) и несжатые RGB/RGBA.
- `--max-size` ограничивает длинную сторону, `tex3ds` дополняет до степени
  двойки и делает ETC1/ETC1A4 + mipmaps.
- Нормали (`*_n.dds`): `convert_cell.py`/`convert_model.py` конвертируют их
  отдельно в RGB8 (24 бита, без блочного сжатия), `--max-normal` ограничивает
  сторону (по умолчанию 64 для ячеек, 256 для одной модели). Отдельный CLI `convert_textures.py` по
  умолчанию пропускает `*_n.dds`; `--include-normals` включает их.

`tex3ds` ищется в `PATH`, `C:/devkitPro/tools/bin/tex3ds.exe` и
`/opt/devkitpro/tools/bin`; переопределение — `TEX3DS`.

## Модель (`convert_model.py`)

Старая точка входа для одной модели; пишет `scene.f3m`, текстуры и
`model.json`. Использует тот же `nif.py`/`f3m.py`, поэтому alpha/unlit-поля
попадают и в одиночную сцену.

```bash
python tools/assets/convert_model.py \
    --game "D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru" \
    --nif "meshes/clutter/snowglobes/snowglobedisplay.nif" \
    --out D:/fnv-viewer --max-texture 512
```

## BSA

```bash
python tools/assets/bsa.py list "Data/Fallout - Textures.bsa" --filter "*snowglobe*"
python tools/assets/bsa.py extract "Data/Fallout - Textures.bsa" \
    "textures/clutter/snowglobes/snowglobe_glass_d.dds" out.dds
```

Особенности формата, которые учтены: offset папки хранится как
`смещение_имени + суммарная_длина_имён`; таблица имён файлов — отдельный блок
после папок; у Fallout 3/NV (флаг `0x100`) блок данных начинается с bzstring
полного пути; пустые строки в конце таблицы имён отбрасываются.

## C3M и skinned-персонажи

`convert_area.py`/`convert_world.py` собирают актёров через `character.py`, а
формат пишет `c3m.py`. Есть два явных режима:

- `--character-mode preserve` (по умолчанию) — геометрия и скининг
  конвертируются без изменения числа вершин/треугольников. Если исходник не
  влезает в runtime-лимиты, это ошибка; молчаливого clustering нет.
- `--character-mode experimental-cluster` — opt-in vertex clustering. Это
  экспериментальный режим; сохранение деформаций не проверено. Выход проходит
  ту же валидацию и те же runtime-лимиты.

Перед записью и после чтения готового C3M проверяются индексы, конечность
координат/UV/нормалей, корректность индексов костей, сумма весов ровно 255 и
лимиты `platform/fnvload/character.h`. Машиночитаемый отчёт:

```bash
py -3.13 tools/assets/capabilities.py
```

Он честно указывает: skinned inspection — поддерживается; C3M conversion —
поддерживается в заявленном scope; проверенное упрощение с сохранением
деформаций — пока нет.

## Тесты

```bash
python tools/assets/test_assets.py   # DDS/TGA/F3M1
python tools/assets/test_esm.py      # синтетический ESM: GRUP/сжатие/XXXX/REFR
python tools/assets/test_cell.py     # матрицы REFR, группировка, камера, F3M1
python tools/assets/test_trim_esm.py # обрезка ESM до одной ячейки
```

Тесты не требуют игровых файлов. Реальные проверки:

```bash
python tools/assets/cell_probe.py --game "D:/.../Fallout New Vegas enplczru" \
    --cell RanchHouseInterior03 --details --json D:/fnv-cell/probe.json
python tools/assets/convert_cell.py --game "D:/.../Fallout New Vegas enplczru" \
    --cell RanchHouseInterior03 --out D:/fnv-cell
```

Пилотная ячейка `RanchHouseInterior03` (vanilla `FalloutNV.esm`): 26 REFR,
25 с геометрией, 10 базовых форм (один `AudioMarker` пропускается), 5
уникальных текстур, ~5,2 тыс. вершин / ~9,0 тыс. треугольников.

## Ограничения

- Только base level DDS: mipmaps пересоздаются `tex3ds`; cube/volume не
  поддерживаются.
- DXT2/DXT4 трактуются как DXT3/DXT5.
- NIF: только Bethesda 20.2.0.7 (BSVER 34, Fallout 3/NV); Havok, скины,
  анимации и частицы пропускаются по размеру блока.
- MVP работает с одним `FalloutNV.esm`; DLC/моды и exterior-мир — следующие
  этапы. Water/LOD level4 реализованы; portals, object LOD и streaming по
  позиции камеры пока нет. Многослойная земля (`ATXT`/`VTXT`) не
  конвертируется, поэтому швы по текстурам на границе ячеек видны.
- Прозрачность без сортировки треугольников: transparent-батчи рисуются
  после opaque, поэтому возможны артефакты у пересекающегося стекла.
- Normal maps — RGB8 ради точности. При `--max-normal 64` одна карта с
  mipmaps занимает ~16 КиБ; 44 карты Novac — ~0,7 МиБ. `--max-normal 128`
  увеличивает это вчетверо (~2,9 МиБ) и может не влезть в линейную кучу.
- Зеркальные UV-острова дают неверную handedness у TBN (PICA200 выводит
  bitangent как `N x T`); это известное ограничение фиксированного конвейера.

## Следующий шаг

1. Прогнать Goodsprings 3×3 и Lake Mead на New 3DS (в Azahar уже 600 кадров
   без missing): швы terrain, вода, стык high-res/LOD, линейная память.
2. Проверить streaming (`--stream`) на железе: загрузка/выгрузка 3×3-кольца,
   поведение free-fly камеры, отсутствие фрагментации линейной кучи.
3. Multi-layer terrain (`ATXT`/`VTXT`) и Instancing, если понадобится.
