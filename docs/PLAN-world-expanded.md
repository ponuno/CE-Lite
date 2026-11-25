# Ночное задание агенту: расширенный оптимизированный мир с объектами и дверьми

Дата: 2026-11-14. Статус: **план исполнения другим агентом**.
При подготовке документа сборка/конвертация не запускается.

## 0. Результат к утру

Подготовить отдельную, воспроизводимую сборку более крупного игрового региона
вокруг Goodsprings: наружные ячейки, все поддерживаемые объекты, предметы, NPC,
коллизии, двери и все связанные помещения, включая внутренние цепочки переходов.
Оптимизация — через streaming/LOD/asset reuse и проверенные преобразования,
а не через молчаливое удаление домов, мебели, предметов или дверей.

Пользователь должен получить путь к готовому набору и совместимому бинарнику,
инструкцию запуска, карту охвата, известные ограничения и результаты проверки.
Если ночь закончилась раньше — resumable checkpoint и точный список остатка,
не ложное заявление «готово».

## 1. Объём по умолчанию — не ждать уточнений ночью

- Worldspace: `WastelandNV`, подтвердить его ID в выбранном master.
- Основной прямоугольник: **`gx=-22..-13`, `gy=-4..4` включительно**.
  Это 10×9 = 90 grid positions, а не обещание 90 существующих populated cells.
  По сравнению с историческим `-20,-2..-15,2` это втрое больше grid positions.
- До запуска определить фактический baseline по manifest текущей сборки. Если
  он уже крупнее этого прямоугольника, не выдавать уменьшение за расширение:
  сохранить baseline и добавить по одной внешней полосе, зафиксировать решение.
- Включить транзитивно достижимые interiors через teleport doors от наружных
  ячеек выбранного региона. Обойти подвалы, этажи, пещеры и промежуточные секции.
- Другие worldspaces и наружные destinations вне прямоугольника — boundary
  переходы, не основание бесконечно расширять весь Mojave. Отдельно перечислить.
- Spawn — действующая проверенная XTEL landing position у дома Дока Митчелла;
  использовать `--spawn-door GSDocMitchellHouse`, если этот ID подтверждён.
  Не ставить игрока в door mesh и не прижимать крыльцо к terrain вниз.
- Использовать установленную игру пользователя и текущий известный master.
  Если effective mod/plugin resolver не готов, честно собрать vanilla/master
  scope, не заявлять поддержку произвольного load order по file-layer VFS.

Не строить весь мир вместо указанного региона. Не увеличивать радиус resident
ячеек одновременно с увеличением размера дискового набора.

## 2. Безопасность и разделение параллельной работы

1. Прочитать актуальные `AGENTS.md`, `docs/HANDOFF.md`, `docs/PHYSICS.md`,
   `docs/RENDERING.md`, `docs/OPTIMIZATION-REPORT.md`, `docs/BUILD-AND-TEST.md`,
   `docs/PLAN-physics.md` и G5M/F3M/C3M/world-index контракты.
2. Снять `git status` и сохранить snapshot/hash используемых converter/runtime
   исходников. В дереве работают другие агенты: не reset/checkout/clean,
   не коммитить их работу как свою, не перезаписывать shared outputs.
3. Сначала реализовать только необходимые world-converter/validation изменения.
   Не переписывать физику и не менять одновременно solver с агентом физики.
   Зафиксировать совместимую версию форматов; при обнаружении конкурирующих
   изменений переснять snapshot и пересобрать затронутое, не смешивать версии.
4. Выбрать **новый отдельный каталог**, например
   `build/world-expanded-2026-11-14/`. Не писать в текущий deployed SD-набор,
   рабочий Goodsprings, Studio exports или оригинальную Game/Data.
5. Пользовательские saves, оригинальные ESM/BSA/NIF read-only. Не форматировать
   SD, не менять Luma/консоль, не переписывать бинарник на аппаратной SD.
