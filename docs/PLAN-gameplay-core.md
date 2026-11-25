# Генеральный план агенту: базовые механики Fallout: New Vegas в CELite

Дата: 2026-11-14. Статус: **задание для реализации другим агентом**.
Этот документ — только план. При его подготовке gameplay-код не меняется.

## 0. Цель

Превратить корректно собранный Goodsprings в связный игровой срез с оригинальными
данными, диалогами, квестами и поведением NPC, а затем расширять совместимость
без ручного переписывания каждого задания.

Стратегия: **максимально переиспользовать разрешённые реализации, исследования
и тестовые инструменты других проектов**, но не обещать автоматический перенос
PC-движка или поддержку всех модов. Избежать собственной параллельной реализации
уже решённых задач без оценки существующего кода.

Не принимать за завершение: handwritten quest вместо оригинального; диалоговая
кнопка без эффекта; перечисление opcodes без их исполнения; код VM без host
функций; рабочая механика только в area при заявленной поддержке мира;
успешные unit tests без прохождения игрового сценария.

## 1. Безопасность и границы

- Прочитать актуальные AGENTS/HANDOFF/GAMEPLAY/NPC/CHARACTER-CONTROLS/SAVE/
  ARCHITECTURE, форматные контракты и последние отчёты runtime.
- Проверить текущее дерево: документы могут отставать от уже работающего кода.
  Не откатывать чужие изменения renderer/physics/world/Studio.
- NPC уже вернулись, мир и физика развиваются отдельно. Использовать их
  текущие контракты; не перестраивать координаты, чанки, solver или renderer
  в рамках добавления quest VM. Согласовать точки интеграции и snapshot.
- Если воспроизводятся heap crashes из hardware-fixes плана, сначала устранить
  P0 либо использовать явно стабильную тестовую сборку. Не наращивать механику
  поверх известного повреждения памяти и не объявлять общий runtime готовым.
- Не менять оригинальные Game/Data, ESM/BSA/NIF, saves или аппаратную SD.
  Новый gameplay output и emulator sandbox — отдельно. Hardware deployment
  только с согласия пользователя.
- Никаких платных API/cloud-отправок игровых данных без разрешения.
- На New 3DS переносится компактный runtime, не Python-инструменты и не весь
  desktop-движок. Тяжёлый разбор и подготовка данных могут выполняться на ПК.

## 2. Заимствования: обязательная инвентаризация до переписывания

Создать реестр `UPSTREAM-GAMEPLAY.md`: project, pinned commit, файлы/компоненты,
license, dependencies, что подтверждено/предположено, способ использования,
обязательства распространения, проверки и причины принятия/отказа.

### Первый источник — NVForever

Исследованный исходный snapshot:
`LootJunkieAzza/NVForever@eab6a93b88e7fd2f476eb5e37ec54679fd107780`.
Если нужна новая версия, обновление явно фиксировать и повторять проверки.

Приоритетные компоненты для оценки:

- `crates/fnv-script`: script units, decoder/IR/interpreter, function table;
- `crates/fnv-game`: host semantics игровых команд;
- `crates/fnv-sim`: состояние и симуляция мира;
- `crates/fnv-world`/`fnv-esm`: records, conditions, packages, world relationships;
- `parity-lab` и `tools/capture`: сравнение с оригинальной игрой;
- `docs/spec-notes`: scripts, simulation, quests/dialogue, packages, combat и saves.

Проверить реальные реализации, tests и outstanding, не только README.
Не переносить Bevy/Rapier или другие тяжёлые зависимости только ради небольшой
нужной функции. Для VM оценить: лицензированная адаптация компактного ядра в C,
target-compatible isolated library или независимая реализация подтверждённых
семантик. Решение — через prototype и ADR, а не предпочтение языка.

Другие кандидаты для **исследования**, не заранее одобренного копирования:
xEdit — определения records; xNVSE — публичные интерфейсы и диагностические
возможности; OpenMW — подходы к VM/AI/saves, но не drop-in FNV compatibility.
Проверять upstream licenses и фактическую применимость отдельно.

### Лицензионный gate

- NVForever указывает GPL-3.0-or-later для своего кода, schemas и docs.
  Сначала определить совместимость использования/распространения с CELite.
- Перевод Rust→C/Python не отменяет происхождение и obligations. Хранить
  attribution/notices, upstream SHA, patch history и необходимые source materials.
- Не менять лицензию всего CELite без согласования. Если модель использования
  требует такого решения, оформить blocker и варианты, не копировать скрытно.
- `docs/UPSTREAM-fnv_decomp.md` фиксирует отсутствие разрешающей лицензии у
  рассмотренного decomp upstream. «Публично на GitHub» не разрешение копировать.
  Не брать оттуда код для ускорения работы вопреки текущим правилам проекта.
