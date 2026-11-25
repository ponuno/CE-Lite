# Задание агенту: пересобрать расширенный мир с правильной расстановкой

Дата: 2026-11-14. Статус: **план реализации и последующей пересборки**.
Во время подготовки документа конвертация не запускается.

## 0. Задача

Пересобрать существующий расширенный Goodsprings, сохранив расположение и
поддерживаемое начальное состояние мира из оригинальных данных. Не расставлять
предметы вручную и не маскировать ошибки уменьшением числа объектов.

Регион не расширять дальше: сохранить текущие границы `gx=-22..-13`,
`gy=-4..4`, worldspace `WastelandNV`, все включённые связанные помещения.
Проверить фактический scope по последнему manifest, не использовать старую
сборку как источник правильной геометрии или состояния.

**Главный порядок:** диагностика → исправление импорта → маленький проверенный
участок → исправление LOD/streaming parity → массовая пересборка → приёмка.
Запуск прежнего конвертера заново сам по себе проблему не решает.

NPC пользователь уже видит. Не реализовывать их заново, не откатывать текущие
physics/NPC изменения и не отключать NPC ради screenshots или FPS.

Связанные задачи:

- `docs/PLAN-world-hardware-fixes.md` — heap corruption, безопасность стриминга,
  аппаратная производительность;
- `docs/PLAN-world-expanded.md` — полнота региона и графа дверей;
- `docs/PLAN-physics.md` — dynamic props и физические формы.

Пересборка ассетов не считается исправлением memory corruption в runtime.
Игровой запуск финального набора требует проверенного совместимого бинарника.

## 1. Безопасная рабочая точка

1. Прочитать актуальные AGENTS/HANDOFF/форматы и отчёты других агентов.
2. Снять `git status`, зафиксировать используемые исходники/версии toolchain и
   runtime. Не reset/checkout/clean и не подменять чужую build-копию.
3. Проверить game root и master/plugin scope. По умолчанию тот же vanilla
   `FalloutNV.esm`; file-layer VFS не объявлять effective plugin resolver.
4. Взять **новый** каталог, например `build/world-corrected-2026-11-14/` с
   отдельными `pilot/`, `world/`, `audit/`, `runtime/` и журналом.
5. Исходные ESM/BSA/NIF, текущий world-expanded, пользовательские saves и SD
   не менять. Не развёртывать новый набор на консоль без согласия пользователя.
6. Настроить resumable units и atomic checkpoints. В финале сохранять бинарник
   вместе с matching ELF/map, build ID и data manifest, а не один 3dsx.
7. Не обращаться к платным AI/API и не отправлять игровые ассеты в облако без
   разрешения. Эта задача должна решаться детерминированным импортом и тестами.

## 2. RC-0 — определить, что именно означает «как в оригинале»

Исходные references дают authored placement, но конечный вид зависит также от
enable parents, deleted/disabled flags, quest/script state, persistent overrides,
leveled content и выбранного load order. Простое наличие REFR с моделью не
означает, что этот объект должен сейчас отображаться.

- Зафиксировать поддерживаемое начальное состояние мира и его policy/version.
  Для runtime save overrides явно определить приоритет относительно исходных
  данных. Не переносить личный игровой save в pipeline неявно.
- Если нет исполнения соответствующего скрипта, не обещать воспроизвести его
  итоговое состояние. Неподдерживаемые conditions перечислять с конкретными IDs.
- Различать wrong placement, extra/inactive object, duplicate, LOD replacement,
  terrain seam и damaged/stale asset. Для каждого класса нужен свой тест.
- Собрать минимум 5–10 контрольных примеров: дом/дверь у Дока, забор/калитка,
  дорога, crop plot/кукуруза, камень, предмет на поверхности и цепочка интерьерных
  объектов. Использовать конкретные reference IDs, а не только base/model names.
- По возможности получить кадры оригинальной игры/редактора или позиции от
  пользователя. Если reference view недоступен, отдельно отметить: source-data
  correspondence проверено, визуальная сверка с оригиналом pending.

**Gate:** есть список известных дефектов и определение эталонного состояния.
Не объявлять arbitrary «все включены» эталоном только ради полноты counts.

## 3. RC-1 — единый resolved scene manifest до запекания

До mesh merging сформировать промежуточный каталог экземпляров. Для каждого:

```text
reference/base IDs, signature, owning cell/world, spatial cell
source model + archive/layer/hash
source position/rotation/scale и итоговая world matrix
local/root/part transforms, bounds
initial flags, enable-parent chain, resolved state + reason
static/dynamic/NPC/door/item representation
physics shape / visual relationship / unsupported conditions
source dependencies и resolver version
```

- Этот manifest — единый источник для visuals, collision, doors, props, NPC и
  catalogs. Не применять разные visibility/classification правила в каждом builder.
- Сохранить provenance вплоть до ref→part→batch/instance. Слияние по материалу
  не должно делать невозможным поиск конкретного неправильно поставленного объекта.
- Защитить ID uniqueness и scope: worldspace + FormID/cell semantics, persistent
  pseudo-cell, negative grid floor. Interior local coordinates не являются
  координатами exterior grid с теми же XY.
