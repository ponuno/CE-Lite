# Задание агенту: исправить аппаратные краши, состав мира и производительность

Дата: 2026-11-14. Статус: **план исполнения**, код при подготовке не изменяется.

## 0. Цель и границы

Исправить расширенный мир после пользовательского запуска на New 3DS:

- краши при перемещении/стриминге;
- неверный состав или положение объектов;
- тяжёлые LOD и плохую производительность безотносительно наличия NPC;
- длинные блокировки загрузки.

**NPC не являются задачей этого плана:** пользователь сообщил, что они вернулись.
Не возвращаться к их прежнему отсутствию и не отключать их ради хорошего FPS.
Сохранить актуальную рабочую реализацию и проверять её только на регрессии.

Заморозить увеличение региона и новые gameplay features до приёмки исправлений.
Сохранить все поддерживаемые игровые объекты в full-detail слое. Удаление
растительности, мебели, дверей или коллизий — не способ закрыть performance gate.

### Уточнение пользователя: crash воспроизводится в Azahar

Пользователь подтвердил: Azahar падает в тех же местах. Поэтому основной
crash-repro и цикл исправления выполнять **сначала в Azahar**, не требуя
многократных аппаратных запусков. Это не только smoke: воспроизводимый сбой
можно использовать как основной regression-сценарий HF-1/HF-5.

- Зафиксировать точные build/data hashes, spawn, направление/маршрут и последнее
  успешное действие; включить в тест границы, где наблюдался исходный crash.
- Сохранить Azahar log и состояние диагностических переключателей. Если доступен
  GDB stub, остановиться на исключении и получить PC/registers/stack по matching
  ELF; проверить поддержку используемой версии, не угадывать настройки.
- Проверить, совпадает ли класс сбоя с аппаратным: invalid free/heap corruption,
  адрес/место обнаружения и последовательность загрузок. «То же место на карте»
  не доказывает идентичную первичную причину.
- После исправления повторить исходный маршрут многократно и добавить его в
  автоматизированный regression; затем расширять stress/soak.
- Не менять графический backend/JIT/CPU speed между A/B без отдельной отметки.
  NPC оставить включёнными в актуальной рабочей конфигурации.
- После устойчивого emulator-pass провести короткое подтверждение на New 3DS.
  Абсолютные FPS, SD latency и hardware-only GPU lifetime всё равно проверяются
  на консоли. Не выдавать устранение crash в Azahar за аппаратную приёмку скорости.

## 1. Подтверждённые исходные данные

Аппаратный лог пользователя: `H:\3ds\fnv\fnvplat.log`.
Дамп: `H:\luma\dumps\arm11\crash_dump_00000040.dmp`.
Исследованный build: `2026-11-13T22:37:27Z-6aa5808aff32`.
Набор: `build/world-expanded-2026-11-14/world`, 90 наружных ячеек, 12 интерьеров.

### Краш

- PC `0x009EAA2C`, инструкция `str r0, [r3, #12]`.
- `r3=0x0000FFAD`, адрес записи `0x0000FFB9`; dump FAR также `0x0000FFB9`.
- 96 байт code dump **точно совпали** с text сохранённого
  `build/world-expanded-2026-11-14/runtime/fnvload.3dsx`.
- Текущий на момент проверки `platform/fnvload/fnvload.elf` имел другой build:
  `2026-11-13T23:40:25Z-faef5b76bdb8`. Прямой addr2line по нему ошибочен.
- Сопоставление идентичной последовательности инструкций с более новым ELF
  определило функцию как `_free_r`; в stack candidates есть `_memalign_r`.
  Это **не полноценный восстановленный backtrace** и не доказательство, что
  ошибка находится в libc. Повреждение могло произойти значительно раньше.

### Загрузка и контент

- Чтение cell files: 220–434 мс, отдельные slow mesh: около 70–95 мс,
  collision read: 143–160 мс. `WORLD_LOAD_BUDGET_US` в просмотренном коде — 4000.
- `os_log_write()` в используемой build-копии пишет/flush-ит файл на каждое
  сообщение. Вклад этого I/O ещё не измерен отдельно.
