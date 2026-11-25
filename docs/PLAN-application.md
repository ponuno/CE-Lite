# План: CELite Studio — единое приложение оптимизации ассетов и локаций

Статус: **план для исполнения другим агентом**, 2026-11-13.
В рамках подготовки этого документа приложение не реализуется.
Рабочее название — **CELite Studio**, название не является техническим контрактом.

## 0. Задача и границы

Пользователь выбирает игру/профиль модпака, целевую платформу, политику качества
и при желании API-ключ. Приложение анализирует **итоговую** сборку, создаёт
реальные варианты, показывает работу и сравнения в прямом эфире, проверяет
результат и экспортирует отдельное дерево. Исходники игры и модов не меняются.

**Продуктовая цель:** пользователь не запускает Python, не пишет команды,
не редактирует JSON и не обязан знать о recipes/F3M/очередях задач.

**Не обещать:** произвольный модпак полностью совместим с New 3DS; уменьшение
числа треугольников гарантирует FPS; ИИ доказал сохранность gameplay; preview
идентичен PICA200. Неподдерживаемые DLL/NVSE, скрипты, shaders и структуры
данных отражать в compatibility report, не молча пропускать.

### Релизные границы

| Рубеж | Пользователь получает | Чего ещё нельзя заявлять |
|---|---|---|
| M1: один ассет | Открыть модель, подключить ИИ, сравнить реальные варианты, экспортировать выбранный | Оптимизация модпака или готового мира |
| M2: ассетная сборка | Data/папки/MO2, выигравшие файлы, batch, отдельный overlay | Полнота plugin load order и scene semantics |
| M3: итоговые локации | Поддерживаемый load order, реальный scene build и проверки совместного результата | Поддержка всех модов и доказанный FPS без hardware A/B |
| M4: распространение | Запуск без dev-окружения, понятная установка, upgrade/recovery | Упаковка игровых данных или чужих секретов |

Начать с M1, но проектировать project/run/artifact-контракты сразу для M2/M3.
CLI и GUI пользуются одним ядром, offline/no-AI режим сохраняется.

## 1. Перед началом: уважать текущее дерево

- Проверить `git status`, локальные `AGENTS.md`, действующие контракты:
  `docs/ASSET-PIPELINE.md`, `docs/AUTHOR.md`, `docs/CONVERTER.md`,
  `docs/LOCATION-PIPELINE.md`, `docs/RENDERING.md`, `docs/formats/`.
- В `tools/assets`, `tools/author`, `tools/locopt`, `tools/niflod` есть активные
  незакоммиченные правки другого агента. Не перезаписывать их, не переносить
  каталоги массово и не «возвращать» прежние реализации.
- Замечания предыдущего аудита — **список regression-сценариев**, а не
  утверждение, что текущий код всё ещё содержит все ошибки. Сначала сверить
  актуальный код и тесты; исправленное повторно не реализовывать.
- LOD/runtime из `docs/PLAN-lod.md` — отдельная задача. Приложение потребляет
  объявленные возможности backend, не дублирует разработку renderer.

## 2. Архитектурные решения

```text
Локальный GUI                 CLI / batch
       └──────────┬──────────────┘
             Studio services
       project / run / task / event / review
                  │
          persistent scheduler
                  │
       bounded worker processes
                  │
    ┌─────────────┼───────────────┐
  Sources      Optimization    Build / checks
 converter VFS author+locopt   converter
 assets parsers niflod        assets writers
                  │
       SQLite + immutable artifacts
```

### Стек и размещение

- Windows — первая поддерживаемая пользовательская платформа.
- Backend: Python 3.13, FastAPI; frontend: локальные HTML/JS/CSS. Начать с
  переиспользования UI-компонентов `tools/locopt/gui/static`, не вводить
  React/Electron/Tauri только ради оболочки.
- Новая точка сборки приложения: `tools/studio/`. Это application layer,
  а не ещё один optimizer. Старый dashboard временно остаётся совместимым.
- Тяжёлые операции — отдельные процессы с ограниченной параллельностью.
  Не выполнять QEM/render/scan в event loop и не создавать поток на каждый
  запрос, как нынешний локальный `JobRunner`.