- Невалидные/non-finite transforms, cycle/unknown parents и missing model дают
  конкретный status, не объект в `(0,0,0)` и не guessed placement.

### Состояния

- Разобрать deleted, initially disabled, XESP enable-parent и supported inversion
  semantics; провести cycle-safe resolution с объяснимыми результатами.
- Сохранять inactive logical records, где они нужны для последующей активации.
  Не запекать их безусловно в static geometry и не удалять их identity навсегда.
- Runtime moved/picked/dead/looted overrides не теряются при cell reload.
- Учитывать model/node-level visibility/variants там, где parser это поддерживает;
  проверить switch/alternative geometry и helper/editor meshes. Не рисовать все
  варианты модели одновременно только потому, что все блоки прочитались.
- Простые эвристики по editor ID — fallback с отчётом, не замена record semantics.

**Gate:** любой видимый экземпляр имеет исходный ref и обоснованное active state;
любой отсутствующий ref имеет явную supported/unsupported/excluded причину.

## 4. RC-2 — transforms без индивидуальной подгонки

- Проверить basis/axis conventions, rotation order, radians/degrees, scale,
  reference matrix, NIF hierarchy/root transforms и вложенные parts/SCOL.
- Разделить authored visual pivot и collision/body centre of mass. Dynamic
  visual pose вычисляется из body pose с сохранённым offset, не просто получает
  центр collision box как координату модели.
- Проверить body transform semantics по версии NIF и типам rigid-body blocks;
  не применять произвольные fixed offsets одинаково ко всем форматам.
- Не применять reference transform дважды, не складывать source world position
  с grid origin повторно, не обнулять малые local offsets при batching.
- Проверить масштаб/поворот вложенного элемента, prefab/group и reuse модели в
  нескольких references. Shared mesh не должен хранить transform первого ref.
- Collision и visuals строить из согласованных transforms; не исправлять забор
  отдельно в renderer и оставлять collider в старом месте.
- F3M quantisation проверить reimport test: ошибка ограничена half quantisation
  step + обоснованная float tolerance. Использовать per-mesh local origin;
  рост расхождений с расстоянием от spawn не считать нормальным автоматически.
- Не менять все Z через terrain snap: крыльца/мебель/этажи/мосты должны сохранять
  authored placement, а не проваливаться на высоту земли.

Fixtures: 90°/произвольный поворот, uniform/non-uniform cases по реальной
поддержке, nested transform, отрицательные XY, большой world coordinate,
offset collision centre, group child, reused model и round-trip F3M.

**Gate:** преобразованные контрольные точки/ориентиры совпадают с ожидаемым
world transform. Геометрическая самосогласованность отдельно от original-view
acceptance: один и тот же ошибочный resolver нельзя использовать как oracle.

## 5. RC-3 — pilot до полной пересборки

Собрать отдельный небольшой участок: `(-18,0)`, `(-19,0)`, `(-18,-1)` и
необходимое окружение; один интерьер (дом Дока) со входом и выходом.
Сохранить full-detail данные и актуальных NPC/props.

- Из resolved manifest проверить IDs, active/inactive/unsupported counts и
  transforms; после запекания проверить независимым reader.
- Снять одинаковые ракурсы: улица/дверь/забор/растительность/предметы/интерьер.
- Проверить foot positions/ground, отсутствие дубликатов, соответствие door
  landing, collision и clickable/loot targets видимой модели.
- Нужен безопасный проверенный runtime: не принимать intermittent heap crash
  за несущественную проблему данных. Воспроизводимые краши сначала устранить
  по hardware-fixes плану, Azahar использовать для быстрой диагностики.
- Если original-view проверка выявила systematic mismatch, остановить массовый
  bake и исправить правило. Не «доводить» десятки coordinates вручную.

**Gate:** контрольный участок корректен по данным и доступной визуальной сверке.
Большой ночной прогон до этого gate не запускать.

## 6. RC-4 — full/LOD и независимость от маршрута прихода

Размещение не должно ухудшаться только потому, что игрок ушёл от spawn.

- Full/LOD/far экземпляры используют согласованный reference transform и pivot.
  Authored LOD model может иметь другую local geometry — корректно учитывать её
  transform, не компенсировать несовпадение сдвигом всех объектов ячейки.
- Проверить actual tier под игроком. В ранее просмотренном `world_update()`
  LOD→full выполнялся через unload/reload, а `is_eye_cell` запрещал unload:
  LOD мог оставаться под игроком, затем `find_slot()` блокировал новую загрузку.
  Подтвердить на актуальном runtime и исправить safe staged replacement.
- Replacement публиковать согласованно с collision/props и generation handles;
  не выгружать землю/пол из-под игрока, не использовать freed scene pointers.
- Контроль: прямой spawn в target cell против прихода от Дока. Одинаковые
  camera/save/settings, дождаться readiness; сверить tier, source file hash,
  active IDs/transforms и кадры. После прогрева результат не зависит от маршрута.
