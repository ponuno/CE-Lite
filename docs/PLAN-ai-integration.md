# Задание агенту: полноценный ИИ-оптимизатор CELite Studio

Статус: **план реализации другим агентом**, 2026-11-13.
При подготовке плана приложение не изменяется.

## 0. Зачем это делается

Пользователю нужен не только алгоритмический optimizer с платным комментарием.
Нужен агент, который исследует игровые ассеты, видит результат, выбирает
доступные операции, запускает проверяемые эксперименты и улучшает результат.
Пользователь наблюдает работу в отдельном окне и контролирует бюджет/экспорт.

Целевой сценарий:

1. Выбрать установленную игру, Data, модпак или ранее созданный проект.
2. Подключить провайдера: API-ключ, разрешённый подписочный вход или local endpoint.
3. Выбрать модель, цель и бюджет, например «оптимизировать здания Goodsprings,
   сохранить вывески и силуэт, целевая платформа New 3DS».
4. Увидеть предложенный план и разрешить bounded autonomous run.
5. Наблюдать реальные tasks, картинки до/после, проверки, решения и расходы.
6. Одобрить результат, экспортировать отдельное дерево и проверить его.

**Не считать завершением:** новый dropdown провайдеров при прежнем `rank()`;
чат, который не запускает инструменты; заранее заданный sweep, выдаваемый за
решения агента; работа только с вручную распакованным NIF; mock вместо live
провайдера без явной маркировки; одно успешное открытие EXE вместо end-to-end.

Алгоритмы остаются исполнителями преобразований. ИИ управляет исследованием
и экспериментами, но не может выдумывать измерения или обходить policy gates.

## 1. Исходное состояние и границы изменений

Перед началом прочитать актуальные `AGENTS.md`, `docs/STUDIO.md`,
`docs/PLAN-application.md`, `docs/ASSET-PIPELINE.md`, `docs/AUTHOR.md`,
`docs/OPTIMIZATION-REPORT.md` и форматные контракты. Проверить `git status`;
не откатывать незакоммиченные изменения gameplay/renderer/других агентов.

На момент подготовки:

- `tools/studio/providers/base.py` описывает `ProviderConfig` и `Advisory`.
- `providers/openai.py` — text-only Responses adapter, без tools и изображений.
- `services/agents.py` напрямую создаёт OpenAI adapter и отклоняет другие IDs.
- `services/usage.py` содержит ledger/reservations, который нужно расширить,
  а не заменить счётчиком в памяти. Проверить учёт неизвестного расхода после
  crash/timeout: он не должен освобождать бюджет для бесконечных повторов.
- Pack читает BSA через VFS, но полноценное разрешение текстур для pack preview
  и agent loop отсутствовали. Актуальный код перепроверить перед изменениями.
- Desktop EXE, worker protocol, projects/tasks/artifacts/build/verify уже есть;
  переиспользовать их, сохранить CLI и deterministic no-AI режим.

Не переносить agent orchestration в JavaScript UI и не создавать вторую
очередь, альтернативную SQLite или отдельный exporter только для ИИ.

## 2. Подключения: расширяемый контракт вместо «любой токен подходит везде»

### 2.1 Матрица, обязательная до реализации

Для каждого подключения записать: provider/protocol, auth method, официальный
источник и дату проверки, доступность для CELite, ограничения регистрации,
модели, text/images/tools/streaming, billing/quotas, packaging prerequisites.
Разделять «реализовано», «проверено mock», «live проверено», «нужна регистрация»,
«запрещено/не поддерживается». Не включать нерабочие варианты как готовые.

Целевые семейства:

| Семейство | Требуемое направление интеграции |
|---|---|
| OpenAI | Нативный Responses adapter; API key; отдельно разрешённый ChatGPT-plan вход |
| Anthropic | Нативный Messages adapter; API key; подписочный вход только при разрешении |
| Google Gemini | Нативный adapter и документированные доступные способы auth |
| OpenAI-compatible | Настраиваемые base URL, protocol (Responses/Chat Completions), key и model |
| Aggregators / hosted endpoints | Профили поверх реально поддерживаемого протокола; без обещания одинаковых возможностей |
| Local | Ollama/LM Studio либо иной совместимый local endpoint, при необходимости без key |
| OpenCode Go | API key подписки, официальный Go endpoint, идентификация CELite и session header; проверить допустимость asset-agent workload |
| Дополнительные подписки | Только документированный разрешённый OAuth/SDK/CLI transport, отдельно для каждого сервиса |

Не связывать поддержку архитектуры только с этим списком брендов. Новый adapter
должен добавляться без переписывания orchestrator и project schema.