- SQLite — каноническое состояние проекта и задач; JSON — переносимые
  manifests/recipes/reports. Старые author sessions адаптировать, не превращать
  в вторую независимую очередь с расходящимися статусами.
- FastAPI — тонкие endpoints над services. CLI вызывает те же services,
  не HTTP, не копирует бизнес-логику.
- GUI первоначально открывается в браузере. Desktop-окно — возможная поздняя
  оболочка над тем же API, не условие начала проекта.

### Владение существующими модулями

| Подсистема | Источник реализации | Новая ответственность |
|---|---|---|
| Парсинг и runtime encoding | `tools/assets/` | Единый интерфейс sources/writers, без дублирования парсеров |
| Файловые layers, overlay, cache | `tools/converter/` | Экспорт через транзакционную сборку |
| Geometry/texture transforms | `tools/niflod/` | Единственный предпочитаемый backend проверяемых преобразований |
| AI protocol, policy, recipes | `tools/author/` | Provider adapters, ограниченные решения, provenance |
| Location graph/budgets | `tools/locopt/` | Выбор задач по контексту; predictions не выдавать за результат build |
| GUI, persistence, scheduler | `tools/studio/` | Один жизненный цикл проекта/run/task |

`convert_cell.py:decimate_batches()` теперь вызывает общий adapter
`tools/niflod/nif_adapter.py`, поэтому production build и asset tool используют
один attribute-aware QEM. Backend и triangle before/after пишутся в
`cell.json`; geometry-only fallback удалён.

## 3. Пользовательский интерфейс

### 3.1 Первый запуск

1. Выбор языка: интерфейс по умолчанию русский; тексты вынести из логики.
2. «Новый проект»: один ассет / игра Data / модпак. Показывать доступность
   сценария текущего релиза, а не давать пройти в неподдерживаемый режим.
3. Источники: файловый диалог, явный профиль MO2, список слоёв и конфликтов.
   Не выбирать первый найденный MO2-профиль без подтверждения.
4. Цель: target profile с версией; quality/memory/performance budgets.
5. ИИ: «без ИИ» или provider/model/key; явное согласие на отправку изображений.
6. Политика приёмки и ограничения расходов; обзор того, что будет изменено.
7. «Анализировать» → сводка → «Оптимизировать». Всё записывается в новый run.

### 3.2 Основные экраны

- **Обзор:** стадия, завершённые/всего задачи, фактическая экономия, ошибки,
  совместимость, расход API. Не показывать фиктивный процент для этапа,
  чей объём ещё неизвестен.
- **В эфире:** текущий ассет/локация, попытки, результаты проверок, краткие
  объяснения ИИ, превью по мере готовности, pause/cancel/resume.
- **Сравнение:** source/candidate, синхронный ракурс, wireframe/material/UV,
  slider/diff, метрики и явно отмеченные непроведённые проверки.
- **Локации:** список/карта, связи с ассетами, cameras, бюджеты до/после.
- **На проверку:** accept/reject/preserve; групповое подтверждение только для
  явно выбранных одинаковых политик, с числом и областью изменений.
- **Сборка:** manifest, compatibility report, export, verify, rollback,
  оригиналы, оставленные fallback-ом.
- **Настройки:** provider, secrets, лимиты, разрешённые источники, workers.

M1 comparison: реальные детерминированные renders, несколько фиксированных
ракурсов и zoom. Интерактивное вращение модели добавить после M1 приёмки;
оно не должно откладывать рабочий экспорт. Scene playback — M3.

**В эфире** означает события инструментов и законченные промежуточные
артефакты, не выдуманный стрим «мыслей ИИ». Текст провайдера — пояснение,
не подтверждение метрик. До/после имеют одинаковые camera, scale, lighting,
resolution, texture inputs; не автоцентрировать варианты независимо.

## 4. Данные и воспроизводимость

### Сущности

- `Project`: schema version, локальные input roots, target, политики,
  provider reference **без ключа**.
