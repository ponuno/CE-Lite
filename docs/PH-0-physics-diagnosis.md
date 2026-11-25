# PH-0: почему банка/бутылка не реагировала

Статус: **диагноз по коду и по сохранённым данным прогона**, 2026-11-13.
Игровой код в этом документе не переписывается; перечислены точные места,
которые нужно исправить, и контрольные объекты для проверки.

## 1. Зафиксированный прогон

| Параметр | Значение |
|---|---|
| Build | `2026-11-13T18:13:31Z-9a896d1c8eaa` |
| Platform | Azahar, New 3DS profile, 100 % CPU, JIT off, Vulkan |
| Mode | **area gameplay** (`sdmc:/3ds/fnv/gameonly.txt`), не `world_run` |
| Assets | `sdmc:/3ds/fnvviewer/area.f3m` + `area.game` (9 cells, 51 body) |
| Spawn | `-73162.93 1312.435 8686.427`, yaw 72.8° (крыльцо Дока Митчелла) |
| Autoplay | `still`, 1800 frames |
| Save | `sdmc:/3ds/fnv/physics.sav` (2256 bytes) |
| Debug | `physdebug.txt` в том прогоне отсутствовал |

Лог: `sdmc:/3ds/fnv/fnvplat.log`, строки 49–50 и 772–803.

```text
physics: 51 bodies from 9 cells (0 skipped)
physics: restored 51 bodies from sdmc:/3ds/fnv/physics.sav
physics: physics: bodies 0 awake 0 sleep 0 pairs 0 contacts 0 ...
```

`created 51` при `bodies 0` — не «мир без тел»: `physics_world_refresh_metrics()`
никогда не вызывается в `game.c`, поэтому в лог попадает нулевая snapshot-структура.
Это отдельный дефект диагностики (см. §5).

## 2. Что именно лежит в area-сборке

`area.game` разобран `tools/assets/game_data.py`; базовые формы сопоставлены с
`FalloutNV.esm`.

- 39 dynamic-записей и 14 дверей; загружено 51 тело.
- Среди dynamic-записей **нет ни одной банки/бутылки**. Есть:
  - 10 растений `ACTI` (`NVBuffaloGourd_Fruited`, `NV_nevadaagave01`,
    `NVCoyoteTobacco`, `NV_barrelcactus01`, `NVBananaYucca`,
    `NVHoneyMesquite`, `NV_pricklypearcactus`, `NVJalapeno_Fruited`,
    `WhiteHorseNettle`) с mass 250;
  - 7 ящиков `CONT` `NV_GSCrateTall` (mass 250);
  - 2 почтовых ящика `CONT` `MailboxDestroyed01` (mass 0.5);
  - 1 магазин `AMMO` `AssaultRifleMagazine` (mass 7.4);
  - 1 верстак `ACTI` `reloadingbench` (mass 250);
  - двери `BODY_KINEMATIC`.
- 13 item-записей (бутылки `SSBottle02`, `WhiskeyBottle01Empty01`) находятся
  **вне** радиуса отрисовки area (`radius=4096`): например
  `0x10a209` в `(-68198.0, 5050.9, 8438.1)`. Они попали в `area.game`, но их
  модели не попали в `area.f3m`, потому что `item_objects.append_items()` не
  применяет radius-фильтр. Это отдельный дефект (см. §5).

В `world`-сборке (`D:\fnv-world-lod`) картина другая: 84 dynamic-тела, среди
них 10 `SSBottle02` (mass ≈ 20.5), 1 `WhiskeyBottle01Empty01` (≈ 7.3),
`SensorModule`, `RobotThing`, `BBGun01`, `AssaultRifleMagazine` и т.д.
Но `world_run.c` **не создаёт `PhysicsWorld` вообще** (см. §4).

## 3. Цепочка в area-режиме (`game.c`)

### 3.1 Видимая модель не связана с телом

`physics_load_scene()` (`platform/fnvload/game.c:612`) создаёт `PhysicsBody` из
`G5mDynamic`. Но рендер знает только два вида геометрии:

- статические F3M-меши, слитые конвертером;
- `f3m_draw_character_mesh()` для C3M-актёров.

Функции «нарисовать F3M-модель в transform тела» нет. `game.c:3107` рисует
dynamic-тела только как `physics_debug_box()` при включённом debug HUD.
Следовательно, у банки/бутылки **нет видимого instance**, который двигался бы
за `PhysicsBody`. Видимая банка — это вершины, запечённые в статический
material batch.

### 3.2 Статический дубликат остаётся на месте

`tools/assets/convert_cell.py:928-982` добавляет меши **всех** REFR в
`transformed`, включая те, для которых `dynamic_objects.append_dynamic()`
позже создаёт body. `tools/assets/convert_area.py:527-534` для того же REFR
вызывает и `append_collision_shapes()`, и `append_dynamic()`.

Итог: на месте банки одновременно существуют

1. статическая видимая геометрия;
2. статическая collision-форма (`G5mShape`);
3. невидимое dynamic-тело.

Статическая форма не удаляется и не помечается как «принадлежит dynamic REFR».

### 3.3 Выстрел попадает в статическую копию

`resolve_shot()` (`game.c:1450`) сравнивает:

- `npc_raycast_hit()`;
- `physics_world_raycast()` — AABB по dynamic-телам;
- `collision_raycast_kind()` — статические G5M-формы и террейн.

Если `world_dist < body_dist`, тело обнуляется (`game.c:1486-1487`).
Статическая копия банки стоит ровно там же, поэтому выстрел выбирает `world`,
а не `body`. Даже когда тело выбрано, импульс уходит в невидимый proxy.

### 3.4 Импульс без точки приложения

`game.c:1559` (старый код):

```c
physics_world_apply_impulse(&s_physics, body, impulse, NULL);
```

`point=NULL` отключает torque в `physics.c:343-352`. Off-centre выстрел не
вращает предмет. Это не главная причина «нет реакции», но без него банка
не может отлететь и крутиться.

### 3.5 Raycast — по AABB, не по форме

`physics_world_raycast()` (`physics.c:1091`) использует `ray_aabb()` по
`rt->aabb_min/max`. Для банки это приемлемо, но для тонкой/наклонной формы
даёт ложные попадания и не возвращает точку/нормаль. Для PH-3 нужен
shape-accurate raycast.

### 3.6 Метрики физики не обновляются

`physics_world_refresh_metrics()` (`physics.c:1169`) не вызывается ни из
`game.c`, ни из `physics_world_step()`. Поэтому `physics_debug_format()` печатает
`bodies 0 awake 0 ...` при 51 созданном теле. `physics_ms` при этом измеряется
отдельно и равен ~5 мс — по нему нельзя понять, что делает solver.

## 4. Цепочка в world-режиме (`world_run.c`)

`world_run.c` — отдельный free-fly/gameplay путь. Он **не включает**
`physics.c`:

- `world_resolve_shot()` (`world_run.c:681`) делает собственный raycast по
  `G5mDynamic` AABB и статическим формам;
- при `WORLD_SHOT_BODY` он вызывает `world_body_def()` и пишет
  `event=shot_hit target=body` (`world_run.c:728-742`);
- pickup (`world_run.c:753-778`) работает с `G5mDynamic` напрямую;
- `PhysicsWorld`, `physics_world_step()`, impulse, sleep/wake и collision
  response в этом файле отсутствуют.

Значит, в world-режиме банка не может двигаться **по построению**: код только
логирует попадание и, возможно, выдаёт предмет. Это ровно тот случай, который
задание запрещает принимать за «работающую физику».

## 5. Дополнительные дефекты, найденные по пути

1. **Классификация.** `tools/assets/dynamic_objects.py:24-37` включает `ACTI` в
   `MOVABLE_SIGNATURES`. В результате растения и верстак становятся dynamic
   телами с mass 250. Это не «движимый предмет» и зря занимает pool.
2. **Item radius.** `item_objects.append_items()` не фильтрует по
   `center/radius`, поэтому `area.game` содержит предметы за пределами
   отрисованной области.