### 2.2 API key и подписка — разные способы входа

- В UI: «API-ключ», «Войти через сервис», «Локальный сервер / свой endpoint».
  Не просить пользователя добывать «ключ подписки», если сервис использует OAuth.
- Проверить применимость официальных механизмов к стороннему desktop-продукту,
  требуемые client IDs, scopes, app registration и условия распространения.
- Для OAuth: системный браузер, state, PKCE где требуется, ограниченный callback,
  отмена, timeout, refresh, logout/revoke и истечение токена. Не хранить client
  secret в desktop EXE как будто это конфиденциальный server secret.
- Не извлекать browser cookies, не копировать чужие auth stores и не использовать
  private endpoints или подмену официального клиента для обхода ограничений.
- Само наличие CLI/SDK не доказывает допустимость подписки в CELite. Если
  документированная интеграция требует разрешения — оформить blocker и API fallback.
- Если используется официальный external runner, запретить его встроенные shell/
  unrestricted file tools; он получает только CELite tool broker. Если ограничить
  полномочия нельзя, transport не проходит security gate.
- Подписку не называть unlimited/free. Показывать доступные quotas/reset и
  неизвестные значения, не придумывать остаток токенов.

Официальные материалы, прочитанные при подготовке (повторно проверить перед работой):

- [OpenAI Sign in with ChatGPT](https://developers.openai.com/siwc): использование
  ChatGPT-плана для eligible запросов в приложении; есть регистрация и отдельные
  требования к open-source app integration.
- [OpenAI Codex authentication](https://developers.openai.com/codex/auth/):
  разделяет subscription sign-in и usage-based API key; наличие доступа в Codex
  не является автоматическим разрешением произвольного API-запроса CELite.
- [Claude Agent SDK overview](https://platform.claude.com/docs/en/agent-sdk/overview):
  явно указывает необходимость предварительного разрешения для предоставления
  claude.ai login/rate limits в стороннем продукте; иначе использовать API auth.

Общая web search при подготовке была недоступна; ссылки выше прочитаны напрямую.
Возможности остальных сервисов этим документом не объявляются подтверждёнными.

### Уточнение пользователя: OpenCode Go

Если под «openGo» имеется в виду OpenCode Go, предусмотреть отдельный preset.
[Официальная документация](https://opencode.ai/docs/console/go) прочитана напрямую:
подписка выдаёт API key и предоставляет endpoints для сторонних клиентов.
Это subscription-backed API key, не OAuth и не ключ OpenAI.

- Перепроверить актуальные endpoints/model IDs и metadata перед реализацией.
  Не угадывать поддержку images/tool calls по имени модели.
- Передавать собственный `User-Agent`, например `CELiteStudio/<version>`,
  и стабильный `x-opencode-session` на разговор, не выдавать CELite за OpenCode.
- Условия описывают typical coding-agent traffic. Asset/vision optimization
  не объявлять автоматически разрешённым: проверить применимость и при
  неоднозначности запросить подтверждение сервиса до объявления поддержки.
- Разделять subscription allowance и платный fallback Extra Usage. Показывать
  риск дополнительного расхода и фактические returned usage/allowance; не
  переключаться на pay-as-you-go молча и не обещать серверный hard cap.
- Go preset проходит те же tests, security и live acceptance gates. В текущем
  приложении наличие одного OpenAI adapter ещё не означает поддержку Go key.

### 2.3 Provider-neutral runtime

Ввести registry и versioned contracts:

- `ConnectionProfile`: id, provider, protocol, base URL, auth reference, account
  metadata; несколько аккаунтов/endpoint одного провайдера без общей key slot.
- `ModelCapabilities`: context/output limits, images, tool calls, structured
  output, streaming, cancellation и достоверность/источник этих сведений.
- `AgentMessage`: text/image/tool call/tool result; provider-specific кодирование
  скрыто в adapter, IDs вызовов сохраняются корректно.
- `generate/stream`, model discovery, connection check, auth lifecycle,
  нормализованные errors и usage. Отсутствие model-list API не запрещает ручной ID.
- Раздельные роли planner/vision reviewer допускаются, но один способный model
  должен покрывать обычный сценарий. Смена connection/role требует согласия
  на нового получателя данных и отдельного учёта бюджета.
- Capability negotiation перед run: text-only не выдавать за visual review;
  unsupported image/tools/schema должны давать понятную ошибку или явно
  подтверждённый ограниченный режим, не silent downgrade.
- Для моделей без native tools допустим bounded JSON action protocol с полной
  schema validation. Никакого исполнения произвольного текста/кода ответа.

Custom endpoint: TLS по умолчанию, без отключения проверки сертификатов;
HTTP только для явно выбранного local endpoint. Валидировать URL, запретить
credentials в URL и небезопасные redirects. Не передавать Authorization на
другой origin. LAN endpoint — осознанное разрешение; защитить backend от
превращения настройки endpoint/remote image URL в SSRF и доступ к metadata.

## 3. Секреты, данные и расходы

- Keys/tokens хранятся в backend: memory или защищённое OS storage; поддержать
  rotation/delete. Не включать их в project.json, SQLite transcripts, JS state,
  SSE, prompts, subprocess args, recipes, exports, логи или support bundle.
- Runtime хранит ссылки на credentials. Проверить redact для OAuth, headers,
  URL query, stream errors и provider echo; secret export запрещён.
- Перед cloud run показать, что уйдёт: метрики, имена/пути ассетов, изображения,
  сообщения. Отдельное согласие на картинки. По умолчанию не отправлять исходные
  NIF/BSA/ESM или целые папки. Не обещать провайдеру zero retention без основания.
- Выбор провайдера не должен автоматически отправлять ему проект; connection
  check отдельно показывает возможную стоимость и использует минимальный payload.
- Бюджеты run: requests, tokens, images, tool calls, candidates, wall time,
  disk/worker limits и стоимость там, где есть проверенный тариф.
- Учитывать image/cache/reasoning usage, если provider возвращает; не заменять
  отсутствующий usage на ноль. Разделить reported/estimated/unknown.
- Reservations атомарны для параллельных запросов. Неизвестный итог timeout/crash
  консервативно учитывается; автоматический resend платного запроса запрещён,
  если отсутствие двойного списания нельзя обеспечить.
- Retries ограничены, учитывают rate limits/Retry-After, auth errors не зацикливать.
  По исчерпании quota — pause, объяснение и выбор пользователя; без скрытой
  смены платного аккаунта/провайдера. Денежный hard cap не обещать при неизвестном
  тарифе; показать границы локального ограничителя и возможный server-side расход.

## 4. Агентный цикл, а не advisory после готового sweep

```text
цель + policy + scope + бюджет
  → inspect sources / evidence
  → propose experiment plan
  → validate action / reserve resources
  → schedule deterministic tools
  → collect real artifacts + independent checks
  → inspect metrics and rendered images
  → keep / reject / adjust next experiment
  → stop / request human review
  → human approval / explicitly authorised policy
  → export + fresh verify
```

- Durable state machine: planning/running/waiting_tool/reviewing/paused/
  waiting_user/completed/failed/cancelled. Состояние tool task не смешивать
  с текстом «я закончил» от модели.
- До отправки action сохранять schema-validated proposal, parent candidate,
  source/snapshot hash, tool version, budget reservation и idempotency key.
- Tool broker выполняет только allowlisted typed tools. Произвольные shell,
  Python, filesystem write, скачивание исполняемого кода и изменение runtime
  не являются частью optimization-agent.
- Агент выбирает параметры и следующую операцию по фактическому результату;
  несколько итераций должны быть возможны без ручного запуска нового run.
- Каждая ветка хранит ancestry. Запретить повтор одинакового эксперимента без
  причины; кэшировать по input/tool/parameters, не только тексту prompt.
- Остановки: бюджет/время, нет улучшений, повтор действий, invalid actions,
  missing evidence, provider unavailable, user stop, source changed.
- Pause/resume/cancel действуют на AI и tools. Поздний ответ после cancel не
  должен запускать новую задачу или менять выбор. Crash recovery не повторяет
  неопределённый remote request и не публикует незавершённый output.
- Checkpoints сохраняют видимые решения/tool results и ссылки на artifacts,
  не требуют хранения скрытого reasoning провайдера. Политика retention/log
  controls должна учитывать чувствительные данные и размер изображений.

## 5. Инструменты и доказательства

Первый обязательный набор (названия условные, реализацию согласовать с services):

| Tool | Результат / ограничение |
|---|---|
| list/search assets | VFS IDs, размеры, типы, provenance; pagination и bounded scope |
| inspect asset/materials | Структура, topology, UV, dependencies, supported operations |
| resolve dependencies | Выигравшие textures/materials из того же snapshot |
| render preview | Реальные images, фиксированные камеры/масштаб/свет, mode metadata |
| build candidate | Реальное преобразование через имеющийся backend, не текстовый рецепт |
| measure/validate | Независимый reimport, geometry/UV/material checks, source hashes |
| compare candidates | Метрики и парные картинки, ссылки на предыдущие варианты |
| inspect run/budget | Статус, оставшийся локальный лимит, unknown expenses |
| propose result / preserve | Предложение выбора, не подмена человеческого approval |

Operations: начать с реально доступного geometry simplification. Добавлять texture
resize/recompression, LOD/material/batching только при наличии настоящего backend,
recipe contract, validation и обратимого output. Не объявлять tool реализованным,
если он лишь пишет recommendation. Неподдерживаемая операция видима в capabilities.

Vision review:

- Before/after с одинаковыми камерами, достаточным resolution, shaded/wireframe,
  silhouette и отдельными material/texture views, где требуется.
- Agent может запросить другой фиксированный ракурс/крупный план. Для проблем
  мерцания статичного скриншота недостаточно: motion/sequence evidence — отдельный
  tool и явно измеренная поддержка, без выдуманной проверки temporal stability.
- На каждом visual conclusion хранить artifact IDs и признак отправки изображений
  конкретной модели. Если preview без textures — нельзя принимать вывод о
  сохранности textures. Text-only reviewer не подписывает visual acceptance.
- Prompt injection из names/metadata/mod descriptions/provider output считать
  недоверенными данными. Tool policy проверяет действия независимо от prompt.
- AI confidence не отменяет failed checks. Не обещать FPS по triangles estimate,
  gameplay preservation по картинке или точность PICA200 по offline preview.
- Источники read-only. Любое преобразование — project staging → validated artifact.
  Source drift инвалидирует зависимые proposals/approvals и требует resnapshot.

## 6. Игра и архивы — основной пользовательский сценарий

- Пользователь выбирает Data/MO2, не распаковывает BSA вручную. Показывать каталог
  найденных моделей с поиском, preview, origin/conflicts и выбором scope.
- Устранить blind «первые N файлов»: поддержать конкретные IDs, категории,
  подкаталоги и явную выборку; batch limit остаётся защитным лимитом, не UX выбора.
- NIF и все его preview dependencies брать из одного immutable winning VFS
  snapshot. Устранить ограничение pack preview `texture_support=not_resolved`
  до заявления полноценной визуальной проверки пакета.
- Кэш распаковки по archive/entry hashes; защитить materialization от path
  traversal, decompression bombs и чрезмерного расхода диска. Архивы не менять.
- Агент ранжирует scope по реальным данным и обрабатывает bounded batches,
  переиспользуя assets и не посылая весь модпак в каждый prompt.
- Candidate/review/export на каждый asset плюс combined overlay с сохранением
  virtual paths, manifest происхождения и recipes. Partial failures видны;
  combined результат не объявлять полностью проверенным при пропусках.

**Локации — отдельный обязательный этап полной продуктовой цели:** поиск
«Goodsprings» требует plugin-record resolver, effective load order, graph
references и scene build. Сначала реализовать/проверить эти prerequisites, затем
дать агенту region scope, scene render, aggregate budgets и compatibility tools.
До этого UI честно говорит «набор файлов», а не «оптимизированная локация».
Не использовать единую folder-name эвристику как замену scene semantics.

## 7. GUI и степень автономности

- Мастер: игра/модпак → scope → подключение/модель → цель/качество → бюджет → Start.
  Подписочный login и custom URL доступны из окна, JSON пользователю не нужен.
- Русские пояснения терминов и простой режим; ratios/scales — advanced controls,
  а не обязательный первый экран для пользователя.
- Connection screen: masked credentials, account, auth mode, model capabilities,
  test/disconnect, quotas/unknown, понятные ошибки доступа и инструкции login.
- Live: краткий план, текущая операция, реальные tool args/results в раскрываемом
  виде, streaming explanation, image pairs, budget и общий прогресс по scope.
  Не показывать поддельный «поток мыслей»; показывать краткие обоснования действий.
- Controls: pause/resume/stop, «сохранить этот вариант», «попробовать мягче»,
  «не менять этот asset/material», изменение цели через checkpoint. История не теряется.
- SSE replay cursor/dedup, bounded UI history, pagination artifacts; reconnect
  и reopening project продолжают реальный run, не запускают повторно обработку.
- Режимы: Advice (совместимость), Agent (сам запускает безопасные эксперименты),
  Batch agent. По умолчанию human approval перед export. Опциональная auto-safe
  policy — только явное разрешение пользователя + deterministic gates; AI не
  может расширить собственные права или сам подтвердить export.
- Игра, личные saves и установленный модпак не изменяются. Публикация в game Data
  не должна появиться как побочный эффект agent loop.

## 8. Этапы исполнения и приёмка

Каждый этап завершать демонстрацией работающего сценария, tests и обновлением
`docs/STUDIO.md`, а не только интерфейсом, TODO или удачным mock.

### AI-0 — контракты и auth research

Матрица providers/auth/capabilities с источниками; схема миграции DB/settings;
threat model; выбор первых live adapters и доступного подписочного пути.
Сохранить существующие проекты и advisory/no-AI сценарии.

### AI-1 — несколько настоящих подключений

OpenAI + минимум один non-OpenAI native adapter + custom compatible endpoint +
local mode. Несколько profiles, секреты, model discovery/manual ID, streaming,
errors/usage. Нужные capabilities подтверждены, ключи не смешиваются.
Live запросы — только с разрешения и в явном тестовом бюджете.

### AI-2 — агент на одном ассете с изображениями

Из GUI goal → inspect → render → agent-selected build → checks → vision compare →
следующий эксперимент либо обоснованный stop → approval → export → verify.
В scripted mock-сценарии обязательно минимум две итерации, где tool evidence
меняет следующее действие. Live-сценарий подтверждает реальный tool call,
передачу изображений vision model и получение проверенного артефакта.

### AI-3 — архивы и batch agent

Выбрать NIF прямо из BSA через GUI; его winning textures действительно видны.
Пройти несколько assets с конфликтами mod layers, per-asset решениями,
bounded budget и combined verified export. Полноценный agent pack mode не
заменять прежним deterministic batch с одним финальным комментарием.

### AI-4 — разрешённая подписка

Реализовать хотя бы один доступный официальный путь: регистрация, login,
refresh/expiration, quota exhaustion, logout и реальный end-to-end agent run.
Не заявлять generic subscription support по одному бренду. Если доступ требует
внешнего approval и его нет — показать blocker и незавершённый этап, не эмулировать
его API key или украденным токеном. Чётко отделить API billing от plan quota.

### AI-5 — локации и целевая сборка

После prerequisites из §6: выбрать реальную supported region, построить scene,
выдать агенту инструменты aggregate profiling/LOD/build, сравнить scene before/
after и экспортировать проверенный результат под целевой runtime. Hardware
performance — отдельный opt-in A/B с реальными logs/build IDs, не оценка модели.
До этого этапа продукт называется asset-agent, не полным world optimizer.

### AI-6 — release и устойчивость

Обновить portable build со всеми adapters/auth resources/native dependencies.
Из распакованного дистрибутива вне repo пройти AI-2/AI-3 и доступный AI-4.
Проверить clean Windows без Python, закрытие окна/owned subprocesses, offline,
missing SDK/runtime, error dialogs и отсутствие утечек credentials в артефактах.

## 9. Обязательные тесты

- Adapter fixtures: text/images/tools/schema, fragmented stream, tool IDs,
  refusals/truncation, invalid JSON, unsupported model, 401/403/429/5xx,
  timeout/disconnect, provider usage missing/unknown, redirects/TLS.
- Auth: OAuth state/PKCE/callback, cancel, refresh race, revoked/expired token,
  account switch, logout; без реальных tokens в fixtures.
- Agent: tool allowlist, invalid args/bounds, duplicate call/replay, stale source,
  context limit/summarisation, infinite loops, budget under parallelism, cancel
  while response/tool pending, resume/crash и неизвестный remote outcome.
- Security: injection в metadata/images text/tool output, cross-project artifact,
  path traversal, endpoint SSRF/redirect key leak, redaction support bundles,
  отсутствие возможности вызвать shell/export через модель.
- Evidence: image references и фактический payload, missing textures не дают
  visual acceptance, failed checks не проходят через confident model response.
- End-to-end: synthetic assets/BSA/layers → реальные optimizer outputs →
  independent reimport/hash verification; unchanged source hashes.
- Live matrix отдельно от mocks: provider, model, auth, capabilities, разрешённый
  бюджет, дата, pass/fail/not-tested. Секреты и личные account IDs не публиковать.

## 10. Итог, который должен передать агент

1. Пользовательская инструкция: выбрать игру → подключить свой сервис → запустить
   агента → посмотреть реальные изменения → получить результат.
2. Честная матрица API/subscription/local, со ссылками и ограничениями.
3. Выполненные этапы и отдельно незавершённые/blockers; «полная интеграция» не
   объявляется после одного advisory request или только provider dropdown.
4. Tests, live evidence, packaged smoke и путь/hash EXE.
5. Пример agent session с минимум одним реально созданным кандидатом, tool
   evidence, изображениями, учётом бюджета и проверенным export.
6. Перечень отправляемых данных, меры безопасности и способы отключить/удалить
   подключение. Реальные запросы/расходы без согласия пользователя запрещены.