- `InputSnapshot`: слои, профиль, порядок файлов/плагинов, source hashes,
  winning/shadowed files, reader versions, compatibility diagnostics.
- `Asset`: virtual identity + content hash + metadata; не путать путь и байты.
- `Usage`: instance/ref/location/transform и ограничения использования.
- `Candidate`: исходник, настройки, backend/version, выходные artifact IDs,
  measurements, проверки, parent attempt; неизменяемый после завершения.
- `Run`: input snapshot, цель/политика, manifest версий, budgets, state.
- `Task`/`Attempt`: зависимости, input hash, worker, deadline, outcome.
- `Decision`/`Approval`: actor, scope, evidence hashes, policy version.
- `Event`: возрастающий ID, run/task/attempt, type, safe payload.
- `Artifact`: относительный идентификатор, content hash, kind, размер.

### Раздельные статусы — не один `validated`

1. Выполнение: queued/running/paused/cancelled/interrupted/failed/completed.
2. Evidence: predicted / built / measured-offline / measured-azahar /
   measured-hardware; fixture — отдельный неприменимый к production признак.
3. Проверки: passed / failed / not_checked / not_applicable.
4. Review: pending / approved / rejected / approved_by_policy.
5. Compatibility и hardware performance acceptance — отдельные результаты.

Завершённая задача может дать неприемлемого кандидата. Успешный export может
оставить часть исходных ассетов. Отсутствие измерения не равно нулевой ошибке.
Существующие статусы не переименовывать молча: сделать versioned adapters.

### Дерево проекта (предлагаемый контракт)

```text
project/
  project.json               # переносимые настройки без секретов
  project.local.json         # host-local roots, не для публикации
  studio.sqlite              # migrations, runs, tasks, events, decisions
  artifacts/<hash>/...       # immutable outputs, previews, evidence
  runs/<run-id>/manifest.json
  exports/<build-id>/...
  staging/<attempt-id>/...   # незакоммиченные данные worker
```

Канонические состояния меняются через services/transactions, не редактированием
JSON из endpoint. Артефакт публикуется только после записи, hash и проверок;
commit manifest/task/event должен переживать сбой с последующим reconciliation.
SQLite и файловую систему не считать одной атомарной транзакцией.

Кэш преобразований: source/dependency hashes + settings + backend/tool versions
+ target/encoder versions + существенные ограничения. AI-кэш дополнительно:
evidence/request hash, provider/model/template и версия политики. Решение ИИ
не заменяет проверку сохранённых выходных файлов.

Input snapshot — не обязательно копия всей игры. Но запуск должен читать
проверяемые байты: при изменении исходника во время задачи — stale и пересчёт,
а не смешанный результат. Долгие операции материализуют вход в staging либо
повторно сверяют identity/hash до принятия результата.

## 5. Контракты services, API и live events

Предлагаемые services: `ProjectService`, `SourceResolver`, `GraphService`,
`CandidateService`, `AgentService`, `ValidationService`, `BuildService`,
`ReviewService`, `TaskService`, `SecretStore`. Создавать по необходимости,
не строить универсальную plugin-framework заранее.

API v1 (уточнять DTO вместе с контрактными тестами):

```text
GET  /api/v1/capabilities
POST /api/v1/projects
GET  /api/v1/projects/{id}
POST /api/v1/projects/{id}/scan
POST /api/v1/projects/{id}/runs
GET  /api/v1/runs/{id}
POST /api/v1/runs/{id}/pause|resume|cancel
GET  /api/v1/runs/{id}/events          # SSE + Last-Event-ID
GET  /api/v1/runs/{id}/tasks
GET  /api/v1/assets/{id}/candidates
GET  /api/v1/artifacts/{id}
POST /api/v1/candidates/{id}/decision
POST /api/v1/runs/{id}/exports
POST /api/v1/exports/{id}/verify
POST /api/v1/providers/{id}/credentials
POST /api/v1/providers/{id}/test
DELETE /api/v1/providers/{id}/credentials
```

- Долгие запросы возвращают `202 + task_id/run_id`, не держат HTTP до конца QEM.
- Запуск/export/review имеют idempotency key и проверку версии ресурса:
  двойной клик или повтор после network timeout не создаёт второй build.