6. Не запускать платные AI/API без ранее явно разрешённого бюджета. Ночная
   конвертация должна уметь завершиться deterministic без cloud provider.
7. Игровые данные не публиковать в Git/архивы для общего распространения.
   Локальный deployment bundle для владельца игры допустим, с manifest.

## 3. W0 — preflight и инвентаризация

- Найти game root/toolchain/предыдущий world по существующим manifests и docs;
  проверить реальные пути и свободное место на output/cache/deployment volumes.
- Записать ESM/BSA signatures и winning file sources; не основывать resume
  только на возрасте файлов. Согласовать единый snapshot зависимостей.
- Проверить необходимый Python, texture tools, memory/disk и CPU budget.
  Не запускать бесконтрольно десятки процессов с отдельным полным ESM index.
- Сделать dry-run региона и **отдельный рекурсивный inventory** refs/interiors/
  doors/actors/items/containers/textures/collision families до большой конвертации.
- Составить manifest IDs: наружные cells, interiors, references и directed door
  edges; записать supported/excluded/unsupported и причину.
- Оценить размер/время на нескольких representative cells: город, пустыня,
  плотный интерьер. Оставить запас диска для temporary assets и финализации.
- Если исходники/зависимости недоступны, не угадывать и не заменять их fixtures:
  записать blocker и выполнить доступные validation/code tasks.

**Gate:** понятны scope, master/world IDs, ожидаемые counts, paths, объём
работы и единая конфигурация. Preflight не должен занимать всю ночь.

## 4. W1 — полнота объектов: убрать скрытые отсечения

Проверить семантику опций в актуальном converter. На момент подготовки
`convert_world.py` по умолчанию имеет `max-model-triangles=40000` и
`max-cell-triangles=20000`; они **отбрасывают refs**, а не оптимизируют их.

Для full-detail слоя:

- `max-cells=0`, `max-refs=0`, `max-model-triangles=0`, `max-cell-triangles=0`
  после подтверждения, что ноль действительно отключает лимит.
- Не задавать узкий signatures whitelist; не включать no-items/no-npcs/
  no-characters/no-dynamic/no-collision/no-doors/no-interiors/no-land/no-water.
- Не убирать transparent/unlit meshes целиком. Известные renderer ограничения
  явно вынести в report; не скрывать вырезанную геометрию под «оптимизацией».
- Разделять static refs, dynamic visual instances, NPC/characters, markers,
  authored disabled/deleted и quest/script-dependent объекты. «Все» не означает
  включить удалённый или условно отключённый контент вопреки исходным данным.
- Каждый eligible reference имеет representation или явный unsupported/error
  record. Считать не только triangles/files, но и покрытие по reference IDs.
- Persistent refs распределять по owning worldspace и фактическому grid.
  Не терять актёров/двери в pseudo-cell 0,0; не дублировать их на каждой ячейке.
- Static visual/collision дубли dynamic props исключать; один reference не должен
  одновременно быть baked static и двигаться как отдельный экземпляр.
- Подключить проверенный `--dynamic-visuals`, если текущий runtime совместим.
  Если эта часть у агента физики ещё нестабильна, сохранить все refs и записать
  режим/fallback, не переделывать его backend ночью и не объявлять physical parity.
- Character mode по умолчанию preserve. Не вводить experimental clustering
  ради достижения ночного срока; модели существ/людей и texture links проверить.
- Missing model/texture/collision — конкретные IDs/paths/причины. Сборка с missing
  gameplay-critical объектами остаётся incomplete, даже если файл world.idx создан.

Пример начальной команды, **только после W0/W2 и проверки текущих флагов**:

```powershell
py -3.13 -B tools/assets/convert_world.py `
  --game "<проверенный game root>" `
  --world WastelandNV --region=-22,-4,-13,4 `
  --out "<новый отдельный output>" `
  --max-cells 0 --max-refs 0 `
  --max-model-triangles 0 --max-cell-triangles 0 `
  --max-texture 128 --max-normal 32 `
  --interior-max-texture 128 --interior-max-normal 64 `
  --mesh-bin 2048 --cell-reports `
  --character-mode preserve --dynamic-visuals `
  --spawn-door GSDocMitchellHouse
```