- Полная `-18_0.f3m`: 101 460 tris; соседняя `-18_-1.lod.f3m`: **109 578 tris**.
- В `-18_-1.lod.f3m` mesh 59, `textures/landscape/plants/maize_d.t3x`:
  **47 736 tris, 40 647 vertices**, alpha около 0,99, transparent.
- В исходном master для выбранного региона найдены 37 initially-disabled refs,
  из них 12 non-actor refs с model (включая marker-модели). В основном пути
  `convert_cell()` фильтра initially-disabled нет; это не означает, что все
  12 имеют видимую геометрию или объясняют все пользовательские жалобы.
- `_handle_ref()` в просмотренном `esm.py` не сохраняет XESP enable-parent.
- Аппаратный `fnvplat.log` заканчивается загрузкой стартового окружения, не
  содержит игрового perf-summary и сам по себе не подтверждает маршрут краша.
  Доступ к соседнему `events.log` при проверке получить не удалось. Запросить
  его у пользователя, не обходить отказ доступа другим способом.

Эти наблюдения перепроверить на актуальном дереве: параллельно работали другие
агенты. Не выдавать старый build и более новый runtime за одну конфигурацию.

## 2. HF-0 — зафиксировать воспроизводимую базу

1. Прочитать актуальные `AGENTS.md`, HANDOFF, PHYSICS, RENDERING, форматные
   контракты и `build/world-expanded-2026-11-14/{STATUS,VALIDATION,PERFORMANCE}.md`.
2. Проверить `git status`; сохранить чужие physics/NPC/Studio изменения. Не делать
   reset/checkout/clean, не заменять файлы целиком старой версией.
3. Сохранить собственную копию dump/logs/binary/data manifests и hashes в новом
   audit-каталоге. Даты SD/консоли могут быть неверными — опираться на IDs/hash.
4. Зафиксировать текущую сборку с уже вернувшимися NPC, проверить совместимость
   runtime/formats/assets. Записать точный режим (playable world, не free-fly).
5. Для **каждой** новой сборки сохранять парные ELF/map/3dsx, build ID, исходный
   snapshot и настройки. Проверить фактически используемую gitignored
   `platform/fnvload/platform/src/` копию при сборке.
6. Сделать контрольный маршрут с fixed spawn/camera/scene и согласованными
   counters. Если старый build опасен, один crash-repro в sandbox достаточен;
   не заставлять пользователя многократно рисковать saves.
7. Только отдельные output и emulator SD sandbox. Не менять аппаратную SD,
   пользовательские saves и Luma settings без разрешения. Никаких платных API.

**Gate:** любой лог/кадр/dump однозначно относится к binary+data+settings.

## 3. HF-1 — найти первичное повреждение памяти (P0)

Не начинать с «увеличить heap», «убрать free» или подавления исключения.
Непроверенный null-check в libc не устраняет heap corruption.

### Что проверить

- Владение allocations: `malloc/free`, `linearAlloc/linearFree`, VRAM, Tex3DS
  resources, fmemopen buffers. Недопустимы смешанные allocator pairs и double free.
- Start/step/finish/abort/failure пути incremental loader; `s_load_dst/file/buffer`,
  повторный abort, reuse slots, failed loads, evict во время loading.
- Prefetch worker: buffer ownership, cancellation/take, publication ordering,
  shared handles и allocator thread safety. Не объявлять race доказанной без repro.
- Texture cache refcounts, slot reuse, deferred frees и реальные GPU fences.
  Удалённый cell не должен освобождать данные, которые ещё читает GPU.
- Mesh/index/vertex counts, byte size arithmetic/overflow, alignment, bounds
  всех write/convert/postprocess loops; giant maize mesh — отдельный test asset.
- Command buffer limits, static scratch buffers и lifetime указателей на scene
  после unload. Нехватка места должна давать отказ, не запись мимо буфера.
- Main/worker stack size/high-water: крупные локальные F3mCell/arrays, depth
  вложенных вызовов. Stack overflow может проявиться позже как heap failure.

### Как локализовать