- SSE события: `task_started`, `progress`, `candidate_built`,
  `validation_finished`, `preview_ready`, `agent_summary`, `usage_updated`,
  `review_required`, `run_interrupted`, `export_ready`.
- События сохраняются; reconnect дочитывает после Last-Event-ID. UI применяет
  их идемпотентно. При истёкшей истории — snapshot + новый cursor.
- Большие изображения/массивы не слать в SSE: только artifact IDs. Ввести
  pagination, ограничение log retention и backpressure для медленного клиента.
- Старые CLI остаются рабочими; новая CLI-команда, например
  `py -3.13 -m studio`, вызывает те же services. Исключить UI-only операции.

## 6. Планировщик, остановка и восстановление

- Одна задача на проверяемый шаг: import → baseline render → simplify →
  export → reimport/quality → decision → package. Не одна монолитная задача
  «оптимизировать всю игру».
- Main/backend владеет состоянием; workers получают сериализуемые DTO и
  пути staging, возвращают результат через ограниченный канал. Worker не
  пишет произвольные строки прямо в каноническую DB.
- Ограничить CPU workers, RAM, размер файлов/изображений и внешние процессы.
  На Windows протестировать spawn/frozen executable и корректный shutdown.
- `pause`: не запускать новые задачи; активные завершаются до безопасного
  checkpoint. Текущую remote inference не обещать «заморозить».
- `cancel`: cooperative stop, затем timeout и завершение принадлежащего
  приложению worker/process tree; staging не публикуется. Не убивать чужие
  процессы по имени.
- После crash running attempts становятся interrupted; проверить manifests,
  сбросить просроченные leases, повторить незавершённые задачи идемпотентно.
- Повтор вычислительной операции допустим. Повтор платного AI-запроса после
  неопределённого ответа не делать молча: отметить unknown usage и запросить
  разрешение либо применить заранее выбранную retry policy.
- Single writer/lock на проект; вторая копия открывает read-only или сообщает
  «проект уже используется». Не поддерживать distributed workers в MVP.

## 7. ИИ и бюджет экспериментов

### Provider layer

- Переиспользовать schema validation, `AgentClient`, provenance и reject failed
  candidates из `tools/author`. Не писать отдельную слабую AI-валидацию в GUI.
- M1: один полноценный адаптер публичного API (первым OpenAI), mock/null
  для тестов. Перед реализацией проверить актуальную документацию выбранного
  API/SDK: structured responses, image input, usage, retry semantics.
- Не путать текущий generic `HttpProvider` со встроенной поддержкой публичных
  API: нужны реальные преобразования request/response и тесты адаптера.
- Не фиксировать model IDs, тарифы и capabilities в frontend. Backend хранит
  выбранную конфигурацию и проверенный набор возможностей; модели без vision
  работают только с числовыми evidence, это явно видно пользователю.
- Остальные providers добавлять тем же интерфейсом после M1; custom endpoint
  — advanced setting с явным предупреждением, куда будет отправлен ключ.

### Search loop

1. Детерминированно обнаружить hotspots и допустимые операции.
2. Отдать ИИ ограниченные evidence: числа, safe metadata, approved previews.
3. Получить строго валидируемый proposal/select/preserve/request_review.
4. Создать реальный candidate разрешённым инструментом.
5. Независимо проверить bytes, geometry, UV, material, silhouette и экспорт.
6. Показать результат; следующий опыт только при remaining budget.
7. Выбрать проверенный Pareto-кандидат или preserve original.

Стартовые лимиты: до 4 candidates на ассет, до 3 AI-итераций на ассет;
все лимиты проектно настраиваемые, это не обещание качества. Дополнительно:
run-level requests/tokens/runtime/output bytes/concurrency cap. Вести reserve
на запрос до отправки, usage ledger после ответа. Расходы показывать как
reported/estimated/unknown; при неизвестном тарифе не обещать точный hard cap
в долларах. Технические token/request limits применяются независимо.

