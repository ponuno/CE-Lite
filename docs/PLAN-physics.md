# Задание агенту: видимая физика предметов и тел на New 3DS

Статус: **план реализации**, 2026-11-13. Код в рамках подготовки не меняется.

## 0. Требование пользователя и критерий результата

Пользователь нашёл банки в игре, стрелял в них и не увидел никакой реакции.
Поэтому существующие solver, body records и unit tests нельзя считать
доказательством работающей игровой физики.

Цель: реальные подвижные предметы реагируют на выстрелы, толчки, захват,
падение и другие предметы; убитые NPC падают как физические тела; результат
виден на настоящих моделях, сохраняется и укладывается в измеренный бюджет.

Обязательная цепочка:

```text
game reference / NIF collision
  → classification + physics asset + visual instance
  → runtime body / constraints
  → nearest hit / interaction / impulse + wake
  → fixed-step simulation + collision
  → published transform / bone pose
  → visible mesh + updated hit/loot target
  → streaming + save/load
```

Не принимать: движущиеся debug boxes при неподвижной модели; импульс только
в логе; неиспользуемую библиотеку; синтетический тест вместо проверки банки
в Goodsprings; исчезновение предметов ради FPS; ragdoll из одного куба без
движения конечностей; работающий area при заявленной поддержке полного мира.

## 1. Что уже есть и где искать разрыв

Прочитать актуальные `AGENTS.md`, `docs/HANDOFF.md`, `docs/PHYSICS.md`,
`docs/CHARACTER-CONTROLS.md`, `docs/NPC.md`, `docs/SAVE.md`, G5M/C3M/F3M
контракты и отчёты производительности. Сверять документы с кодом.
Не откатывать чужие gameplay/Studio/optimizer изменения.

Наблюдения при подготовке, не окончательный диагноз банки:

- `tools/assets/dynamic_objects.py` выбирает movable signatures, но извлекает
  только наибольший box; без подходящего box объект не получает этот dynamic
  record. Сам class whitelist не доказывает, что объект должен двигаться.
- `game.c:physics_load_scene()` создаёт bodies и отдельные маленькие fallback
  boxes для loose items. Такой pickup proxy не гарантирует соответствие модели.
- `resolve_shot()` содержит импульс для body, однако вызывает его с `point=NULL`.
  Off-centre выстрел этим путём не передаёт точку попадания для вращения.
- `physics_world_raycast()` объявлен как ray по AABBs: проверить ложные hits,
  порядок с static collision и пересечения с собственным collider предмета.
- `physics_solver.h` описывает один contact на пару и scalar inertia;
  устойчивые стопки не являлись целью v1. Суставов/ragdoll там нет.
- `game.c` создаёт тела; необходимо отдельно доказать связь runtime transforms
  с видимыми F3M-мешами. Проверить material batching конвертера: movable model
  нельзя навсегда запечь в неподвижный общий batch.
- Документированный старый лимит — 64 bodies; overflow нельзя молча трактовать
  как «все предметы физические». Актуальные budgets перепроверить.
- `world_run.c` не равнозначен area gameplay. Выяснить режим конкретного запуска.

## 2. PH-0 — воспроизвести именно пользовательский дефект

1. Зафиксировать build ID/hash, platform, game mode, assets/snapshot, spawn,
   save и debug flags. Не запускать старый SD-бинарник вместо свежей сборки.
2. Найти конкретную банку в доступном Goodsprings-наборе. Если место пользователя
   неизвестно, запросить позицию/кадр или выбрать явно идентифицированный аналог;
   не утверждать, что проверен тот же экземпляр без FormID/позиции.
3. Добавить opt-in inspector по прицелу: reference/base IDs, source NIF, class,
   static/dynamic/kinematic/pickup-proxy, shape, mass, sleep, body handle,
   visual handle и причина отказа/approximation/overflow.
4. Проследить один выстрел: ray → candidates → occluder → selected hit →
   impulse/point → velocity before/after → step → visual transform before/after.
   Подробную диагностику выключать для performance runs.
5. Отдельно проверить: банка — самостоятельный movable reference или часть
   статического декора; не мешает ли её старая static collision; не движется
   ли только невидимый proxy; попадает ли модель в активный physics bubble.
6. Исправить найденную цепочку на одной реальной модели до массового расширения.

**Gate:** видеопоследовательность/серия кадров и лог с IDs показывают движение
реальной банки после попадания. Причина исходного дефекта установлена.

## 3. PH-1 — выбрать backend на основании прототипа

Сохранить существующий public physics API насколько возможно. Рассмотреть:

- развитие текущего solver до нужных constraints/manifolds/inertia;
- подключение подходящей библиотеки, в том числе оценить Jolt;
- другой компактный backend, если первые варианты не проходят ограничения.

До выбора: проверить по актуальной официальной документации лицензии,
поддерживаемые CPU/compiler, C++/atomic/alignment/thread requirements,
floating-point/SIMD assumptions, allocator и зависимость от OS.
Не переносить неподтверждённые флаги из `docs/PLAN-next.md`: наличие ARM не
доказывает наличие NEON. Фактическая цель — devkitARM/ARMv6K New 3DS.

Для кандидатов собрать маленький target prototype: несколько props + один
constraint chain, затем настоящий humanoid ragdoll. Измерить code size, RAM,
step time и корректность на target. Host benchmark — не решение о пригодности.

**Gate:** короткий ADR с выбранным backend, замерами, ограничениями и планом
перехода. Старый backend не удалять до parity; не симулировать один предмет
одновременно двумя несогласованными физическими мирами.

## 4. PH-2 — контракт ассетов: одно тело и одна видимая модель

### Классификация и collision assets

- Использовать свойства reference/NIF motion/rigid-body при наличии. Не делать
  все CONT/ACTI подвижными и не делать весь STAT динамическим по внешнему виду.
  Авторские fixed/disabled/quest ограничения сохранять; overrides документировать.
- Поддержать необходимые банки, бутылки, коробки, оружие и loose items: sphere,
  box, capsule, разрешённые convex/compound shapes. Составные/unsupported формы
  не должны молча исчезать. Выдавать coverage report с причинами пропуска.
- Dynamic triangle mesh не вводить автоматически: offline simplification в
  primitive/convex/compound proxy с измеренным отклонением; сложный mesh — static.
- Согласовать units, reference scale, local shape transform, pivot, centre of
  mass, orientation, density/mass/inertia. Устранить uniform/uniform-scale ошибки;
  non-uniform scale либо корректно bake, либо явно отклонять.
- Не приравнивать inventory weight автоматически к physical mass без проверки.
  Mass/friction/restitution настраивать по данным и проверяемым material defaults.
- Кэшировать physics assets по content hash, instance state — по reference ID.

### Visual instances и static geometry

- Подвижная модель остаётся отдельным instance, с reusable mesh/material assets.
  Не сливать её вершины с мировой статической геометрией без способа исключения.
- Убрать static collision и static visual duplicate именно этого reference;
  не удалять весь материал/batch и не оставлять невидимую стенку в старом месте.
- Visual transform выводить из body COM и сохранённого local-to-body offset.
  Вращение банки должно происходить вокруг корректной точки, не центра мира.
- Границы/culling/shadows, если есть, follow transform. Pickup/disable удаляет
  visual, collider и interaction target согласованно, без невидимого тела.
- При исчерпании active pool хранить logical instance: видимость и возможность
  взаимодействия сохраняются. Переход в active должен быть безопасным и явным.
- Версионировать G5M/F3M/новые assets, миграции и readers; старый формат либо
  совместим, либо получает понятную ошибку/инструкцию reconvert.

**Gate:** настоящие меши двигаются/вращаются вслед за physics, без duplicates;
report показывает, какие предметы поддержаны и какие реально присутствуют в build.

## 5. PH-3 — предметы, столкновения и взаимодействия

- Hitscan: broadphase → shape-accurate raycast → ближайший actor/prop/world hit.
  Static world блокирует выстрел сзади, но collider самого dynamic reference
  не должен маскироваться собственной неподвижной копией.
- Передать точку и направление удара; разделить damage и physical impulse.
  Лёгкая банка реагирует заметно, тяжёлый объект меньше; off-centre даёт torque.
  Значения оружия/массы настроить тестом, а не бесконтрольным multiplier.
- Попадание будит sleeping body/island. Движение игрока толкает допустимые
  предметы; held body не проваливается через стены и не телепортируется за них.
  Grab — ограниченная spring/constraint либо collision-aware target motion.
- Drop/throw наследуют согласованные velocities, не пересекают капсулу игрока.
  Pickup и бросок из inventory создают ровно один правильный instance.
- Стабильные resting contacts, friction, restitution, angular inertia и
  contact manifolds/warm starting в объёме, нужном для выбранного backend.
  Проверить стопку коробок и бутылку на наклонной поверхности, а не только пол.
- Broadphase/static queries должны охватывать все релевантные соседние формы.
  Bounded scratch buffers не могут молча терять пол под ногами из-за порядка
  мешей. Overflow диагностировать и обрабатывать безопасной стратегией.
- Быстрые маленькие тела: swept collision/CCD или доказанный bounded substep
  метод против тонких стен. Raycast пули не заменяет CCD брошенного предмета.