- Не представлять наш decomp-derived материал как clean-room contribution
  NVForever; уважать их contribution policy.
- Документация/наблюдения другого проекта не являются автоматически доказанным
  поведением оригинала. Сохранять documented/observed/hypothesis и независимые tests.

**Gate:** выбран способ reuse с понятными лицензиями и техническими ограничениями.

## 3. Архитектура: одна общая игровая симуляция

```text
ESM/ESP/BSA пользователя
  → host importer + dependency/compatibility audit
  → versioned gameplay records / validated script IR / resource IDs
  → shared simulation state + event scheduler
      ├─ script VM + typed host commands
      ├─ conditions / quests / dialogue
      ├─ actors / AI packages / factions / combat
      ├─ inventory / services / actor values / effects
      └─ persistence
  → area/world bridges → существующие UI/physics/audio/rendering
```

- Один canonical gameplay state. Не держать несогласованные копии quest stage,
  NPC health, inventory и enabled refs в UI, script VM и loader.
- Area/world — adapters, не две независимые реализации механик. Каждый этап
  явно помечает parity и использует shared services.
- Persistent logical reference отделён от загруженного render entity/body.
  Quest reference или переменная не исчезают при выгрузке ячейки.
- Stable IDs, deterministic events, generation-safe runtime handles. Никаких
  указателей на freed cell data в долгоживущем quest/AI state.
- Существующие handcrafted quests/dialogue оставить только как явно marked
  diagnostics до миграции; не смешивать их с оригинальными заданиями и наградами.

## 4. G0 — аудит механик и зависимостей Goodsprings

Сначала таблица actual state: records imported / runtime implemented / UI wired /
save supported / host tested / original parity / Azahar / New 3DS.

Проверить уже имеющиеся movement, weapons, ammo/reload, melee, pickups, loot,
effects, actor values/conditions, death, NPC render и saves. Не делать их заново.

Написать или адаптировать read-only inventory tools:

- SCPT и embedded script units в QUST/INFO/PACK/TERM/PERK/REFR;
- CTDA function/run-on coverage и все реально вызываемые script commands;
- QUST stages/objectives/flags, DIAL/INFO topics/replies, PACK conditions/data,
  NPC/CREA templates, factions/relationships, NAVM и related refs;
- gameplay item stats/effects/services/perks, animation/sound dependencies.

Для выбранного регионального scope строить dependency closure: stages/dialogue
могут ссылаться на globals/quests/actors вне географического прямоугольника.
Не включать весь мир без контроля, но не обрезать зависимости молча.

Итог: реальные blockers для одного оригинального квеста и приоритет команд по
покрытию. Импортированный/декодированный opcode не считается реализованным.

**Gate:** известны shared foundations, gaps и один согласованный vertical slice.

## 5. G1 — состояние, условия, события и сохранения

- Reference registry: enabled/deleted, moved/picked/dead/looted, owner/cell,
  inventory и связи. Импортированные состояния из world resolver согласованы
  с runtime Enable/Disable и физикой/визуальным отображением.
- Globals и script locals, quest state, factions/relations, actor values.
  Разделить base/current/temporary значения по подтверждённым правилам.
- Единый condition evaluator: comparisons, AND/OR groups, run-on contexts,
  FormID resolution, переменные и необходимые функции.
- UNKNOWN/UNSUPPORTED не превращается в успешное условие. Понятный diagnostic
  с owner/ref/function; не выдавать награду и не обходить skill check из-за stub.
- Events для activate/hit/death/item/dialogue/cell lifecycle и script processing.
  Семантики событий/очерёдность проверять, не предполагать одинаковыми.
- Сериализовать persistent state и partial quest progress. Versioned migration,
  slot-local атомарные saves, повторное открытие без повторной награды.

**Gate:** state сохраняется через unload/reload/save/load, conditions одинаково
работают для dialogue/quest/AI, unsupported cases диагностируются явно.

## 6. G2 — оригинальные скрипты: decoder + VM + host

- Извлекать оригинальные compiled units и metadata. Не требовать ручной
  переписи SCTX в C; source может отсутствовать или отличаться от compiled bytes.
- На ПК валидировать и переводить в компактный versioned IR. Задокументировать
  связь unit/owner/stage/result slot/variables/references с исходным master.
- VM исполняет проверенную семантику expressions/control flow/variables/refs;
  числовые типы и conversions подтверждаются данными/наблюдениями, не выбираются
  по принципу «везде float32 быстрее». Замерить стоимость выбранного представления.
- Host command registry: typed arguments, calling/target refs, declared support,
  side effects и trace. Script language и игровые функции — разные компоненты.
- Первые функции выбирать из G0: quest stages/objectives, globals/variables,
  inventory, Enable/Disable, actor value queries, dialogue/activation, movement
  и combat hooks в необходимом для original slice объёме.