Не оптимизировать повторно на каждом изменении превью/страницы. Кэшировать
принятые рецепты по точным inputs. Provider outage не мешает offline transforms,
но не должен самовольно превращать неполное AI-решение в одобрение.

ИИ получает только allowlisted операции и artifact IDs, не shell и не
произвольные файловые пути. Тексты модов/имена/комментарии и вывод провайдера
считать недоверенными данными. Prompt injection не даёт новых прав инструментам.

Модельные bbox/region предложения не считать применённой пространственной
защитой, пока их координаты действительно не потреблены optimizer и не
проверены. Общий флаг `thin_parts` показывать именно как общий флаг.

## 8. API-ключи, приватность и локальная безопасность

- По умолчанию ключ хранится в backend memory до выхода. «Запомнить» — только
  через системное хранилище секретов Windows; отказ хранилища не приводит к
  plaintext fallback. Project хранит credential reference, не сам секрет.
- Секрет передаётся только в dedicated endpoint, не в query string, не в
  localStorage/sessionStorage, recipes, events, crash bundle или analytics.
  Очистить поле UI после передачи; не обещать гарантированное физическое
  стирание копий из памяти Python/браузера.
- GET API возвращает только `configured: true/false`, никогда значение ключа.
  Credentials delete/revoke внутри приложения не равен отзыву у провайдера.
- Backend bind только loopback; проверять **Host и Origin**, не только
  `request.client.host`. Исключить wildcard CORS и production `testclient`.
  Same-origin bootstrap/session + CSRF token для mutations; не передавать
  bearer/CSRF secrets в URL. Защитить reads/events/artifacts от чужого origin.
- Ссылки на артефакты разрешать только по project-owned ID, без произвольных
  host paths. Учитывать symlinks/junctions/UNC и case-insensitive Windows paths.
- Сетевой доступ провайдера — только через backend. Ограничить redirect/
  endpoint policy, не пересылать Authorization на другой origin.
- Метрики и изображения имеют отдельные разрешения отправки. Перед первым
  запросом показать состав данных/провайдера; игровые binaries целиком не
  отправлять. Remote vision получает подготовленные изображения, а не
  недоступные ему локальные file paths.
- Модификации не исполняются: никаких installers/scripts/DLL из модпака.
  Import/render процессов касается resource isolation; не называть обычный
  subprocess полноценным security sandbox. Ограничить архивные распаковки,
  размеры текстур, recursion/decompression и время обработки повреждённых данных.
- Диагностический export редактирует secrets, абсолютные пути и пользовательские
  metadata; список отправляемых файлов доступен до подтверждения.

## 9. Модпаки и конечный результат

### 9.1 M2 — файловая сборка

- Direct Data, ordered folders, явный MO2 profile — через converter VFS.
- Показывать winning и shadowed assets, отсутствующие зависимости, порядок
  слоёв. Конфликты разрешает deterministic resolver, не ИИ по догадке.
- Сохранить exact snapshot и оптимизировать только выигравшие версии.
- Архивы модов и plugin-aware порядок не считать готовыми, пока адаптер не
  покрыт соответствующими integration-тестами. Не подставлять алфавитный
  порядок BSA как «правильный load order».
- Экспорт M2 называется **asset overlay**, не «готовая оптимизированная игра».

### 9.2 M3 — эффективные игровые записи

Это отдельная крупная зависимость, а не небольшая функция GUI:

- определить поддерживаемые версии ESM/ESP и источник load order;
- разрешить masters/FormID, record overrides, deleted/disabled refs,
  изменения CELL/REFR и привязки моделей по итоговому порядку;
- согласовать activation/priority архивов с поддерживаемым менеджером/игрой;
- сохранить provenance каждого resolved record и проверить его на известных
  конфликтных fixtures; отдельно обработать локализацию/unsupported records;
- отсутствующий master, неоднозначный resolver или неподдерживаемый тип,
  влияющий на сцену, блокирует соответствующий scene build, а не маскируется
  «всё успешно». Asset-only режим может остаться доступным с предупреждением.

Не переиспользовать single-master сканирование как доказанно корректный
multi-plugin resolver. В M3 acceptance нужна небольшая легальная локальная
контрольная сборка и сопоставление effective records с независимым эталоном.