Это стартовый quality profile, не доказанно оптимальный preset. Уточнить по
representative cells и runtime limits; финальные параметры сохранить в manifest.
Не добавлять `--rebuild` к каждому resume. Не запускать этот шаблон с placeholders.

## 5. W2 — рекурсивные помещения и корректные двери

Сначала исправить/проверить сбор графа. На момент подготовки
`collect_interiors()` ищет прямые назначения и фильтрует refs по XY grid без
полноценной привязки к source world/cell — координаты интерьеров не означают
их нахождение на наружной карте.

- BFS/DFS по stable cell/reference IDs, visited set, owning source cell/world;
  teleport destination разрешать по реальному XTEL target reference.
- Стартовые nodes — выбранные exterior cells, включая принадлежащие им
  persistent door refs. Затем все interior→interior edges до замыкания графа.
- Не заходить в каждый interior с похожими XY и не ограничиваться первым этажом.
  Cycles/shared destinations дедуплицировать, recursion не должна быть бесконечной.
- Единый reachable manifest использовать для conversion, NPC/character assets,
  item catalog, textures, colliders, cache и validation. Не вызывать старый
  direct-only `collect_interiors()` отдельно для characters и терять basement NPC.
- Для каждого перехода: source ref/cell, target ref/cell/world, landing XYZ/yaw,
  lock/disabled/условия где поддержаны, destination files и validation status.
- Сохранять directed semantics: не придумывать обратный выход, если его нет;
  ожидаемые пары проверить отдельно. Locks не открывать автоматически.
- Дверь без XTEL может быть обычной/неподдерживаемой дверью, а не broken link;
  классифицировать, не подделывать teleport. Moving door mechanics не обещать.
- Boundary destinations наружу из scope или в другой worldspace записать явно.
  Не допускать перехода в отсутствующий файл/пустоту: понятное безопасное
  runtime-поведение с причиной. Не скрывать boundary как рабочую дверь.
- Если transit interior ведёт обратно на улицу вне scope, зафиксировать ограничение;
  не разрастать регион автоматически на весь connected exterior world.
- Проверить отсутствие landing внутри стен/под полом, правильный yaw и поддержку
  stacked floors. Не исправлять все Z одним terrain snap.
- Сделать `doors-report.json`/`interiors-report.json` и тестовые fixtures:
  A→B→C, цикл, shared room, persistent door, same XY/different world, bad target,
  boundary exit и обратный переход. Все внутренние supported edges разрешены.

**Gate:** все включённые помещения построены и все in-scope supported teleport
destinations существуют. Число файлов не заменяет проверку графа.

## 6. W3 — оптимизация без потери ближнего мира

- Разделить **размер набора на диске** и **resident working set**. Расширение
  региона не требует держать все 90 ячеек, все interiors и NPC одновременно.
- Использовать full/near LOD/far/horizon tiers; полноценные refs/collision/items
  доступны при приближении. Пропуск мелочи допустим в distant representation,
  но не означает удаления из full-detail слоя и manifests.
- Переиспользовать meshes/textures/materials/character/prop assets по dependency
  hash с учётом variant/material/scale semantics; не дублировать всё на ячейку.
- Spatial batches разумного размера, frustum/distance culling и существующий
  state cache. Не делать один AABB на весь город и не взрывать draw count.
- Author LOD предпочитать, где он есть. QEM/texture reduction только через
  проверенный backend с before/after validation, не общей слепой decimate всех
  вывесок, листвы, персонажей и мелких деталей. Full source variant сохранить.
- Ground seam/road depth/alpha issues отслеживать; не чинить регион глобальным
  Z-offset всех объектов или вырезанием прозрачных материалов.