- Неизвестные opcodes/неподдерживаемые функции — structured failure, не silent
  success/return 0. Mutation не начинается до validation команды. Не обещать
  транзакционность всего оригинального скрипта без проверки его семантики.
- Scheduling/budgets: bounded instructions, recursion, queue sizes и wall time;
  остановка бесконечного скрипта не зависает весь кадр. Сохранять continuations
  только там, где это не меняет atomic/event semantics незаметно.
- Не выполнять все quests каждый кадр. Учитывать их processing rules/events и
  paused/stopped state; offscreen logical simulation остаётся корректной.
- Quest units, INFO result scripts и PACK fragments подключены к настоящим
  событиям, а не вызываются только synthetic тестом.
- Vanilla compatibility первой; NVSE/JIP/другие extensions — отдельная матрица.
  Поддержка имени функции не равна поддержке DLL engine patches.

**Gate:** оригинальные units вызывают реальные host effects, сохраняются и
дают сопоставимую последовательность событий в независимых tests.

## 7. G3 — оригинальные квесты и диалоги

- QUST flags, start/stop, stages и result scripts, objectives/targets, conditions,
  completed/failed state и repeated-stage behavior — из records, не handcrafted.
- DIAL/INFO selection с quest/topic priority, conditions, speakers/targets,
  once/repeat constraints, replies/links и result scripts.
- Skill checks показываются и проверяются по actor values/условиям. Не генерировать
  реплики или условия ИИ вместо оригинальных данных.
- Dialogue UI показывает original text; voice/lip/animation — независимые
  capabilities. Отсутствие озвучки явно допустимо для ранней приёмки, если
  задача/ответы/эффекты работают; не объявлять audio parity готовой.
- Objectives отображаются в Pip-Boy/markers с правильным tracking и безопасными
  references при unloaded destinations.
- Выбрать после G0 один оригинальный Goodsprings quest/учебный эпизод и пройти
  от начала до завершения, включая переход ячейки и save/load посредине.
  Допустим explicit start-state fixture с ID/state; это не доказательство
  работоспособности всей цепочки новой игры.

**Gate:** один оригинальный квест завершён без ручного SetStage, fake command
responses и дублирования награды; ещё один сценарий подтверждает общность системы.

## 8. G4 — поведение NPC, фракции и навигация

Сохранить текущие body/animation/physics integrations. Новое поведение строить
поверх actor state, не создавать второй набор независимых NPC.

- Factions/ranks/relations, aggression/assistance и отношение к игроку из records.
  Crime/ownership и временная hostility разделены с постоянной faction relation.
- PACK import/evaluation: приоритет, conditions, расписание, target/location,
  travel/wander/eat/sleep/follow и необходимые для slice типы.
- NAVM/доступные connectivity данные: путь по земле, двери/interior transitions,
  obstacles, replan и stuck recovery. Прямая линия через стену не считается AI.
- Near actors получают detailed update; distant logical schedules могут быть
  агрегированы с явными правилами. Нельзя просто телепортировать NPC перед камерой
  и выдавать это за импорт оригинального поведения.
- Ranged combat: detection/LOS, выбор оружия/ammo, aim/fire/reload, retreat/approach,
  melee fallback. World geometry блокирует detection/выстрел согласованно.
- Friendly fire, retaliation и death events связываются с quests/scripts/loot.
  Cover/сложную тактику вводить только после working basic combat, отдельным gate.
- Animation state следует действию, но наличие процедурной pose не выдаётся за
  импорт авторских KF. KF support — отдельный scoped dependency, если нужен slice.

**Gate:** жители следуют проверенному package/расписанию, hostile NPC ведёт
осмысленный бой, двери/стены учитываются, состояние переживает streaming/save.

## 9. G5 — предметы, бой, эффекты и развитие персонажа

- Item catalog из данных: имена, вес/стоимость, ammo links, world/equipped model,
  weapon stats, armour/protection и condition. Ручные defaults явно fallback.
- Equip/unequip, ammo/reload/fire rate/spread, melee/unarmed, bash, hit location,
  damage/resistance/threshold и durability — подтверждённые rules, без подмены
  всех видов оружия одним damage preset.
- ALCH/food/medicine и magic-effect records: применение, duration/stacking,
  actor-value modifiers, лечение/radiation и expiry. Инвентарь и HUD согласованы.
- XP, levels, skills/SPECIAL и perks из поддерживаемых definitions/conditions;
  progression/choices сохраняются, эффекты реально участвуют в gameplay.
- Death/load/respawn policy определить явно. Оригинальное поведение и наш
  диагностический respawn не смешивать как будто они идентичны.
- Гранаты/projectiles/explosions: bounded simulation, LOS/distance damage,
  physics impulses через существующий backend. Не начинать новый solver.