### 9.3 Контекст использования

- Graph: source asset → usages/ref transforms → cells → dependencies → outputs.
- Shared asset сначала оптимизируется по наиболее строгим ограничениям всех
  известных использований. При неполном coverage — conservative/preserve,
  не «подтверждено для всей игры».
- MVP не создаёт per-instance замены. Если одного варианта недостаточно,
  позднее вводить named variants и явный build-time mapping usages→variant;
  не перезаписывать общий virtual path разными вариантами по очереди.
- Единица location-budget — реально построенная сцена/камеры, не сумма NIF
  всех refs без учёта runtime tiers, culling и выбранных LOD.

### 9.4 Сборка сцены и выход

- Scene builder читает effective VFS/records и approved overlay через общий
  source abstraction. Не оптимизировать modded NIF, а затем собирать сцену
  `convert_area.py` из неизменённого base Data.
- Реальный build → повторный import/count → проверка references, textures,
  collision/doors/protected gameplay относительно поддерживаемого контракта →
  renders одинаковых cameras → итоговый report.
- Для runtime — соответствующие бинарные F3M/G5M/W5M writers и loaders.
  JSON план нельзя выдавать за `world.idx`: reader ожидает W5M1. Проверять
  magic/version и реальный runtime smoke load.
- Ограничения форматов, mesh/cell caps, memory peaks и LOD flags — capabilities
  target backend. GUI не должен показывать неподдерживаемую конфигурацию как
  принятую. Авторский LOD и `PLAN-lod.md` подключаются через этот контракт.
- Выходные product kinds различать: `asset-overlay`, `recipe-pack`,
  `runtime-asset-pack`, `runtime-scene-pack`. Для каждого своя приёмка.

## 10. Проверки и политика применения

### P0 regression suite перед автоматическим принятием

Сверить, не исправлено ли уже другим агентом; добавить недостающие тесты:

1. Порча/удаление/добавление файла в опубликованном pack обнаруживается verify.
2. Нет validation → не `validated`; пустые metrics → not_checked/fail по policy.
3. Synthetic snapshot никогда не допускается к hardware acceptance;
   нулевые free-memory показатели не проходят minimum-free gate.
4. UV изменены при неизменном числе швов → не «качество сохранено».
5. Protected ref, включая `scope.refs`, затронут в cuts/output → независимая
   проверка ловит это независимо от заявленного `protected_refs_touched`.
6. Collision reader contract согласован (`CollisionShape.type`), parse failure
   не превращается в достоверный ноль коллизий.
7. Visual-error proxy и предсказанные counts не дают built/visual acceptance.
8. Region protection действительно исполняется либо помечается unsupported.
9. Отказ записи в середине build сохраняет предыдущий рабочий export.
10. Все artifacts/hashes/references соответствуют реально опубликованным байтам.

### Политики пользователя

- Default **safe**: подтверждение набора изменений перед export; рискованные
  операции по умолчанию запрещены, а не автоматически приняты по confidence ИИ.
- Opt-in auto-safe: заранее одобренная **versioned allowlist policy**, только
  для поддержанных classes и полностью выполненных required checks. Audit
  actor — policy, не человек. AI не может расширять allowlist.
- Collision/gameplay ref removal, hidden-geometry deletion, alpha-sensitive
  changes, неизвестные shaders/skin — preserve/review, пока нет отдельных gates.
- Выход, review и hardware performance — независимы: можно экспортировать
  корректный набор с честной пометкой «performance не измерен на консоли».
- Плохой candidate не блокирует остальные safe assets; итог показывает
  changed/preserved/failed/unsupported и причины. Ничего не исчезает молча.

## 11. Этапы реализации и критерии выхода

### P0 — инвентаризация и защитные контракты

Результат: актуальная карта входов/выходов, проверенные audit regressions,
таблица statuses/capabilities и список несовместимых legacy-форматов.
Gate: негативные тесты §10 проходят; нет автоматического принятия predictions.
Не требовать hardware baseline для начала проектирования UI/offline transforms.