3. **64-body cap.** `PHYSICS_MAX_BODIES=64`. В world-сборке 84 dynamic-записи;
   при загрузке 20 будут молча отброшены (`physics_world_add() < 0` →
   `++skipped`). Отчёт `world_report.json` этого не различает.
4. **`physics.sav`.** Один глобальный файл на все миры/слоты; `physics_restore_state()`
   применяет его к любому загруженному scene по FormID. Для area/world parity
   это не slot-local state.
5. **`world_run` без физики.** См. §4.

## 6. Контрольные объекты для PH-0

Чтобы не спорить «та ли это банка», в текущих сборках есть явно
идентифицированные аналоги:

| Объект | FormID | Base | Позиция | Где |
|---|---|---|---|---|
| MailboxDestroyed01 | `0x00107583` | `0x00017F2E` | `-72207.5, 1307.0, 8434.7` | area, cell `0x000DAEBB` |
| MailboxDestroyed01 | `0x0010758F` | `0x00017F2E` | `-71071.5, 3794.1, 8413.4` | area, cell `0x000DAEBB` |
| NV_GSCrateTall | `0x0010B8D0` | `0x001093C0` | `-69523.9, 2820.9, 8398.1` | area, cell `0x000DAEB9` |
| SSBottle02 | `0x0010A209` | `0x0010A1F6` | `-68198.0, 5050.9, 8438.1` | world, cell `-17_1` |
| SSBottle02 | `0x0010A208` | `0x0010A1F6` | `-68232.9, 5050.4, 8438.1` | world, cell `-17_1` |
| WhiskeyBottle01Empty01 | `0x0016AF1C` | `0x0005B6CE` | `-69229.4, 6707.3, 8552.4` | world, cell `-17_1` |
| AssaultRifleMagazine | `0x00177D3C` | `0x00004240` | `-68688.0, 555.5, 8226.5` | area, cell `0x000DAEB9` |

Для area-проверки ближе всего к спавну почтовый ящик `0x00107583`
(~1000 units). Для «настоящей банки» нужен world-режим или area с
`--radius`, включающим `SSBottle02`.

## 7. Что нужно исправить, чтобы банка реально двигалась

Порядок минимального слайса (PH-0 + PH-2/3), без смены backend:

1. **Конвертер: один REFR — один видимый instance.**
   - `dynamic_objects.py`: вынести `is_dynamic(form, shapes)`; убрать `ACTI`
     из автоматически подвижных (или требовать явный флаг/`bhkRigidBody`
     motion type).
   - `convert_cell.py`: не добавлять меши dynamic-REFR в статический
     `transformed`; писать для базовой формы отдельный `props/<base>.f3m` в
     **body-local** пространстве (вершины вокруг COM выбранного box).
   - `convert_area.py`: не вызывать `append_collision_shapes()` для REFR,
     который стал dynamic; иначе остаётся невидимая стенка.
   - `item_objects.py`: применять `center/radius` к item-записям.
2. **Runtime: рисовать prop instance.**
   - Новый `prop_render.c/.h`: кэш `base_form_id → F3mCell` (F3M1),
     `prop_render_prepare()` до `C3D_FrameBegin`, `prop_render_draw()` после
     world pass.
   - `render_f3m.c`: `f3m_load_model_file()` (standalone F3M1) и
     `f3m_draw_model(model, position, quaternion)` с `modelView = view * model`.
   - `game.c`: вызывать prepare/draw; рисовать все used bodies, включая
     sleeping (сон не должен скрывать предмет).
3. **Физика:**
   - передавать `hit` в `physics_world_apply_impulse()`;
   - shape-accurate raycast (box/sphere/capsule) и возврат точки/нормали;
   - `physics_world_refresh_metrics()` после step;
   - wake по попаданию (уже есть, но проверить ACTIVE/awake edge case);
   - убрать static duplicate из `collision_raycast` (следствие п.1).
4. **World parity:**
   - либо подключить `PhysicsWorld` к `world_run.c`, либо свести world gameplay
     к общему `game.c` runtime. Сейчас это два разных мира.