- Horizon/LOD должен закрывать ещё не загруженные ячейки без дыр, но collision
  игрока не заменять distant визуальной геометрией.
- Interiors грузить по требованию. При переходе освобождать/retire GPU resources
  только после безопасной синхронизации, не удерживать одновременно весь exterior
  working set и тяжёлый interior. Не менять global emulator settings ради FPS.
- Bounds существующих WORLD_MAX_RESIDENT/WORLD_MAX_LOD и cell mesh/texture/actor/
  item/body limits проверить. Не просто увеличивать compile-time arrays вслепую.
  Если cell не помещается — split/instancing/paging и прозрачная degradation,
  не молчаливое обрезание index/refs.
- Runtime retain collision/physics state на границах и doors, сохранять moved/
  picked/dead/looted state. Не активировать физику всего региона одновременно.
- Предусмотреть safety boundary видимого мира: не создавать проходимый обрыв
  из-за finite dataset; показать map coverage и out-of-scope ограничения.

**Gate:** на representative dense cell и interior нет превышения форматов/
runtime capacity, исчезнувших обязательных refs и memory exhaustion.

## 7. W4 — устойчивый ночной конвейер

- По умолчанию окно работы до 8 часов; последние 30–60 минут резервировать под
  validation/report. Не жертвовать публикацией checkpoint ради ещё одной ячейки.
  Это бюджет, не обещание закончить весь набор за ночь.
- До массового запуска добиться работающего перезапуска после прерывания.
  Cache/journal писать **атомарно после каждой завершённой ячейки/помещения**.
  В просмотренной версии основной cache сохраняется поздно, после ряда стадий;
  комментарий о crash safety сам по себе не является доказательством.
- Отдельные states planned/running/validated/failed; `.tmp` не публикуется как
  готовый asset. Журнал должен пережить crash и восстановить pending units.
- Cache identity включает source dependencies, tool/format версии и **все**
  значимые flags: region/scope, dynamic visuals/collision/doors/NPC/items,
  character mode, texture/LOD/geometry parameters. Прежняя signature неполна;
  existence + size/mtime недостаточны для принятия старого результата.
- Resume проверяет integrity завершённых files и пересобирает только invalid
  dependencies. Shared texture/asset cache не повреждается parallel writers.
- Выбрать ограниченную concurrency по measured RAM/I/O; по умолчанию serial
  cells с cache reuse безопаснее множества полных converters на один output.
- Одна плохая модель: bounded retry, записать failure, продолжить независимые
  units. Missing/failed сохраняются, не объявлять весь регион verified.
- Monitor progress/heartbeat, disk reserve, elapsed time, failures. Записывать
  читаемый `STATUS.md` плюс machine-readable journal с последней готовой unit.
- Не poll/sleep бесконечно вместо работы; зависшую собственную task ограничить
  timeout, сохранить diagnostics и продолжить по recovery policy. Чужие процессы
  и emulator sessions не завершать.
- World index/catalog/manifest финализировать после проверки dependencies,
  атомарно. Partial index допустим только с явным incomplete flag и списком дыр,
  не в качестве «готового мира».

Порядок: preflight → fixes/tests → representative cells → full exterior →
recursive interiors → shared catalogs/characters/props → LOD → integrity →
runtime smoke → packaged local deliverable → отчёт.

Если время заканчивается, не уменьшать scope и не включать missing-object caps
молча. Сохранить результат и точную resume-команду; необязательные A/B варианты
отложить прежде чем урезать основной контент.

## 8. W5 — приёмка данных и runtime

### Статическая проверка всего набора

- Независимо открыть F3M/G5M/C3M/indices; проверить counts, offsets, versions,
  finite bounds/transforms, texture links, prop/character IDs и file hashes.
- Сверить reference inventory → output representations; отдельно missing,
  intentionally disabled/markers, unsupported, filtered, overflow и errors.
  Не допускается silently skipped по refs/model/cell budget в full слой.