- Повторить пересечение с четырёх сторон, диагонально, после interior return и
  при memory pressure. Не считать intentional low-detail вдали ошибкой placement,
  но непосредственно рядом с игроком full readiness обязателен.
- Проверить terrain LOD overlap/sink и Z-fighting отдельно от object transforms;
  не сдвигать дороги/здания вниз для маскировки ковра.

LOD quality/cost: устранить heavy outliers, прежде всего maize batch в
`-18_-1.lod.f3m` (в старом наборе 47 736 tris на один transparent mesh).
Оптимизировать distant representation с сохранением crop plot и силуэта;
не удалять поддерживаемые объекты из ближнего full слоя.

**Gate:** pilot выдерживает history-independent A/B, full/LOD placement согласован.

## 7. RC-5 — массовая корректная пересборка

После RC-0..4 собрать весь исходный scope из **того же** resolved snapshot.

- Full-detail: без max-refs/model/cell triangle отсечений. Ноль отключает caps
  только после проверки текущей семантики опций. Не включать deleted/disabled
  ради формального «все objects»: охват измерять по resolved eligible refs.
- Включить рекурсивно достижимые interiors, двери/возвраты, terrain, collision,
  предметы, контейнеры, NPC/characters и проверенный dynamic visual pipeline.
- Не копировать команду прошлого агента без сверки новых flags/runtime state.
  Финальный preset и exact command оставить в manifest.
- Новые geometry/scene outputs писать в чистый отдельный output. Старую
  геометрию после изменения resolver **не переиспользовать** без доказательства
  dependency invalidation. Это новая сборка, не удаление старого мира.
- Текстуры/модели переиспользовать только по проверенному content/dependency
  hash и совместимым параметрам конвертации. Texture cache не равен scene cache.
- Cache key включает source state policy, XESP/flag semantics, transform resolver,
  format/tool versions, mesh/material/LOD/physics parameters и полный input snapshot.
- Checkpoint после каждой validated cell/interior, atomic rename/publication,
  bounded retries и resources. Missing unit остаётся failed/pending, не «готово».
- Сначала exterior/interiors и dependencies, затем shared catalogs/LOD и index;
  один reachable manifest для всех стадий. Final manifest после integrity checks.
- При недостатке RAM/disk/time остановиться с resume, не урезать scope/refs молча.

## 8. RC-6 — проверка всего набора

### Автоматическая

- source refs → resolved state → representation → output provenance;
  zero unintended duplicates, zero unexplained coordinate changes.
- Full coverage именно active eligible refs; отдельно сохранённые inactive,
  authored removed/editor helpers, unsupported conditions и failed assets.
- Проверить все in-scope door destinations, ownership, landing/yaw, boundary
  handling и отсутствие невидимых collider copies.
- Independent readers, bounds/indices/finite values, referenced textures/
  characters/props, hashes и форматная совместимость.
- Regression suites assets/converter/physics/character/world/save и новые tests.
  Не выдавать прошлые test counts за результаты текущей пересборки.

### Визуальная и runtime

- Сравнить pilot landmarks и несколько representative cells по всей области,
  включая края, не только аккуратный кадр у spawn.
- Azahar: пройти прежние crash locations и RC-4 spawn-vs-walk, interior cycles,
  memory pressure и длительный маршрут. Matching ELF/map обязательны.
- Никаких сбросов/отключения NPC как способа пройти smoke. NPC appearance
  regression проверить, но не расширять их механику в этой задаче.
- New 3DS: отдельный разрешённый аппаратный smoke и performance acceptance из
  hardware-fixes плана. Не переписывать SD автоматически после emulator-pass.
- Эмуляторная визуальная проверка полезна, но не доказывает 30 FPS/SD latency
  на консоли. Missing gate явно pending.

## 9. Поставка и честный итог

Оставить в audit/output:

```text
README-RUN-RU.md            запуск/совместимость/rollback без потери saves
BUILD-MANIFEST.json         binary/data/tools/settings/policy hashes
resolved-scene.jsonl        references, state, transforms, representation
PLACEMENT-REPORT.md        причины прежних ошибок и контрольные примеры
coverage-report.json       active/inactive/unsupported/failed раздельно
doors-report.json          graph/landing/boundary statuses
VALIDATION.md              data/visual/emulator/hardware gates
PERFORMANCE.md             реальные настройки/замеры, не оценки по tris
RESUME.md                  точная команда/checkpoint при незавершённости
```

Допустимо использовать существующие форматы отчётов, если содержание сохранено.
Реальные игровые файлы/кадры не публиковать без необходимости и разрешения.

**Готово** означает: pilot и representative cells корректны; масса данных
пересобрана с исправленными правилами; под игроком не застревает LOD;
in-scope двери/коллизии согласованы; выбранный runtime стабилен в проверенных
сценариях. При оставшихся script semantics/аппаратных gates обозначить границы,
не обещать полное воспроизведение всех состояний оригинальной игры.

В финальном ответе назвать путь нового набора, compatible binary/hash,
исправленные классы ошибок, сравнение с прошлым набором, tests/gates и
оставшиеся ограничения. Старый рабочий набор и пользовательские saves нетронуты.