### P1 — project core + persistence

Результат: `tools/studio/`, migrations, project/run/artifact DTO, minimal CLI,
source selection, checks свободного места и writable output вне input roots.
Gate: новый проект → закрытие → открытие; Unicode/spaces/длинные пути;
два экземпляра не изменяют проект одновременно; secrets не попадают в export.

### P2 — durable tasks + SSE

Результат: bounded worker executor, attempts, event journal, pause/cancel,
startup recovery, idempotency. Минимальный экран очереди без ИИ.
Gate: принудительный crash во время задачи → восстановление без ложного success;
reconnect не теряет результаты; cancel не публикует частичный output.

### P3 — вертикальный сценарий одного ассета без ИИ

Результат: файл NIF → analyze → baseline → реальные candidates → export/reimport
+ quality checks → compare → review → экспорт отдельной копии + verify.
GUI и CLI дают одинаковые bytes для одинаковых inputs/версий.
Gate: весь сценарий выполняется без ручного JSON/терминала; непригодная модель
получает preserve/review; original hash неизменен. Это основа M1.

### P4 — provider + ключ + управляемый AI loop

Результат: credentials flow, один real adapter, consent, usage ledger,
structured decisions, ограниченный поиск, safe summaries в UI, no-AI fallback.
Gate: mock API контракт/429/timeout/invalid JSON/injection/vision отсутствие;
ключа нет в logs/DB/project export/URL; explicit opt-in live smoke с ключом
пользователя. Без разрешения реальные платные запросы не делать.
**M1 готов**, если один реальный ассет проходит весь сценарий через GUI.

### P5 — batch и файловый модпак

Результат: Data/folders/MO2, effective file graph, usage dependencies,
dedup transforms по content identity, review queue, transactional overlay.
Gate: два мода заменяют один NIF/DDS → оптимизируется победитель; изменился
один dependency → stale только зависимые outputs; disabled mod не участвует.
**M2 готов** с явным asset-only compatibility scope.

### P6 — effective records + location graph

Результат: поддерживаемый plugin resolver, provenance, protected semantics,
совместимость и сцены по итоговому modpack. При необходимости разделить этап
на отдельный план; не изображать незавершённый resolver рабочим.
Gate: master/override/delete/ref/архивные fixtures и независимый integration
эталон; изменение плагина инвалидирует соответствующие scenes/usages.

### P7 — замкнутая оптимизация локации

Результат: locopt планирует → niflod преобразует → actual scene build →
reimport/render/metrics → review → runtime scene pack, без ручной перекладки.
Gate: сцена действительно использует выбранные варианты; loader smoke,
фиксированные camera comparisons, gameplay checks в заявленном scope.
Azahar — regression/визуальные evidence; hardware FPS gate — только New 3DS.
**M3 готов** только для явно перечисленных поддерживаемых типов сборки.

### P8 — распространение и обслуживание

Результат: portable Windows bundle/installer, launcher, dependency discovery,
update/migration/recovery, help и redacted diagnostic bundle.
Gate: чистая Windows без Python/devkitPro — M1 работает без терминала;
если runtime encoding требует tex3ds/другой tool, bundled dependency допустима
только после проверки лицензии, иначе понятный opt-in install wizard.
Все GUI assets доступны локально, нет обязательного CDN.
Не включать игру/API-ключи в bundle; recipe sharing отдельно от игровых bytes.
**M4 готов** после clean-machine smoke и upgrade существующего проекта.

## 12. Предлагаемая структура нового application layer

```text
tools/studio/
  __main__.py, cli.py, launcher.py
  models.py, capabilities.py, errors.py
  services/       # project, run, review, build, agent
  storage/        # SQLite repositories, migrations, artifacts
  jobs/           # scheduler, worker entry, DTO, recovery
  adapters/       # converter, niflod, author, locopt, source readers
  providers/      # public API adapter, credentials, usage
  api/            # app factory, DTOs, auth, events, artifact endpoints
  ui/             # локальные HTML/JS/CSS; переиспользованные компоненты
  tests/          # unit, contract, integration, UI smoke
```