- Debug allocation ledger с allocator kind, size, owner/generation и canaries;
  проверки до/после read/decode/upload/unload. Не вставлять слепо обёртки,
  нарушающие alignment, DMA/cache contracts или layout чужой библиотеки.
- CPU parsing/conversion/lifetime tests собрать с ASan/UBSan на host, где возможно.
  Sanitizer host-pass не заменяет target GPU/allocator проверки.
- Target diagnostics bounded: event ring в RAM с stage/IDs и аварийным dump,
  а не flush тысячи строк на SD в каждой allocation.
- Fault injection: отказ malloc/linear allocation, truncated asset, cache full,
  abort при загрузке, многократный unload. Старые pointers не используются,
  failed slot не публикуется как loaded.
- Узкие A/B switches (prefetch/deferred unload/материал) — для поиска, не финальный
  фикс отключением всех ячеек или отказом от освобождения памяти.

**Gate:** установлена первичная ошибка с минимальным воспроизведением и regression
test; исправленный build выдерживает повторные загрузки/выгрузки. Если ошибка
не найдена, так и написать: причина ещё не установлена, не объявлять P0 закрытым.

## 4. HF-2 — корректный состав и положение объектов (P1)

Разделить три класса: лишние/неактивные refs, неверные transforms, ошибки
отображения/lifetime. Не передвигать предметы вручную, чтобы совпал один кадр.

- Запросить у пользователя 2–3 кадра/позиции очевидных неверных объектов.
  По прицелу/debug ID определить reference/base/model, owner world/cell,
  оригинальные position/rotation/scale и получившуюся visual instance matrix.
- Сравнить с исходными данными и, если доступно, контрольным видом оригинальной
  игры в сопоставимом состоянии. Один geometric AABB не доказывает правильность.
- Разбирать initially-disabled/deleted, enable-parent (включая opposite-state),
  runtime overrides и persistent ownership. Добавить явный initial-world-state
  resolver с bounded/cycle-safe evaluation; unresolved scripted state — report,
  не безусловное включение всех объектов и не выдуманное gameplay состояние.
- Initially-disabled refs могут легально включаться игрой: нельзя просто удалить
  их навсегда. Хранить logical identity/state и явную policy для поддерживаемого
  начального состояния. Coverage считает eligible **active** refs отдельно от
  сохранённых inactive records.
- Проверить reference/local/root transforms, handedness/Euler order, scale,
  SCOL/compound children и body COM-to-visual offset. Не применять reference
  translation дважды и не терять local transform части модели.
- Проверить worldspace/cell assignment, persistent pseudo-cell, отрицательную
  сетку, instancing и отсутствие static/dynamic duplicates.
- Отдельный пользовательский симптом: точность размещения ухудшается по мере
  удаления от spawn. Проверить **history-dependent LOD residency**, а не сразу
  списывать это на float precision. В просмотренном `world_update()` upgrade
  LOD→full делается через unload/reload, но условие unload исключает `is_eye_cell`;
  затем `find_slot()` не позволяет поставить уже существующую ячейку на новую
  загрузку. Если игрок успел войти в LOD-ячейку до upgrade, она может остаться
  упрощённой непосредственно под ним. Подтвердить runtime repro; исправить через
  безопасную замену/staged upgrade, не выгружать пол и collision из-под игрока.
- A/B для одного target cell: прямой spawn в нём против пешего прихода от Дока,
  одинаковые camera/save/settings и время завершения загрузки. Логировать
  actual eye cell, stream center/target, tier/file/generation, queued upgrades,
  collision owner и LOD terrain. Вблизи игрока не должен оставаться distant tier.
  Сравнить transforms и кадры после прогрева. Идентичная точка не должна
  выглядеть иначе только из-за маршрута прихода.
- Resolver должен согласованно управлять visuals, collision, doors, pickups;
  невидимый объект не должен оставлять стенку, disabled door не становится
  безусловным переходом. NPC state не менять без согласования с текущим агентом.
- Новый reference-level report: source state, resolved state/reason, representation,
  transform, unsupported conditions. Не выдавать арифметический `refs_used`
  за доказательство воспроизведения оригинального мира.