- Static/kinematic/awake/sleeping collision filters согласованы. Сон не позволяет
  телу висеть после исчезновения опоры; пробуждение распространяется по зависимым
  контактам. Пауза/длинный кадр не создают simulation spiral.
- Звук/эффект удара по материалу — с порогами и throttling, не событие каждый
  contact/frame. Разрушение/осколки — отдельно ограниченный optional этап.

**Gate:** банка отлетает и вращается от выстрела, падает/сталкивается/засыпает;
можно поднять/уронить/бросить, затем повторно взаимодействовать в новом месте.

## 6. PH-4 — физика тел и связь со скелетом

- Отдельный ragdoll asset: части тела с primitive/convex colliders, mass/inertia,
  joints, anchors, angular limits и mapping bones ↔ body-local transforms.
  Начать с humanoid; существа требуют отдельного профиля, не растянутого человека.
- Alive NPC: character controller/kinematic collision и hitboxes; ragdoll не
  обязан симулироваться постоянно. Ясное владение transform в каждом состоянии.
- При смерти передать **текущую** позу и скорость в ragdoll, приложить импульс
  в место попадания. Не сбрасывать T-pose и не оставлять AI управлять костями.
- Constraints удерживают длину конечностей и лимиты суставов; self-collision
  фильтруется для соседних звеньев, без полного отключения нужных столкновений.
- Читать simulated bone poses при skinning, включая неуправляемые физикой кости
  через hierarchy. Корректны bind transforms, reference scale и actor yaw.
- Тело падает на землю, ступени и предметы, без вечной дрожи, взрывного разлёта
  суставов и проваливания конечностей. Impulse от последующих hits работает.
- Труп доступен для лута по текущему положению/формам; старая standing capsule
  не остаётся целью в воздухе. NPC identity и содержимое не теряются.
- После устойчивого сна запечь текущую позу, сохранить bounded interaction
  colliders. Re-activation не создаёт скачка/взрыва и не возвращает живую позу.
- Проверить несколько убитых NPC, collision тела с телом, streaming/reload.
  Деградация при лимите должна сохранять мёртвое состояние и правдоподобную позу,
  не оживлять/удалять труп только ради освобождения solver slots.

**Gate:** живой NPC → смерть от конкретного попадания → физическое падение
скелета → сон → loot → save/load; повторяется с несколькими телами.

## 7. PH-5 — streaming, saves и единый gameplay runtime

- Один shared physics service/backend для area и world. Platform bridges могут
  различаться, но правила hits/impulses/objects не копировать двумя реализациями.
- Physics bubble вокруг игрока + persistent logical state вне bubble. GPU
  visibility не равна collision residency; предмет за камерой не теряет опору.
- Удерживать нужные static colliders соседних ячеек для fast/large bodies.
  Смена ownership ячейки — по текущей позиции, не только исходному spawn.
- Не выгружать collision под движущимся телом; границы загрузки обрабатывать
  prefetch/retention или безопасной остановкой, без падения в пустоту.
- Сохранять stable IDs, world/cell, transform, необходимые velocities/state,
  picked/disabled, death/loot и frozen ragdoll pose либо проверенное представление
  для восстановления. Joint/contact caches не считать portable save contract.
- Согласовать `physics.sav` с CES1/SaveGame: один источник истины, явная миграция,
  slot-local physics, atomic publication. Отдельный global physics file не
  должен переносить состояние из другого slot или стирать его после round trip.
- Corrupt/old saves обрабатывать транзакционно; held object восстанавливать
  безопасно. После повторных переходов не дублируются body, corpse или loot.

**Gate:** одна и та же банка/труп остаются в корректном состоянии после двери,
возвращения, save/load и перезапуска; parity area/world перечислен и проверен.

## 8. PH-6 — бюджет производительности, не физика всего мира каждый кадр

Цель — 30 FPS как целевой игровой бюджет (33,3 мс всего кадра), не обещание.
Стартовый ориентир physics: до 3 мс типичного кадра и до 5 мс p95 в согласованной
сцене New 3DS; после baseline закрепить реалистичные gates или явно пересогласовать.
Физику и render costs измерять раздельно, включая ragdoll skinning/upload.

- Пулы и hard limits: resident/awake props, active ragdolls, joints, contacts,
  pairs, query triangles, events, substeps, RAM. Ragdoll из нескольких частей
  потребляет несколько bodies и отдельный constraint budget.
- Не занимать весь pool первыми references конвертера. Admission/priority:
  взаимодействие игрока, недавний hit, близкие движущиеся тела, sleeping states.