**Gate:** выбранные оригинальные оружие/защита/лекарство/перки меняют реальные
результаты, tests покрывают формулы и round-trip persistence.

## 10. G6 — взаимодействия и услуги

- Контейнеры/трупы: authored inventory, transfer/stacking, encumbrance,
  persistence и отсутствие refill/duplicate items по reload.
- Barter: реальная передача предметов и caps, стоимость/условия торговца,
  атомарный commit/cancel сделки. Показ количества крышек — не торговля.
- Services: доступные по данным лечение/ремонт/спальные места; реальные цены,
  эффекты и ограничения. Не плодить шаблонные кнопки без backend.
- Doors/locks/keys, terminal records и scripted activation. Lockpicking/hacking
  как работающие механики с последствиями/сохранениями, не обход замков через UI.
- Ownership/theft/crime, sneak/detection и реакция свидетелей в scoped объёме;
  не считать все лежащие предметы бесхозными.
- Time, wait/sleep, clock-driven effects/packages и безопасное продвижение
  persistent simulation без выполнения тысяч подробных кадров в цикле.
- Crafting/repair recipes и VATS — явные отдельные подэтапы базовой FNV
  совместимости. Реальные resource/AP costs, hit resolution и state changes;
  не закрывать статической картинкой интерфейса. Порядок уточнить по G0 dependencies.

**Gate:** покупка/продажа/услуга/lock-terminal interaction работают end-to-end
и не ломают inventory, quests, time или saves после отмены/повторной загрузки.

## 11. G7 — общий игровой сценарий и производительность

Итоговый Goodsprings route:

```text
original dialogue → original quest objective → выход/переход
→ NPC package/combat → item/effect/loot → objective completion
→ dialogue result/reward → barter/service → save/load → продолжение
```

- Никакой ручной правки JSON/quest stage во время приёмки.
- Все gates отдельно: host/data, original parity, Azahar, аппаратная New 3DS.
- Сравнение с original captures по состоянию/событиям важнее красивого общего
  скриншота. Использовать differential tests: variables, stages, inventories,
  conditions, enabled refs, package transitions и command traces.
- Выделить budget simulation/VM/AI/navigation/UI отдельно от render/physics.
  Измерять avg/p95/p99/worst frame, инструкции/активные scripts/queue lengths,
  активных NPC, path jobs и RAM. Не обещать 30 FPS по emulator timings.
- Контролировать activation spikes, повторные переходы, save bloat, queue growth.
  Пулы не должны молча терять quest events или references при переполнении.
- Нет Python/cloud dependency в shipped gameplay. AI используется для разработки,
  не как источник решений NPC/quest logic во время игры.
- Прогон не менее 30 минут с repeated cell/door transitions, боями, UI и saves.
  При недоступности аппаратной проверки оставить pending, не выдумывать результат.

## 12. Реализация небольшими завершёнными этапами

1. **G0 + лицензии + ADR:** actual audit, original dependency inventory, выбранный reuse.
2. **G1/G2 foundation:** shared state/conditions/events/persistence + working VM/host.
3. **G3 vertical slice:** первый оригинальный квест/диалог, затем второй без
   переписывания нового runtime под каждый quest.
4. **G4/G5:** необходимые AI/combat/items/effects/progression, с переиспользованием
   существующего и без конкурирующей работы над physics/renderer.
5. **G6:** услуги и интеракции, затем named gates VATS/crafting/etc.
6. **G7:** интеграция, аппаратные budgets и release.

Зависимости из G0 могут потребовать часть G4/G5 раньше G3. Перестановку объяснить
конкретным original quest blocker, не бесконечным добавлением новых features.

Каждая поставка: исходники/tests, versioned data, matching ELF/map/3dsx,
playable demo route, known unsupported list и следующая точка продолжения.
Не объявлять «все базовые механики» после одного prototype VM.

## 13. Обязательные отчёты

- `GAMEPLAY-MATRIX.md`: imported/implemented/wired/saved/tested/parity по механикам.
- `UPSTREAM-GAMEPLAY.md`: pinned sources, licenses, что действительно reused.
- `SCRIPT-COVERAGE.json`: decoded/runnable/unsupported по units/commands;
  частотное покрытие отдельно от complete quest compatibility.
- `GOODSPRINGS-SLICE.md` (либо согласованное имя): original records/начальное
  состояние, маршрут, checkpoints и наблюдаемые результаты.
- `PARITY-REPORT.md`: original vs CELite, failures/known hypotheses.
- `PERFORMANCE.md`: workload/settings/target metrics, hardware отдельно.
- `RESUME.md`: завершённые этапы, blockers и следующая конкретная задача.

Оригинальные игровые данные, captures и частные пути не коммитить. Эталоны не
перезаписывать автоматически из candidate. Обновлять HANDOFF и соответствующие
канонические docs только по фактически реализованным и проверенным возможностям.