**Gate:** объяснены конкретные пользовательские примеры; есть fixtures на flags/
parent chains/transforms и контрольные before/after кадры. Поддерживаемые active
refs сохранены; unsupported state semantics перечислены отдельно.

## 5. HF-3 — действительно дешёвые LOD и прозрачность (P1)

- Пакетно измерить full/near/far по каждой ячейке: bytes, verts/tris, materials,
  draw count, alpha-tested/blended areas, largest mesh и projected bounds.
- Отметить LOD, сравнимые с full или тяжелее него. Соседняя кукуруза — первый
  контрольный случай, но оптимизация должна масштабироваться на весь набор.
- Для растительности выбрать проверенную strategy: authored LOD, low-poly
  cluster/impostor, distance fade/coverage-aware culling. Full-detail экземпляр
  у игрока сохраняется. Не вырезать целый crop plot из ближнего мира.
- Ограничить giant material batches пространственно и по размеру, сохранив
  разумные draw calls. Один непрозрачный для culling batch из десятков тысяч
  triangles не принимается как оптимальный только из-за малого draw count.
- Проверить alpha-test vs genuine blending по исходному материалу и формату:
  alpha 0,99 сама по себе не оправдывает перевод **всех** материалов в opaque.
  Alpha-test vegetation, настоящая прозрачность и additive effects различаются.
- Для выбранных replacements измерить силуэт, плотность/читабельность, переходы,
  temporal shimmer, overdraw и стоимость shaders/texture sampling.
- Normal/detail maps включать по measured quality/cost tier. Выключение normal
  maps допускается как отдельный A/B или согласованный quality profile, не как
  молчаливое удаление материала. Исправить лишнюю загрузку unused maps, если есть.
- По fixed-camera target A/B сравнить full scene и варианты без изменения
  числа gameplay refs. Размер дискового региона не равен видимому workload.

**Gate:** maize case и другие тяжёлые LOD заметно дешевле по реальным замерам;
нет потери ближних объектов/плотности мира и очевидных переходных артефактов.

## 6. HF-4 — стриминг без длинных main-thread операций (P1)

`4 мс budget` не считать выполненным, если внутри одной step идут сотни мс I/O.

- Разделить read, parse/decode, CPU postprocess, upload, texture import, collision
  parse и publish. Измерить каждую стадию; переместить допустимые CPU/I/O tasks
  в ограниченный worker, GPU calls оставить в требуемом потоке.
- File read/preload не должен блокировать игровой кадр на целую ячейку.
  Использовать existing prefetch с ownership fix из HF-1; крупные CPU/upload
  работы разбить на bounded chunks, где API это допускает.
- Одна texture import/collision read не обходит budget. При неделимой операции
  заранее готовить ресурс, либо показывать явный безопасный transition/loading
  screen, не выдавая её за seamless streaming.
- Texture pack уже найден в логе; не объявлять «добавить пак» универсальным
  решением. Проверить hits/fallback reads, seeks, transfer/import и расходы log I/O.
- В обычном режиме buffer/rate-limit logs; flush по событиям/интервалам и при
  завершении. Critical diagnostics сохранить отдельным bounded механизмом.
  Не скрывать errors ради FPS и не измерять тихий build против шумного без оговорки.
- Memory admission учитывает GPU working set + transient source buffers +
  postprocess/upload + deferred retire + collision + textures и fragmentation,
  а не только сумму файлов в окне. Проверять largest contiguous allocation.
- Priorities: текущая/следующая playable cell и её collision, затем near/far.
  Cancel obsolete jobs безопасно; не thrash full↔LOD на каждом шаге у границы.
- При входе в interior безопасно retire exterior; при выходе не отдавать
  управление до доступности ground/collision. Прошлые pointers не переживают
  смену scene без ownership/generation проверки.

**Gate:** steady streaming stages укладываются в закреплённый бюджет либо
имеют явно показанные transition states; сравнимые аппаратные hitch metrics
улучшились. Запись `streaming stalls=0` не отменяет measured 160 мс pause.

## 7. HF-5 — край региона и обработка отказов (P0/P1)