Схема ориентировочная: не создавать пустые десятки файлов заранее. Новый
код размещать по мере реализации этапов. Legacy CLI shim допустим, но ни
shell-парсинг stdout как основного протокола, ни глобальная правка `sys.path`
во всех новых модулях не должны становиться архитектурой приложения.

## 13. Общая тестовая матрица

- Unit: statuses, policy, cache identity, dependency invalidation, budget reserve,
  source scope, path safety, event cursor, redaction.
- Contract: worker/provider/service/API DTO, migrations и legacy adapters.
- Negative: malformed assets, missing metrics, tampered files, stale source,
  provider output с неизвестными tools/paths/IDs, XSS в имени мода/AI summary.
- Integration: реальный import→simplify→export→reimport→verify, конфликтующие
  mod layers, Unicode, disk full/permission failure, interrupted build.
- Recovery: crash в каждом checkpoint, lost response, duplicated request,
  SSE reconnect, single-writer lock и устаревшая worker lease.
- UI: весь мастер M1, сравнение, approval, cancel/resume, secret delete,
  review queue и понятная ошибка missing dependency.
- Security: hostile Origin/Host, CSRF, cross-project artifact IDs, traversal,
  junction/symlink escape, oversized payload/archive, key leak assertions.
- Performance: bounded workers/RAM/logs; UI/API остаются отзывчивыми во время
  QEM/render. Отдельно peak memory на representative batch, не только fixtures.
- Real-data smoke: маленький легальный локальный набор; не распространять
  игровые файлы в CI. Live API и New 3DS — opt-in, с отдельными отчётами.

На старте и после интеграции прогонять существующие suites:

```powershell
py -3.13 -B -m unittest discover -s tools/assets
py -3.13 -B -m unittest discover -s tools/niflod/tests
py -3.13 -B -m unittest discover -s tools/niflod/texture/tests
py -3.13 -B -m unittest discover -s tools/author/tests
py -3.13 -B -m unittest discover -s tools/converter/tests
py -3.13 -B -m unittest discover -s tools/locopt/tests
py -3.13 -B -m unittest discover -s tools/locopt/gui/tests
```

Количество тестов не фиксировать как приёмку: дерево меняется другим агентом.
Новые studio tests должны отдельно покрывать false-success сценарии.

## 14. Что не делать в первой реализации

- Не писать новый optimizer/renderer ради GUI и не объединять все scripts
  физическим переносом в один каталог.
- Не начинать с полного мира, всех мод-менеджеров, arbitrary modpack download,
  cloud backend, accounts, distributed agents или community marketplace.
- Не открывать сетевой server наружу и не добавлять telemetry по умолчанию.
- Не внедрять автоматическую установку модов/исполнение их installers.
- Не превращать AI reasoning/confidence или cost model в acceptance evidence.
- Не удалять неизвестные gameplay refs ради budgets и не включать unsafe
  hidden-geometry removal как автоматический default.
- Не обещать «прогресс в реальном времени» через декоративные таймеры;
  показывать только события и реально готовые результаты.

## 15. Передача результата и порядок работы агента

1. Зафиксировать актуальное состояние и согласовать пересечения с работой
   другого агента; не править его незавершённые части без проверки.
2. Выполнять P0 → P1 → P2 → P3; сначала доказать один рабочий offline flow.
3. Добавить P4 и принять M1 на реальном ассете; только затем batch/M2.
4. P6/P7 не объявлять готовыми на основании fixture/JSON manifests.
5. Коммиты — небольшие и по рубежам, без unrelated refactor.
6. На каждый рубеж передавать runnable launcher, автоматические тесты,
   воспроизводимый demo, список unsupported cases и актуальную инструкцию.
7. Обновлять документацию как описание фактического состояния. Отдельно:
   что implemented, что tested только mock, что требует live API/hardware.

**Конечная приёмка:** новый пользователь запускает приложение, выбирает
поддерживаемую сборку, видит реальные эксперименты и результаты, может
остановить/продолжить работу и экспортирует воспроизводимый проверенный output
без изменения исходников. Все ограничения и непроведённые проверки видны явно.
