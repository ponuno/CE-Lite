# Новый план агенту: правильный мир с проверкой правил NVForever

Дата: 2026-11-14. Статус: **задание на реализацию и проверенную пересборку**.
При подготовке документа код не меняется, конвертация не запускается.

## 0. Приоритет и результат

Этот документ уточняет и заменяет порядок исполнения
`docs/PLAN-world-correct-rebuild.md`: перед массовой перепечкой обязательно
проверить обнаруженные расхождения с NVForever. Старые планы сохраняются как
контекст; `docs/PLAN-world-hardware-fixes.md` остаётся задачей стабильности.

Нужно получить расширенный Goodsprings с правильными placements и составом
видимых объектов, согласованными коллизиями, дверями и работающим full/LOD
переключением. Не компенсировать ошибки ручной перестановкой каждого предмета.

Scope: текущий `WastelandNV`, `gx=-22..-13`, `gy=-4..4`, связанные interiors.
Не расширять регион, не добавлять новую игровую механику. Текущих вернувшихся
NPC и работу агента физики сохранить; не отключать их для прохождения приёмки.

**Недостаточно:** скопировать формулу из чужого проекта, получить читаемый F3M,
увидеть один хороший кадр у spawn или прогнать tests на собственных же формулах.
Нужны независимые данные, воспроизводимые примеры и проверка после перемещения.

## 1. Исходные подозрения — не объявлять их уже доказанными причинами

При просмотре CELite и NVForever обнаружено:

1. CELite `tools/assets/convert_cell.py:ref_matrix()` применял к column vectors
   `Rz(z) × Ry(y) × Rx(x)`. NVForever `fnv-world/src/transform.rs` задаёт
   `Rx(-x) × Ry(-y) × Rz(-z)`. Это разные матрицы. Проверить basis/все соседние
   преобразования, прежде чем объявлять одну функцию единственной ошибкой.
2. NVForever специально различает XPRM editor/trigger primitives и обычные
   references с видимой base model. Наличие MODL само по себе недостаточно.
3. Есть отдельные исследования root-transform replacement/composition и SCOL.
   Нельзя без проверки умножать placement на все transforms корня модели.
4. Важны XESP enable-parent/opposite-state и deleted/initially-disabled.
   Даже правильная world matrix не исправляет лишний неактивный экземпляр.
5. Для loose items выбор world model может отличаться от MODL: сверить ARMO
   MOD2, WEAP MOD4 и fallbacks с исходными данными/наблюдениями.
6. В CELite есть отдельный подозрительный путь LOD→full: защита eye-cell от
   unload может препятствовать её upgrade. Это runtime-проблема, не матрица.

Все пункты перепроверить по актуальному дереву: другие агенты меняют код.

## 2. NVForever: точная исследованная версия и лицензия

Repository: https://github.com/LootJunkieAzza/NVForever

При подготовке просмотрен commit:
`eab6a93b88e7fd2f476eb5e37ec54679fd107780`.
Использовать pinned ссылки ниже для воспроизводимого сравнения, не неявный main:

- [transform.rs](https://github.com/LootJunkieAzza/NVForever/blob/eab6a93b88e7fd2f476eb5e37ec54679fd107780/crates/fnv-world/src/transform.rs)
- [placed.rs](https://github.com/LootJunkieAzza/NVForever/blob/eab6a93b88e7fd2f476eb5e37ec54679fd107780/crates/fnv-world/src/placed.rs)
- [root_transform.rs](https://github.com/LootJunkieAzza/NVForever/blob/eab6a93b88e7fd2f476eb5e37ec54679fd107780/crates/fnv-world/examples/root_transform.rs)
- [scol_rotation.rs](https://github.com/LootJunkieAzza/NVForever/blob/eab6a93b88e7fd2f476eb5e37ec54679fd107780/crates/fnv-world/examples/scol_rotation.rs)
- [world.rs / enabled](https://github.com/LootJunkieAzza/NVForever/blob/eab6a93b88e7fd2f476eb5e37ec54679fd107780/engine/nvforever/src/world.rs)
- [world spec notes](https://github.com/LootJunkieAzza/NVForever/blob/eab6a93b88e7fd2f476eb5e37ec54679fd107780/docs/spec-notes/world.md)
- [physics spec notes](https://github.com/LootJunkieAzza/NVForever/blob/eab6a93b88e7fd2f476eb5e37ec54679fd107780/docs/spec-notes/physics.md)
- [parity-lab](https://github.com/LootJunkieAzza/NVForever/blob/eab6a93b88e7fd2f476eb5e37ec54679fd107780/parity-lab/README.md)
- [LEGAL.md](https://github.com/LootJunkieAzza/NVForever/blob/eab6a93b88e7fd2f476eb5e37ec54679fd107780/LEGAL.md)

### Заимствование

- NVForever указывает GPL-3.0-or-later для своего кода, schemas и документации.
  До копирования/адаптации определить совместимость и обязательства для CELite;
  отсутствие лицензии у собственного файла не означает свободную совместимость.
- Перевод Rust-функции на Python/C не считать способом снять лицензионные условия.
  Для заимствований вести upstream file/commit/лицензию и изменения, сохранять
  необходимые notices; не менять лицензию всего проекта без согласования.
- Можно сначала сделать собственные эксперименты на принадлежащих пользователю
  данных и сверить результаты по независимым форматным источникам. Не выдавать
  адаптацию чужого кода/тестов за независимо написанную реализацию.
- Не переносить Bevy/Rapier/Rust runtime целиком на 3DS ради этой задачи.
  Исследование правил на host не требует замены CELite renderer/solver.
- NVForever явно разделяет documented/observed/hypothesis. Сохранять это различие;
  чужой комментарий и tests не являются доказательством полной оригинальной parity.
- У проекта строгая clean-room contribution policy. Не отправлять им код или
  материалы из нашей decompilation-ветки как clean-room contribution.

Если licensing не позволяет выбранное заимствование без решения владельца,
записать blocker и продолжить независимые data/repro tests, не копировать тайком.

## 3. N0 — baseline, безопасность и эталон

1. Прочитать AGENTS/HANDOFF/форматы/планы выше, снять git status. Не reset/clean,
   не откатывать чужую физику/NPC/Studio и не подменять их исходники.
2. Зафиксировать source snapshot, game/master hashes и поддерживаемое начальное
   состояние мира. Без effective plugin resolver ограничиться честным vanilla
   scope, не считать file winners полноценным load order.
3. Создать новый output/audit-каталог. Старый мир, Game/Data, SD и saves read-only.
   Исследовательский checkout upstream держать отдельно и не исполнять неизвестные
   scripts без просмотра. Не отправлять игровые assets в сеть/ИИ.
4. Сохранить новый baseline с уже работающими NPC: matching ELF/map/3dsx,
   build ID, data manifest, режим и settings. Не символизировать dump чужим ELF.
5. Убедиться, что runtime пригоден для pilot: воспроизводимый heap crash лечить
   по hardware-fixes плану, преимущественно в Azahar. Перепечка не заменяет fix.
6. Выбрать 10–20 контрольных refs: yaw-only и X/Y rotations, nested root,
   SCOL, fence/gate, дом/дверь, slope rock, loose ARMO/WEAP, XPRM с MODL,
   disabled и enable-parent chain. Для каждого записать исходные данные.

**Gate:** воспроизводимый baseline и список проверяемых гипотез с конкретными IDs.

## 4. N1 — лаборатория transforms перед правкой production

### Эксперимент

- На host создать небольшой read-only audit tool: сравнивает current CELite
  placement и candidate conventions на **одних и тех же** references/моделях.
- Отдельно варьировать rotation order/sign, root replacement/composition,
  local part transforms. Не менять всё одновременно и не выбирать вариант по
  одному красивому кадру.
- Использовать метод SCOL: сравнить placements частей с узлами authored combined
  model. Проверить соответствие самих parts, root transforms и coordinate spaces;
  yaw-only cases не различают все возможные порядки вращения.
- Подсчитать matched/unmatched/misfit по моделям и refs. Исследовать исключения,
  а не удалить их из выборки ради стопроцентного совпадения.
- Для non-identity root провести отдельный тест: placement replaces root или
  composition? Различать position, rotation и scale; не обнулять всю hierarchy
  глобально на основании результата одной категории.
- Подтвердить несколько выбранных conventions видом оригинальной игры/GECK,
  trusted independent export или независимым data comparison. NVForever —
  дополнительный comparator, не единственный oracle.

### Внедрение

- После подтверждения — единый versioned transform resolver для visuals,
  static collision, props и door geometry. NPC/skeleton convention отдельно
  регрессионно проверить; не распространять reference правило на bone animation.
- Preserve world coordinates, reference/local pivot и body COM offsets.
  Один shared mesh не получает навсегда placement первого экземпляра.
- Добавить analytic tests для некоммутирующих rotations, scale, nested parts,
  negative/large coordinates и F3M round trip; expected values не генерировать
  той же самой функцией, которая тестируется.

**Gate:** принятое соглашение обосновано данными и документировано; проверены
контрольные rotated/nested refs, а не только identity cases у spawn.

## 5. N2 — правильная видимость и классификация references

- Ввести общий resolved scene manifest до mesh merging. На ref хранить IDs,
  source/version, owning world/cell, original placement, resolved matrix,
  state/причину, representation и provenance до output batch/instance.
- Разобрать XPRM. Editor primitive/trigger/room/portal не должен автоматически
  рисовать модель своего base. **Не отключать все XPRM collision:** invisible
  collision markers, gameplay triggers и room/occlusion volumes различаются.
  Для unsupported volumes — явный status, не видимый случайный предмет.
- Deleted/initially-disabled/XESP/opposite-state разобрать с явным порядком
  приоритетов и отдельными tests. У NVForever есть нюанс: при enable parent
  собственный Initially Disabled flag может не определять effective state;
  подтвердить поведение независимо, не просто AND всех флагов цепочки.
- Missing parents, chains/cycles и unresolved scripted state не трактовать как
  безусловно active. Выбрать documented conservative policy, сохранить reason.
  Depth cap чужой реализации не заменяет явную проверку циклов.
- Inactive refs сохраняют logical identity для будущего Enable, но не запекаются
  безусловно в static visuals/collision. Runtime overrides применяются согласованно.
- Для loose ARMO/WEAP проверить correct world-model fields, alternate textures,
  empty-field fallback и совпадение visual/physics model. Не заменять модель
  надетой на NPC брони моделью лежащего предмета.
- Persistent refs назначать по owning world и позиции, interiors — по owner,
  не по совпадающим XY. Избежать static/dynamic и SCOL/parts duplicates.
- Один resolver служит visual/collision/items/doors. Enabled visual не должен
  иметь disabled collider и наоборот. Состояния NPC не ломать побочным фильтром.

**Gate:** объяснены extra-object примеры; active/inactive/primitive/unsupported
разделены; state cases покрыты synthetic fixtures и примерами из master.

## 6. N3 — собственный небольшой parity harness

Взять за ориентир подход parity-lab, с соблюдением §2; не внедрять весь чужой
движок. Минимальный JSON contract и CLI для CELite:

1. **Keyed objects:** missing/extra/changed по stable ref ID.
2. **Transforms:** matrix, key world points, bounds, active state и reason.
3. **Physics/visual linkage:** collider/COM offsets, отсутствие duplicate copies.
4. **Frames:** matched camera/projection/resolution, landmarks/ROI и diff.
   Pixel-perfect compare разных renderers не обязательный критерий; SSIM не
   заменяет structural object correctness и может скрыть мелкий missing object.
5. **Sequences:** loaded tier/state/transforms после смены ячейки/двери.

Эталоны сохранять отдельно от автоматически пересоздаваемого output. Agent
не должен «исправлять» tests перезаписью goldens из своей ошибочной сборки.
Игровые captures/goldens остаются локальными, не попадают в Git.

**Gate:** harness демонстрирует failure старого поведения на конкретных cases
и pass исправленного; проверяет не только читаемость и self-consistency.

## 7. N4 — pilot и история LOD/streaming

Собрать `(-18,0)`, `(-19,0)`, `(-18,-1)`, нужное окружение и дом Дока.
Сохранить actual NPC/props, collisions, door transitions.

- Прогнать N3 и сравнить с исходным миром по landmarks/контрольным refs.
- Direct spawn в target cell против пешего прихода от Дока: одинаковая камера,
  world state и readiness. Логировать eye cell, stream center/target, file/tier,
  generations и queued upgrades. После прогрева состав/позиции одинаковые.
- Если loaded LOD под игроком не upgrading из-за eye-cell pin, сделать safe
  staged replacement. Не выгружать collision/ground из-под игрока и не оставлять
  GPU/physics dangling references после swap.
- Full/LOD модели должны иметь согласованный placement и pivot. Terrain LOD
  sink/seams исправлять отдельно, не смещая все здания и дороги по Z.
- Проверить четырёхсторонние/диагональные пересечения, возврат из interior,
  memory-pressure path и user crash locations в Azahar.
- Отдельно облегчить заведомо тяжёлые distant LOD (maize/vegetation), не удаляя
  full content. Стриминг/heap/performance fixes — по связанному плану.

**Gate:** pilot выглядит/располагается правильно и не зависит от маршрута;
runtime стабилен в исходных crash cases. До этого не запускать массовый bake.

## 8. N5 — пересборка всех ячеек и помещений

- Создать новый scene output. Старую геометрию после изменения transform/state
  semantics считать invalid. Не объединять old/new cells в финальный мир.
- Переиспользовать только проверенные independent caches (например texture
  content с тем же preset), не cache scenes по прежним path/mtime.
- Cache identity: source dependencies, tool/resolver/format versions, state policy,
  model selection, root/rotation convention, geometry/material/LOD/physics params.
- Full-detail — все **eligible active** refs без model/ref/cell-triangle caps.
  Inactive/unsupported records считать отдельно; не «включить всё» ради counts.
- Rebuild exterior + transitive reachable interiors, collision, props/characters,
  catalogs, all door links, LOD/far и final world index из одного snapshot.
- Версионировать контракт данных, если нужно. Кэш и output нельзя считать
  совместимыми только потому, что magic/format number остался прежним.
- Atomic unit journal/checkpoints, bounded retries, ресурсные лимиты и resume.
  Failed units не публикуются как passed. При недостатке времени — partial
  report и точная resume-команда, не сокращение scope молча.

## 9. N6 — финальная проверка и поставка

- Независимые readers/hashes всех файлов и dependencies. Ref→output provenance,
  zero unexplained duplicates/placements, отдельный unsupported-state список.
- Все supported in-scope doors разрешаются; landing/collision/visible door
  согласованы, boundary failures безопасны.
- Represetative cells по всему региону и interiors, не один кадр у spawn.
  Сверить также районы с rotated SCOL/non-identity roots/XPRM.
- Assets/converter/physics/character/save/world regression suites; current tests
  и новый parity harness. Числа tests — только реально запущенные.
- Azahar: повторить старые crash points, перемещения, interior return и длительный
  прогон. New 3DS: отдельный согласованный smoke и frame-time/SD/memory замеры.
  Emulator FPS не превращается в hardware performance claim.
- Передать новый набор и compatible runtime **парой**, с ELF/map/hash/build ID.
  На SD не выкладывать автоматически; объяснить migration/rollback/save compatibility.

Артефакты отчёта:

```text
UPSTREAM-NOTES.md       pinned sources, borrowed/independent, licensing
TRANSFORMS.md           candidates, experiments, accepted convention, misfits
resolved-scene.jsonl    IDs, states, transforms, representation/provenance
PARITY-REPORT.md/json   missing/extra/changed и image/sequence cases
BUILD-MANIFEST.json    input/tool/runtime/data versions и hashes
VALIDATION.md          data/visual/host/Azahar/New 3DS gates отдельно
PERFORMANCE.md         аппаратные показатели и ограничения
README-RUN-RU.md       что запускать, где проверять, как откатиться
RESUME.md              unfinished/blockers/checkpoint
```

Конечный ответ: какие **причины** подтвердились; что исправлено; что реально
заимствовано; где новый мир и compatible binary; какие исходные пользовательские
примеры проверены; что осталось unresolved. Нельзя обещать полное повторение
всех script-dependent состояний оригинальной игры при отсутствии этих систем.