- Разделить границу **ячейки** и край **всего набора**. Проверить четыре стороны,
  углы, диагональные маршруты, движение назад и многократное пересечение.
- Missing index cell/LOD/file, OOM и failed load не должны оставлять половину
  initialized slot, dangling collision source или приводить к crash.
- Для dataset boundary обеспечить согласованную safe-stop/coverage policy:
  предупреждение и остановка у безопасной границы, а не падение в пустоту.
  Не добавлять невидимые стены посреди доступной дороги без понятной причины.
- На неуспевшей загрузиться соседней collision cell замедлить/приостановить
  переход безопасно; не допускать движение по отсутствующему ground.
- Door destination errors и возвращение из interior обработать отдельно.
  Ошибка не уничтожает текущее состояние и не телепортирует в пустой scene.
- Проверить cleanup/state restoration после failed transitions, включая physics
  и source pointers. NPC не удалять как «решение» проблем границы.

**Gate:** край/отсутствующий ресурс приводят к предсказуемому сообщению/остановке,
не abort; обычные границы поддерживаемых ячеек проходимы без потери объектов.

## 8. Проверки и критерии аппаратной приёмки

### Автоматические

- Существующие assets/converter/physics/save/character/world tests + новые cases
  HF-1..HF-5. Прогон из актуальных исходников, не прошлых EXE.
- Host sanitizer cases, malformed files, fault injection, repeated lifetime.
- Реальный reimport/hashes generated assets, dependency/state/door validation.

### Консоль (с согласия пользователя)

Одинаковые build/data/settings/маршруты для A/B. Эмулятор — предварительный smoke,
не доказательство аппаратных FPS. Обязательные сценарии:

1. Still/pan у дома Дока и maize field: initial load отдельно от steady state.
2. Ходьба через плотные cells с активными текущими NPC, collisions и physics.
3. Как минимум 100 cell boundary crossings в сумме и 20 входов/выходов interiors,
   включая повторное возвращение; затем углы/границы dataset.
4. 30 минут непрерывного маршрута без resets, leaks и необъяснённых hangs.
   Если автоматизация невозможна, подготовить checklist и назвать gate pending.
5. Save/load на границе и после интерьера, если текущий runtime это поддерживает;
   отсутствие поддержки — gap, не выдуманный passed.

Метрики: frame time avg/p95/p99/max, CPU stage times, GPU timing availability,
I/O/logging cost, resident/active counts, tris/draws, full/LOD transitions,
allocation high-water/largest block, deferred queues и ошибки/overflows.
Не обрезать worst до 250 мс и не усреднять FPS окон как замену total-time FPS.

Цель — 30 FPS в согласованном quality profile (33,3 мс на полный кадр).
До замеров это target, не гарантия. Указать реальные достигнутые показатели;
если не достигнуто — bottleneck и измеренные компромиссы, без удаления full refs.

## 9. Порядок работы и что передать

**HF-0 → HF-1 → HF-5 crash safety → HF-2 → HF-3/HF-4 → полный regression/target A/B.**
HF-3/4 отдельно профилировать и не смешивать десяток fixes в один непроверяемый
patch. Не откладывать memory corruption до конца ради красивого среднего FPS.

Для каждого этапа: checkpoint, tests, fixed build ID, source/data hashes,
результат и оставшиеся blockers. Никакого clean-up чужой работы.

В новом audit-каталоге оставить:

- `CRASH.md`: точное сопоставление dump↔binary, первичная причина, repro/fix/test;
- `WORLD-CORRECTNESS.md`: конкретные references, state policy и снимки;
- `PERFORMANCE.md`: аппаратные before/after и разделённые загрузочные/игровые времена;
- `VALIDATION.md`: отдельные host/emulator/hardware gates;
- парные ELF/map/3dsx, manifests и инструкции безопасного локального deployment;
- resume/checkpoint и список unfinished, если работа прервалась.

Обновить HANDOFF/RENDERING и относящиеся к исправлениям документы. В финальном
ответе назвать **исправленное, измеренное и непроверенное** отдельно. NPC должны
остаться в актуальном рабочем состоянии; их реализация вне этой задачи.