5. **Проверка:**
   - `physdebug.txt` + `autoplay=combat` + spawn у `0x00107583` (area) или
     `0x0010A209` (world);
   - лог должен показать `selected=body`, `visual=<prop>`, рост velocity и
     изменение transform на следующем кадре;
   - видео/кадры настоящей модели, не debug box.

## 7b. Второй проход: попадания и проваливание (2026-11-13)

После первого world-теста пользователь сообщил: бутылки можно сбить телом, но
выстрел по ним не попадает, и они почти полностью уходят под землю. Найдены две
причины:

1. **`collision_set_cell_source(world_find_cell)` не вызывался при старте
   world-режима.** Он вызывался только в `leave_interior()`. Поэтому
   `collision_terrain_height()` падал в `game_data_find_cell()` (area-синглтон),
   не находил world-ячейку и возвращал `false`. Следствие: у dynamic-тел не было
   ни terrain-контакта, ни static-контакта — бутылка падала сквозь стол и
   останавливалась ниже видимой земли. Исправлено: source ставится сразу после
   `world_load()`.
2. **Raycast выстрела использовал `G5mDynamic.position` — позицию спавна.**
   После падения/толчка тело было в другом месте, поэтому `world_probe_cell()`
   тестировал старый AABB. Исправлено: `world_physics_publish()` копирует
   `PhysicsBody.position/rotation` обратно в `G5mDynamic` после каждого шага.

Проверка после правок (тестовая ячейка `-17,1`, `autoplay=prop`):

```text
world: physics bodies 17 (capacity 64)
event=shot_hit target=body id=0x0010A203 damage=18.0 physics=1   (f=0)
event=shot_hit target=body id=0x0010A204 damage=18.0 physics=1   (f=120)
event=shot_hit target=body id=0x0010A203 damage=18.0 physics=1   (f=240, 360, 570, 690, 1170, 1380, 1740)
```

Бутылка `0x0010A203` падает со стола `8452.6` и останавливается на
`8381.1` при terrain `8366.3`, то есть ровно на половине высоты box (14.6) —
больше не проваливается. Повторные выстрелы попадают в неё уже в новом
положении.

Прыжки после первого варианта safety net были вызваны тем, что clamp поднимал
тело по AABB, а contact solver снова ронял его на угол. Заменено на
**центральный terrain-контакт**: точка контакта — `body.position.xy` на
высоте максимального ground под углами, нормаль вверх. Один контакт под
центром не даёт torque, поэтому наклонённая бутылка не раскачивается и
засыпает.

Главная причина «утопания» оказалась в `lowest_points()`: для box он брал
только четыре угла локальной грани `-Z`. У перевёрнутой/кувыркающейся
бутылки реальные нижние углы находятся на локальной грани `+Z`, поэтому
terrain-контакт их не видел — тело уходило на 28 единиц ниже ground и
продолжало спать. Теперь перебираются все 8 углов и остаются 4 с минимальным
мировым Z. Проверка: `0x0010A203` при rotation `-0.60,-0.80,0.05,0.02`
имеет `minz=8360.3` при `ground=8360.4`, то есть лежит ровно на земле.
Дополнительно `sleep_pass` не даёт телу заснуть, пока его AABB min ниже
terrain более чем на 1 единицу.

## 7b. Первый runtime-прогон world-режима (2026-11-13)

Собран тестовый мир из одной ячейки `-17,1` (`0x000DAEB8`) с
`--dynamic-visuals --max-cell-triangles 0`:

```text
.tmp/world-prop/cells/-17_1.f3m
.tmp/world-prop/cells/-17_1.game
.tmp/world-prop/props/0010A1F6.f3m     # SSBottle02
.tmp/world-prop/props/0005B6CE.f3m     # WhiskeyBottle01Empty01
.tmp/world-prop/props/001093C0.f3m     # NV_GSCrateTall
```