- Проверить все doors graph edges; safe landing/boundary statuses; coverage
  items/containers/NPC inventories у exterior и всех reachable interiors.
- Validate terrain seams/LOD coverage, collision residency и dynamic duplicates.
- Выполнить релевантные converter/assets/character/world/streaming/physics tests.
  Не переносить старые числа tests в отчёт без нового запуска.

### Runtime smoke совместимого бинарника

- Собрать из зафиксированных исходников. Убедиться, что Makefile использует
  нужную platform/src копию: известна gitignored build-копия внутри fnvload.
  Build failure не должен приводить к запуску вчерашнего 3dsx.
- Из отдельного emulator SD sandbox запустить **playable world path**, не только
  free-fly/area. Отдельно перечислить missing gameplay parity текущего runtime.
- Маршрут: spawn → центр → как минимум два направления расширения → границы
  ячеек → несколько interiors → interior→interior → обратный выход → save/load.
- Проверить collisions, doors, NPC, loot/objects, dynamic visual связи в пределах
  реализованной физики. Не объявлять отсутствующий ragdoll рабочим.
- Автоматический graph check охватывает все двери, runtime traversal — по
  возможности все unique destinations. Непосещённые помещения назвать явно.
- Бюджет маршрута не менее 1800 кадров для сравнимых A/B и отдельный длительный
  проход, желательно 30 минут со сменой помещений/ячеек и повторным возвращением.
- Записать average/p95/p99/worst frame time, loading hitches, resident counts,
  draw/triangles, CPU stage timings, GPU timer limitations, RAM/linear/VRAM,
  peak/steady trends и dropped/overflow counts.
- New 3DS 30 FPS — целевой ориентир, не доказанный факт. Никаких абсолютных
  обещаний по Azahar FPS; фиксировать JIT/shader/backend/resolution/CPU settings
  и не сравнивать их с несопоставимым software-renderer baseline.
- Если аппаратная консоль недоступна/пользователь спит, не трогать SD автоматически;
  приготовить hardware checklist и отметить hardware acceptance pending.

**Полнота данных**, **runtime совместимость**, **проверка дверей**, **производительность**
и **проверка на железе** — отдельные статусы. Один успешный скриншот не закрывает их.

## 9. Что оставить пользователю утром

В новом output/audit-каталоге:

```text
README-RUN-RU.md             как запустить, где spawn, выбранный режим
STATUS.md                   done/partial/blocked, что осталось
BUILD-MANIFEST.json         inputs/tools/flags/versions/hashes
coverage-report.json        cells/refs/objects и причины отсутствия
doors-report.json           edges, interiors, boundary, missing targets
VALIDATION.md               tests и runtime evidence по отдельным gates
PERFORMANCE.md              сценарии/settings/замеры/ограничения
RESUME.md                   точная команда, checkpoint, pending units
world/                      финальный либо явно marked partial набор
runtime/                    совместимый 3dsx + build ID/hash, если собран
```

Структуру можно согласовать с существующими conventions; важно наличие содержания.
Старый работающий набор остаётся нетронутым. Локальный deployment layout должен
быть описан точно: что копировать, куда, что **не заменять**, нужен ли новый
runtime/формат и как вернуться к старому набору. Не выдавать один world.idx за
полный переносимый набор: включить все referenced assets и зависимости.

Финальный ответ агента:

1. Реальные границы, сколько наружных/внутренних ячеек и объектов построено.
2. Сколько переходов проверено статически/в runtime; какие boundary и blockers.
3. Путь к результату и проверенному бинарнику, размер, время, hashes.
4. Что оптимизировано и какие визуальные/функциональные ограничения остались.
5. Tests, emulator и hardware результаты отдельно; готово ли к игре или только
   к следующему smoke. При partial — что уже можно осмотреть и как продолжить.

**Нельзя закрывать задание формулировкой «всё готово», если есть скрытые отсечения
объектов, отсутствующие in-scope interiors/door targets или непроверенный формат.**