- Sleeping/islands, bounded activation, broadphase spatial index и cached static
  collision data. Отчёт admission failures/degradation обязателен.
- Фиксированный шаг сравнить 60/30 Гц с visual interpolation; ограничения CCD/
  суставов и playable feel проверять. Простое уменьшение timestep quality не
  принимается без тестов стабильности и воспроизводимых замеров.
- Не вводить worker threads ради галочки: сначала baseline. При threading —
  explicit snapshot/fences, без racing с scene unload, skinning и GPU buffers.
  Доступность ядер/affinity проверять по целевой платформе.
- В steady-state step избегать heap allocation и синхронного I/O. Измерять
  total memory, пики при активации ragdolls и рост после повторных переходов.
- Лимиты не решать исчезновением gameplay objects. Замороженные logical objects
  остаются видимыми/интерактивными и активируются по понятной policy.

Матрица нагрузок (итоговые допустимые counts определяются замером):

| Сцена | Для чего |
|---|---|
| Пустой мир / sleeping props | Базовая цена и отсутствие вечной симуляции |
| 1 / 8 / 16 / 32 awake props | Масштабирование и столкновения |
| 1 / 2 / 4 active ragdolls | Constraints и pose update |
| Props + ragdolls + бой | Реальный worst-case вместо изолированного solver |
| Резкий wake / взрывной импульс | Пики активации и graceful degradation |
| Граница ячейки / save-load | Residency, I/O и отсутствие потери state |

Сохранять build/settings/scene IDs, average/p95/p99/worst frame time, physics
stages, awake/islands/pairs/contacts/joints, overflow, CPU/GPU и RAM. Не складывать
перекрывающиеся counters. Detailed logging отключать в чистом performance A/B.
Azahar и hardware результаты маркировать отдельно; hardware gate не закрывается
FPS эмулятора. При отсутствии консоли честно оставить gate непроверенным.

## 9. Тесты и порядок поставки

1. **PH-0 + минимальная PH-2/3:** исправить конкретную банку, показать видимую
   реакцию в текущем runtime. Не ждать полной миграции движка для диагноза.
2. **PH-1:** backend feasibility/ADR; восстановить уже работающие props contracts.
3. **PH-2/3:** реальные props end-to-end, coverage, visuals, impulses, collisions.
4. **PH-4:** ragdoll и бюджет частей/суставов, сначала один, затем группа.
5. **PH-5:** persistence/streaming/parity, migration tests.
6. **PH-6:** target stress/длительный прогон, настройка release budgets.

Обязательное покрытие:

- Converter fixtures из поддерживаемых NIF collision families, transform/scale/
  pivot, reference classification и исключение static duplicates.
- Unit tests: shape queries, mass/inertia, torque, sleep/wake, stable contacts,
  joint limits, CCD, pool overflow, filtering и invalid assets.
- Integration: gun hit → nearest body → impulse → step → mesh matrix; debug
  collider и actual mesh transform проверяются вместе.
- Save round trip, разные slots/worlds, повреждения/IO failures и совместимость.
- Regression suites physics/combat/NPC/character/save/converter; существующие
  проверки не ослаблять ради смены backend.
- Runtime: реальные банки/бутылки/коробки/оружие, humanoid и creature profile,
  стены/наклоны/лестницы, grab у стены, off-centre shot, несколько трупов.
- Не менее 1800 кадров для воспроизводимых A/B и отдельный 30-минутный маршрут
  с повторными wake, боями, переходами и saves. Нет необъяснённых hangs,
  утечки pools/RAM, потери предметов, самопроизвольного полёта и refill loot.

## 10. Итоговая приёмка и отчёт

Агент передаёт:

- Установленную причину, почему исходная банка не реагировала; режим/build/IDs.
- Что реально работает для props/ragdolls в area и world, без «implemented»
  только по наличию исходников и unit tests.
- Проверенный binary: path/hash/build ID, команды сборки и данные для прогона;
  не включать игровые исходники в публичные артефакты.
- Короткую пользовательскую инструкцию: где найти контрольные объекты,
  чем стрелять, как брать/бросать, какое поведение ожидается.
- Видео/кадры **настоящих моделей**, logs с hit/body/visual linkage и результаты
  host/emulator/hardware tests отдельно.
- Выбор backend и licenses, форматные изменения, миграции, compatibility limits.
- Performance matrix и release budgets с доказанным fallback при переполнении.
- Обновлённые `docs/PHYSICS.md`, `docs/HANDOFF.md`, форматы и известные gaps.

Полная приёмка возможна только после видимой реакции props, падения ragdolls,
устойчивого persistence и target performance. Если закончены только props,
так и написать: этап предметов готов, физика тел ещё не готова.