Мир скопирован на SD, `worldonly.txt` указывал на него, `worldgame.txt`
включал player mode, `autoplay.txt = prop` (новый тестовый режим: наводится на
ближайшее dynamic-тело и стреляет каждые 30 кадров), spawn
`-68360 5050 8365`.

`fnvplat.log`:

```text
world: physics bodies 17 (capacity 64)
world: prop aim id=0x0010A202 base=0x0010A1F6 dist=21.7 pos=-68375.4,5056.2,8452.6
```

`events.log`:

```text
t=5766 f=0 cat=PHYSICS event=shot_hit target=body id=0x0010A202 damage=18.0 physics=1
```

Позиция того же тела после попадания и нескольких шагов:

```text
world: prop aim id=0x0010A202 ... dist=67.0 pos=-68375.8,5060.5,8413.0
```

То есть в world-режиме теперь есть `PhysicsWorld`, попадание выбирает `body`
(не `world`), импульс применяется, тело падает/смещается, а prop-ассет
`0010A1F6.f3m` загружается (`textures/clutter/junk/ssbottle_d.t3x` импортирован
в кадре 0). Это закрывает логическую часть PH-0; видео/кадр с экрана в этой
сессии не снят (RPC Azahar и Ctrl+P не сработали), поэтому визуальный gate
формально ещё не закрыт.

## 7c. Мир исчезал на консоли через секунду

По логу `H:\3ds\fnv\fnvplat.log`: клетка загружалась
(`world: load -17,1: 37 meshes, resident 1`), но каждый perf-интервал был
`draws=0.0 tris=0 meshes=0.0` — `world_draw()` не отправлял ни одного меша.

Причин оказалось две:

1. **`f3m_cell_visible()` проверял только bounding sphere клетки.** Камера
   стояла у края клетки чуть **вне** сферы (расстояние 1620 при радиусе
   ~1500), и при повороте dot-product test отбрасывал всю клетку, хотя камера
   физически внутри её AABB. Исправлено: если eye внутри `cell->min..max`,
   клетка видима всегда.
2. **`world_draw()` не сбрасывал общий draw list.** Он вызывает
   `f3m_draw_cell_pass()` без `stream_prepare()`, поэтому pass уходит в
   inline-fallback и **дописывает** в `s_draw_list` (2048 записей) и
   `s_prepared_passes` (152 записи). Через ~50 кадров таблица заполнялась,
   `f3m_cell_pass_prepare()` возвращался рано, и каждый следующий pass
   рисовал 0 мешей — мир исчезал, хотя клетка оставалась resident. В Azahar
   это маскировалось prop-рендером: `f3m_draw_model()` сбрасывал draw list
   на каждой бутылке; на консоли бутылки были не в кадре, сброса не было.
   Исправлено: `f3m_draw_list_reset()` в начале `world_draw()`.

Проверка в Azahar: `world: submit avg 37.0 draws, 65201 tris, 53.0 meshes`
на кадрах 1500–2400 (было `0.0` после ~300 кадров).

После этого мир остался, но **бутылки не рисовались**. В логе консоли:

```text
render: cannot open cell sdmc:/3ds/fnvviewer/world-prop//props/0010A1F6.f3m
prop: no visual asset .../props/0010A1F6.f3m
render: texture missing: sdmc:/3ds/fnvviewer/world-proptextures/clutter/junk/ssbottle_d.t3x
```

Две path-ошибки, которые Azahar (Windows FS) прощает, а FAT на консоли — нет:

1. `world_dir()` отдаёт путь с trailing slash, `prop_render` строил
   `"%s/props/..."` → двойной слэш. Исправлено: `prop_render_init()` срезает
   trailing `/` и `\`.
2. `f3m_load_cell_file()` сохраняет asset root, а `load_texture()` клеит его с
   `"textures/..."` без разделителя. Для prop-ассета передаётся отдельный
   `tex_root` с trailing slash, а путь к `.f3m` остаётся без него.

После фикса: `render: texture textures/clutter/junk/ssbottle_d.t3x ...` и
`world: submit avg 37.0 draws` — prop-ассеты загружаются.

## 8. Что уже проверено в этой сессии

- `area.game` и `world` `.game` разобраны; IDs/позиции выше — из реальных
  файлов, не из документации.
- `physics_world_refresh_metrics()` действительно не вызывается: исправлено,
  чтобы лог перестал врать (`bodies 0`).
- `resolve_shot()` теперь передаёт точку попадания в impulse и пишет
  `physshot`/`physbody` при `physdebug.txt`.
- `physics_world_wake()` теперь поднимает и `ACTIVE`-но-спящее тело.
- Конвертер: `ACTI` больше не movable; `is_dynamic_form()` — единый предикат;
  `--dynamic-visuals` пишет `props/<base>.f3m` в body-local space и убирает
  static visual/collision duplicate (`convert_cell.py`, `convert_area.py`,
  `convert_world.py`, новый `prop_models.py`).
- Runtime: `prop_render.c/.h` + `f3m_load_model_file()`/`f3m_draw_model()`;
  world-режим получил `PhysicsWorld`, `world_physics_sync()`, импульс по
  попаданию, pickup удаляет тело.
- Runtime-проверка world-режима: `physics bodies 17`, `shot_hit target=body
  id=0x0010A202 physics=1`, позиция тела изменилась с `8452.6` до `8413.0`.
- Host-тесты: `test_physics` — **207 checks, 0 failed**; все 20 наборов —
  **0 failed**; Python `tools/assets` — **305 tests, OK**.
- 3DS-сборка проходит (`make`, boot audit OK). Финальный тестовый бинарник:
  SHA256 `3643A9EA3691B645D8A8ECCC15AC6829555117665E67B4A44599BD1B847290AE`.
- После замены corner-contact на центральный terrain-контакт бутылка
  `0x0010A203` стоит на `8381.1` (terrain `8366.3`) без oscillation; при
  `autoplay=prop` она движется только от попаданий, а не сама.
- «Поплавок» после центрального контакта: `penetration_slop` снижен с 0.5 до
  0.05, в `integrate()` добавлено angular damping 0.97/step — центральный
  контакт не имеет плеча, поэтому трение само не останавливало медленное
  вращение. Бутылка `0x0010A203` теперь засыпает на `8372.5` и не меняет
  позицию между кадрами.
- Вращение «как мяч»: scalar inertia заменена на диагональный tensor
  `I = m/3 * (a^2 + b^2)` в body-local осях. Для бутылки момент вокруг
  длинной оси примерно в 6.5 раза меньше, чем поперёк, поэтому она крутится
  вокруг своей оси и сопротивляется кувырку. Solver effective mass и friction
  используют тот же tensor.
- Импульс выстрела: `damage * 48` с потолком изменения скорости `260 u/s`.
  Плотность `MATERIAL_DEFAULT` снижена с 0.010 до 0.003: бутылка теперь
  весит ~6.15 вместо ~20.5 (бокс — сплошной объём, а бутылка полая). Лёгкая
  бутылка получает ~140 u/s, тяжёлый ящик (250) — ~3.5 u/s, mailbox (0.5) не
  улетает: срабатывает cap. Толчок телом работает как раньше.

## 9. Что не проверено

- Видео/кадр с экрана: RPC Azahar и Ctrl+P в этой сессии не сработали.
  Логическая цепочка (body hit → impulse → step → смена позиции → загрузка
  prop-ассета) подтверждена, визуальный gate формально открыт.
- Hardware/Azahar FPS после появления prop instances: не измерялось.
- Точная банка пользователя: нужна позиция/кадр или подтверждение, что это
  `SSBottle02`/`MailboxDestroyed01`.
- Mass/inertia, устойчивые стопки, CCD, ragdoll — не входили в этот слайс.

## 10. Ожидаемый следующий шаг

1. Снять видео/кадры на тестовом мире (bottle `0x0010A202`): до и после
   `autoplay=prop`.
2. Переконвертировать рабочий world/area с `--dynamic-visuals`.
3. Shape-accurate raycast и angular inertia (сейчас AABB + scalar inertia).
4. PH-4 ragdoll и PH-5 persistence/streaming parity.
