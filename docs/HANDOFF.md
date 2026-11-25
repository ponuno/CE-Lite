# Handoff: Fallout: New Vegas на New 3DS (2026-11-09)

Это краткая точка входа для нового чата. Полная история — `docs/continue.md`.

## 2026-11-15: D5–D7 — HQ собеседник, замеры/кэш, голос

Поверх D1–D4 (см. ниже) сделаны D5–D7 в текстовом режиме; железо/Azahar всё
ещё pending, и это не заявляется как приёмка.

- **D5.** `tools/assets/character_hq.py` собрал из ESM/BSA два набора с
  512-текстурами: 8 тел по `fnvviewer/characters.idx` (78 126 треугольников,
  4,12 МБ) и 18 humanoid’ов по активному `world-gamefix2/characters.idx`
  (197 074 треугольника, 10,3 МБ). `characters_hq.idx` (`CHQ1`,
  `docs/formats/CHQ.md`) связывает base FormID, ключ, appearance/outfit
  hashes. `character_detail.c` грузит тело порциями (`hqbudget.txt`, 16 КиБ по
  умолчанию), валидирует и атомарно adopt’ит как `hq:<key>` в общий кэш; тело
  pinned на разговор, при выходе освобождается. Ошибка/повреждение/OOM/отмена
  → обычное тело, разговор продолжается. Камера перепривязывает head anchor,
  когда HQ готов. Runtime-смена одежды NPC ещё не существует; API
  `character_detail_invalidate` и hashes готовы, но не вызываются.
- **D6.** `dialogue_metrics.c` пишет `dialogue_perf` (first-line, time-to-HQ,
  avg/p95/p99/worst, HQ bytes/tris/steps) и `event_log_memory("dialogue_end")`.
  Аппаратных чисел нет. Кэш фона **отклонён**: Citro3D даёт raw depth
  renderbuffer, не depth texture; color-only кэш не доказывает occlusion.
  Причины — `docs/DIALOGUE-CACHE.md`.
- **D7.** `tools/gameref/voice_index.py` индексирует OGG из
  `Fallout - Voices1.bsa` по INFO FormID + response и VTYP-типу: 736 строк.
  `dialogue_voice.c` играет через существующий `audio_voice()` OpenDSP; новая
  строка останавливает предыдущую, список ответов молчит, missing/decoder
  error — только тишина, текст не страдает. Lip-sync не сделан: `.lip` —
  FaceGen morph-треки, в C3M нет morph targets/челюсти; фейковое открывание
  рта не рисуется. World-режим пока без аудиоподсистемы, голос включён в area.

Тесты: 26 наборов, **6 589 проверок, 0 ошибок**; новые
`test_character_detail` (72), `test_dialogue_metrics` (24),
`test_dialogue_voice` (32), `test_dialogue` вырос до 106 (voice hooks),
`test_character` до 111 (chunked loader). ASan (MSVC) по-прежнему чист для
dialogue/gameplay; UBSan недоступен.

Кандидат для Azahar разложен отдельно: `sdmc/3ds/fnvload-d5d7.3dsx`,
`sdmc/3ds/fnvviewer/characters_hq/` (8 C3M), `sdmc/3ds/fnvviewer/voice.idx` +
`voice/` (736 OGG, 20,6 МБ) и
`sdmc/3ds/fnvviewer/world-gamefix2/characters_hq/` (18 C3M, 10,3 МБ). Стабильный
`fnvload.3dsx`, world-ассеты и saves не перезаписывались. Эмулятор ещё не
запускался.

## 2026-11-15: диалоги — полный список ответов, сохранение, пауза, камера

Сделан D1–D4 из `docs/PLAN-dialogue-completion.md` (текстовый режим; D5–D7 —
отдельные поставки). Канонические документы обновлены: `docs/DIALOGUE.md`,
`docs/SAVE.md` §10, `docs/GAMEPLAY-MATRIX.md`; приёмка —
`docs/DIALOGUE-ACCEPTANCE.md`.

- **Ответы больше не теряются.** `DIALOGUE_MAX_CHOICES` = 32,
  `GMP_DIALOGUE_CHOICES` = 32. В реальном пакете у одного INFO до **17**
  `TCLT`-ссылок; старые 4/8 молча отбрасывали ветки. Список ответов
  прокручивается, показывает `selected/total` и `^`/`v`; выделение хранится в
  координатах полного списка.
- **Длинный текст читается.** Импортированная строка и промпты указывают в
  пакет, а не копируются в 224 байта. Речь NPC переносится и листается
  `L/R` (страница `n/m`), ответы переносятся построчно. Чтение и подтверждение
  разведены: A выбирает ровно выделенный ответ.
- **Ошибки честные.** Неудачный begin/end-скрипт или исчезнувший выбор
  показываются в футере (`SCRIPT ... FAILED`, `REPLY IS NO LONGER AVAILABLE`),
  а не выглядят успехом.
- **Сохранение.** Новый CES1 v2 `GAMEPLAY` section (payload ≤ 32 КиБ, владелец —
  `gameplay.c`): quests (stage/flags/objectives/vars), said-once **FormID**,
  reputation, XP, игровые часы. Проверка версии/IR/отпечатка пака идёт **до**
  commit; загрузка не запускает скрипты. Сохранение внутри разговора явно
  запрещено; результат сохраняется после выхода. v1-saves читаются как
  legacy без прогресса диалогов.
- **Пауза.** `gameplay_tick()` вызывается только при `!paused` в `game.c` и
  `world_run.c`; result scripts по-прежнему выполняются синхронно по
  подтверждённой реплике. Смерть/исчезновение спикера закрывает разговор и
  снимает только `PIPBOY_PAUSE_DIALOGUE`.
- **Камера.** `dialogue_camera.c`: цель — голова из высоты актёра (fallback для
  существ/сидящих), переход 0.35 с, затем неподвижный кадр; проверка орбиты,
  линии до головы, near-plane и земли один раз при входе; при препятствии —
  обычная камера, разговор продолжается. Работает в area и world.
- **Тесты.** 23 host-набора, **6 424 проверки, 0 ошибок**. Новые:
  `test_dialogue_camera` (40), synthetic G6M fixture в `test_dialogue`
  (691 символ, 3 строки, 17 ссылок), round-trip GAMEPLAY в `test_gameplay`,
  CES1 v2 section/hook rejection в `test_save`. Real-pack Sunny → Doc Mitchell
  → VCG02 обязателен, без условного skip.

**Не сделано и не заявлено:** Azahar/New 3DS прогон (эмулятор не запускался),
HQ speaker D5, кэш фона D6, voice/lip D7, mid-dialogue save. Замеров
производительности для камеры нет; прошлый baseline — раздел 2026-11-13.

Пакет: `build/g0/gameplay.g6m`, SHA-256
`A15169C9980524B7ACF2EBCE2DED929B71F8CAC2C1FB56424C50D4C9653239D6`.
Сборка: `2026-11-15T12:57:40Z-c33187b9555f`, `fnvload.3dsx` SHA-256
`2FD48200CFD551FAF4620CA89C53707E0F50A35BD0FDADA64AC0AC6D8726ED10`,
ELF `1DE532B39AD0321198ED3CDB156E6CB469CEA478742AF29A9E4F4917EBBB5BCB`.

## 2026-11-14: проверка трансформаций и parity-пересборка

Проверено на данных, а не на одной формуле: старый `ref_matrix` использовал
`Rz*Ry*Rx`; данные (SCOL part records vs combined NIF nodes) дают
`Rx(-x)*Ry(-y)*Rz(-z)`.  Кроме того, reference **заменяет** root модели;
319 refs в регионе имеют non-identity root.  Это исправлено в
`tools/assets/ref_transform.py` + `NifFile.scene(strip_root=True)`, с
лабораторией `tools/assets/transform_lab.py` и parity-harness
`tools/assets/parity.py`.  Добавлены XPRM (primitive не рисует base model;
CollisionMarker — collision), ARMO MOD2/WEAP MOD4, deleted и XESP-precedence.
Новый набор/отчёты: `build/world-parity-2026-11-14/`.  Полный набор собран:
90 cells, 12 interiors, 3 297 802 tris full / 801 643 LOD / 314 408 far;
`validate_world` 2854 checks, 0 failed; parity 0 transform failures.  Осталось
только SD deployment (карта не была смонтирована) и Azahar/New 3DS smoke.
Старые наборы не перезаписывались.

## PH-0: почему предметы не реагировали (2026-11-13)

Диагноз вынесен в `docs/PH-0-physics-diagnosis.md`. Кратко:

- В area-режиме (`game.c`) `PhysicsBody` создаётся, но **видимой модели,
  привязанной к телу, нет**: меш банки остаётся в статическом F3M-батче, а
  статическая collision-форма дублирует её на том же месте. Выстрел выбирает
  `world`, а не `body`; даже попадание в body двигает невидимый proxy.
- В world-режиме (`world_run.c`) `PhysicsWorld` вообще не создаётся:
  `world_resolve_shot()` только логирует попадание и выдаёт предмет.
- `physics_world_refresh_metrics()` не вызывался, поэтому лог печатал
  `bodies 0` при 51 созданном теле. Исправлено.
- `resolve_shot()` передаёт точку попадания в impulse (было `NULL`, без torque).
  Добавлен opt-in `physdebug.txt` с полной цепочкой shot → body → velocity.
- Классификация конвертера делает растения `ACTI` dynamic-телами с mass 250;
  это нужно убрать до расширения списка предметов.

Сделано в этом слайсе: `--dynamic-visuals` пишет `props/<base>.f3m` в
body-local space и убирает static duplicate; `prop_render.c` рисует prop по
transform тела; `world_run.c` получил `PhysicsWorld`, шаг, импульс по
попаданию и удаление тела при pickup. Runtime-проверка: `physics bodies 17`,
`shot_hit target=body id=0x0010A202 physics=1`, позиция бутылки изменилась с
`8452.6` до `8413.0`. Видео/кадр ещё не снят; shape-accurate raycast,
angular inertia, ragdoll и save/streaming parity — следующие шаги.

## Текущее состояние (2026-11-13, recovery: сохранения, кэш тел, замеры)

**Главное:** точка продолжения восстановлена. Текущий код собирается,
20 host-наборов (**5629 проверок, 0 failed**) и 299 Python-тестов проходят.
Проверенный build — `2026-11-13T18:13:31Z-9a896d1c8eaa`; он прогнан в Azahar
(area mode, Goodsprings, 1800 кадров) в режимах still / forward / combat.
Важно: Makefile запускается из `platform/fnvload`, поэтому его правило
`platform/src/%.c` берёт **gitignored копию**
`platform/fnvload/platform/src/`, а не tracked `platform/src/`. Правку
`platform/src/*.c` нужно сначала скопировать в эту копию, иначе она не
попадёт в бинарник.

**Найдено и исправлено:**

1. **`test_save` падал только на POSIX.** Тест создавал *пустой* каталог на
   пути `.bak` и ждал отказа `rename()`. На POSIX `remove()` удаляет пустой
   каталог, поэтому rename проходил и тест падал; на Windows `remove()`
   каталоги не трогает, поэтому там он проходил. Это дефект теста, не
   production corruption. Теперь путь блокируется **непустым** каталогом, а
   `save_game_set_io_fault()` позволяет детерминированно отказывать на каждом
   шаге atomic replace (write / verify / remove-bak / rename-bak / publish /
   rollback). После любого отказа старый слот читается, `.tmp` не остаётся,
   следующая запись проходит. Windows и Linux: **259 проверок**.
   Отдельно найден runtime-баг: `sdmc:/3ds/fnv/saves` никогда не создавался,
   поэтому на консоли **любой** save падал с `i/o error` (host-тест проходил,
   потому что сам создаёт каталог). `os_log_open()` теперь создаёт каталог
   сейвов; проверено скриптовым save → load → autosave:
   `save: slot 0 wrote 4116 bytes`, `loaded 4116 bytes, 5 inventory, 0 refs,
   51 dynamic`, `save: slot -1 wrote 4116 bytes`.
2. **Кэш тел мог вытеснить слот, на который уже ссылается кадр.** Если в
   кадре больше 16 разных outfit, `character_set_acquire()` переиспользовал
   слот, а `PreparedChar` продолжал указывать на него: `submit_characters()`
   рисовал меши нового тела вершинами старого актёра. Добавлены
   `character_set_begin_frame()` (pin на проход) и защитная проверка ключа в
   `submit_characters()`. `test_character_set`: **135 проверок**.
3. **Лут не сохранялся.** После save/load или перезагрузки ячейки обысканный
   труп/контейнер снова наполнялся. Факт обыска теперь пишется в world refs
   (`SAVE_REF_PICKED`), `game.c` проверяет его до выдачи лута.
4. **Квесты.** «KILL 3 CREATURES» больше не завершается на людях
   (`QUEST_TRIGGER_KILL_CREATURE` + `NPC_FLAG_HUMANOID`); «PICK UP 5 ITEMS»
   считает стаки, а не открытия контейнера; `quest_apply_save()` возвращает
   движок в состояние из сейва и обновляет DATA-вкладку. Частичный прогресс
   objective не сохраняется: CES1 хранит только `stage` (число закрытых
   objectives). `test_quest`: **85 проверок**.
5. **Выстрелы через стены.** `resolve_shot()` и `world_resolve_shot()` теперь
   учитывают `collision_raycast()` (G5M oriented box + triangle mesh +
   heightfield террейна) и выбирают ближайшее из actor/body/world. Попадание
   в мир даёт tracer и spark, без hitmarker и урона. Проверено в Azahar
   combat-прогоном: стены и рельеф блокируют, открытая линия — нет.

**Замеры (Azahar, 100% CPU clock, 1800 кадров, `perf_summary`):**

| Build | Режим | avg fps | avg ms | worst ms | cpu_prepare ms | draws | tris |
|---|---|---:|---:|---:|---:|---:|---:|
| `2026-11-12T22:55` (SD) | still | 3.9 | 253.37 | 281.32 | 221.52 | 207 | 160481 |
| `2026-11-13T00:58` (repo, до recovery) | still | 65.2 | 15.35 | 50.75 | 2.83 | 207 | 160481 |
| `2026-11-13T17:53` (final) | still | 65.0 | 15.38 | 50.75 | 2.84 | 207 | 160481 |
| `2026-11-13T17:42` (new) | forward | 105.8 | 9.45 | 121.90 | 0.73 | 71 | 85967 |
| `2026-11-13T17:42` (new) | combat | 135.7 | 7.37 | 52.87 | 0.62 | 144 | 119887 |

Forward/combat сняты на `17:42`; recovery build `17:53` отличается только
boot-`mkdir` каталога сейвов и комментарием (build-id), на рендер не влияет.
Still recovery build воспроизводит `17:42` в пределах шума.

Raycast build `18:13`: still **65.2 fps / 15.35 мс** (без изменений),
combat **124.1 fps / 8.06 мс**, 30 попаданий `target=world` (29 terrain +
1 shape) и 3 `target=npc`. Combat ниже прошлого 135.7 fps из-за другого
маршрута и попаданий в стены/рельеф, а не из-за idle-регрессии.

Важно: build `00:58`, который уже лежал в repo до этой сессии, даёт те же
цифры, что и новый. То есть 3.9 fps — это старый SD-бинарник `22:55`;
поздние незакоммиченные изменения (кэш поз + разделение prepare/submit) уже
убрали 221 мс из `cpu_prepare` до recovery. Исправления этой сессии —
корректность, не дальнейший прирост FPS.

Still-кадр нового build: `cpu_draw 6.72`, `cpu_submit 6.20`, `cpu_world 3.24`,
`cpu_actors 1.91`, `physics 5.06`, `gpu_proc 6.21`, `chars 6`,
`char_verts 5440`, `char_skinned 1025`; память за 1800 кадров не меняется.
Forward загружает ассеты одной новой ячейки на кадре ~1559 (linear −244 КиБ,
VRAM −34 КиБ), дальше плато.

**Это эмулятор, не железо.** 30 fps на New 3DS не подтверждены; цифры
показывают, что `cpu_prepare` (221 → 2.8 мс) перестал быть bottleneck.

**Известные ограничения:** `collision_raycast()` блокирует выстрелы
статическими G5M-формами (oriented box / triangle mesh) и террейном
(heightfield, шаг 32 + bisection); частичный прогресс objective не сохраняется;
`world_run.c` не имеет loot/quests/save/audio/C3M/effects/streaming;
`maxframes.txt` читает только world-режим (area всегда 1800 кадров при
наличии `autoplay.txt`). Подробности и хэши — `build/audit/2026-11-13-baseline/REPORT.md`.

---

## Текущее состояние (2026-11-13, C3M: актёры — скиннинг-меши)

**Главное:** NPC и мобы больше не плоские билборды. Тело актёра — скиннинг-меш
`C3M1` (`docs/formats/C3M.md`), поза генерируется процедурно, скиннинг на CPU.

**Как это устроено:**

- `tools/assets/character.py` находит тело актёра: у человека это надетый
  `ARMO` из инвентаря, у существа — `NIFZ` относительно каталога `MODL`.
  Иерархия костей берётся из скелета актёра (`NPC_.MODL` / `CREA.MODL`),
  потому что скелет в NIF одежды плоский — все кости висят на `Scene Root`.
- `tools/assets/c3m.py` пишет `C3M1`: скелет, bind-pose вершины с четырьмя
  влияниями на вершину, текстура одежды. Анимации в файле нет.
- `characters.idx` (`CHR1`) — карта «базовый FormID → ключ ассета». Ассеты
  ключуются по модели тела, поэтому двадцать поселенцев в `OutfitRepublican01`
  делят один файл.
- `character.c` строит топологический `order[]` (массив костей в файле **не**
  топологический: `Bip01 L Hand` идёт раньше `Bip01 L Forearm`), считает
  bind-матрицы и позу. Руки опускаются из T-позы на угол, **измеренный при
  загрузке** из вектора плечо→локоть.
- `character_set.c` — LRU-кэш загруженных тел на 8 штук.
- `CharacterOutVertex` побайтово совпадает с `F3mPacked5Vertex`, поэтому
  персонаж рисуется той же программой, что и статическая геометрия.

**Флаги конвертера:** `--no-characters`, `--character-max-texture` (128),
`--character-triangles` (900). Работают и в `convert_area.py`, и в
`convert_world.py`.

**Тесты:** `test_character` (78 проверок) и `test_character_set` (81) на хосте,
`tools/assets/test_character_batch.py` (25) на Python. Всего 17 наборов,
2 167 проверок.

**Что осталось:** авторские `.kf`-анимации (сейчас поза процедурная),
анимированные текстуры, ragdoll.

---

## Текущее состояние (2026-11-12, G5M v5: предметы, контейнеры, имена NPC)

**Главное:** Goodsprings теперь настоящий — все 58 актёров региона с реальными
игровыми именами, 130 контейнеров с авторским лутом из `CNTO`/`LVLI`, каталог
предметов `items.idx`, спавн у двери дома Дока Митчелла.

**Формат G5M v5** (`docs/formats/G5M.md`): после блока NPC ячейка пишет
`item_count` + записи предметов (48 байт), `container_count` + записи
контейнеров (12 байт заголовок + 8 байт на стопку) и по инвентарю на каждого
NPC. Читатель принимает 2–5; v4 и старше грузятся с нулём предметов и
контейнеров, и `loot.c` откатывается на свои таблицы.

**Каталог `items.idx`** (`docs/formats/I5M.md`, `I5M1`): одна строка на базовый
объект — имя из `FULL`, цена, вес, категория. Пишется раз на мир, читается
`item_catalog.c` и накладывается на ручную таблицу `item.c`; ручная запись
побеждает, потому что несёт боевые характеристики.

**Имена NPC.** `npc_objects.npc_name_for()` берёт `FULL`, затем идёт по цепочке
`TPLT` до первого шаблона с `FULL`, и только потом чистит editor ID. Поэтому в
диалоге «Doc Mitchell», «Goodsprings Settler», «Powder Ganger», «Coyote», а не
`DocMitchell`, `GSSettlerAM`, `LvlGoodspringsPowderGanger`, `VSpawnTier1CoyoteMed`.
`esm.py` для этого индексирует `LVLN` и читает `TPLT`.

**Спавн.** `--spawn-door GSDocMitchellHouse` — новый ключ резолвит позицию
`XTEL` первой двери интерьера, то есть ровно ту точку, куда игра телепортирует
игрока при выходе: `-73162.9, 1312.4, 8686.4`, yaw 1.271. Раньше спавн стоял
на позиции самой двери (`-73349.5, 1296.9, 8741.5`), а это точка *внутри*
дверной коробки, да ещё на 53 юнита выше земли — рантайм прижимал ступни к
террейну и закапывал капсулу в крыльцо. Игрок спавнился внутри модели дома и
не мог выйти.

Две правки:

1. `--spawn-door <CELL_EDID>` в `convert_world.py` и `convert_area.py`
   (`door_spawn()`): берёт `XTEL`-позицию, а не позицию REFR.
2. `world_run.c`: прижимать ступни к террейну только если спавн *ниже* него.
   Спавн выше земли — это крыльцо или ступенька, и прижимать его нельзя.

Проверено в Azahar, area mode, `autoplay.txt` (идти вперёд): игрок стартует на
крыльце, `grounded 1`, и через 300 кадров уже в `-72236.4, 4193.8` — то есть
вышел из дома и идёт через город.

**Счётчик FPS** — новый модуль `top_ui_fps.c/.h`, маленькая цифра в левом
верхнем углу верхнего экрана (`6, 4`, scale 1, только тень, без панели).
Значение — EMA от реального `dt`, который уже приходит в
`top_ui_update(dt, frame)`, так что ни `game.c`, ни `world_run.c` править не
пришлось. Вес 0,1: на 30 fps устаканивается примерно за треть секунды.
Игнорируются `dt <= 0` (пауза) и `dt > 0,5 с` (загрузочный провал), иначе
счётчик врал бы после каждого перехода между ячейками. Индикатор приседания в
`top_ui_status.c` сдвинут на `TOP_UI_FPS_X + TOP_UI_FPS_W`, чтобы не рисоваться
под цифрой.

**Замеры (Azahar, вид с крыльца Дока на город):**

| Режим | fps | frame_ms | gpu_ms | draws | tris |
|---|---|---|---|---|---|
| world-manual | 20,5 | 48,89 | 45,14 | 156 | 153 165 |
| world-manual + `lodfar.txt=20000` | 22,7 | 44,05 | — | 148 | 137 337 |
| game-forward (area, autoplay) | 19,1 | 52,33 | 49,24 | 77 | 168 519 |

Узкое место — GPU, а не CPU: в world-режиме `cpu_update_ms` 0,03 мс и
`cpu_draw_ms` 3,30 мс. Прошлый базлайн (23,7 fps / 42,11 мс) смотрел на пустую
пустыню с края региона, поэтому цифры не сравнимы напрямую.

`lodpx.txt` (порог sub-pixel cull) на этой камере не даёт ничего: 2 px и 6 px
дают побайтово одинаковый кадр, потому что меши в кадре крупнее порога.
`lodfar.txt=20000` даёт +11 % и −16 тыс. треугольников — это единственный
бесплатный рычаг, найденный в этой сессии.

**locopt** (`tools/locopt`, чужой инструмент, только читать): прогнан на
Goodsprings. Отчёт и кандидаты — `build/loc/goodsprings/`. Найденные баги
инструмента перечислены в `docs/PLAN-optimization.md`; сам инструмент не
правился.

## Текущее состояние (2026-11-10, M5i: оптимизация + полный мир)

**Главное:** включены ВСЕ объекты Goodsprings (1,71 млн треугольников на
30 ячеек), формат вершин сжат с 44 до 24 байт, добавлен авторский LOD
игровых `*_lod.nif` для кольца ячеек, per-mesh culling и кэш GPU-состояния.
Замеры и все цифры — `docs/PLAN-optimization.md`.

**Что сделано в этой сессии (всё проверено в Azahar):**

- **F3M v5, 24 байта на вершину.** Позиция — `int16` вокруг центра меша
  (`origin`/`scale` в заголовке меша), UV — float32, нормаль и тангент —
  `s8`. Ключевое открытие: **PICA200 не нормализует byte/short-атрибуты**,
  в шейдер приходит сырое целое как float (Citra/Azahar реализуют так же).
  Поэтому вершинный шейдер умножает позицию на `1/scale` (uniforms
  `posScale`/`meshOrigin`), а не на `32767/scale`. Первая версия с
  `32767/scale` давала «пустой мир» — вся геометрия уезжала за пределы
  фрустума. Runtime принимает F3M v1–v5.
- **`FLAG_ALPHA_BLEND` (bit6).** Alpha-test-only материалы (деревья, вывески,
  окна) больше не идут в transparent-проход из-за `alpha 0.99`.
- **Per-mesh frustum culling.** AABB каждого меша считается при загрузке;
  отсечение по четырём боковым плоскостям + near/far + отсечение мелких
  дальних мешей. На слитых батчах — 37 % мешей, на spatial split — 48 %.
  `nocull.txt` / `nodist.txt` отключают для A/B.
- **Кэш GPU-состояния.** TEV stage 0/1, blend, cull, alpha test, texbind,
  `tex1Scale` и позиционные uniform’ы не переписываются, если не менялись:
  ~32 TEV-обновления на ~75 draw вместо одного на draw. `nostate.txt` — A/B.
- **`--mesh-bin N`.** Слитые по материалу батчи режутся на квадраты N юнитов
  (по центроиду треугольника), иначе AABB покрывает всю ячейку и culling
  бесполезен. Terrain/water не трогаются.
- **Авторский LOD (`cells/<gx>_<gy>.lod.f3m`).** Для моделей с игровым
  `*_lod.nif` (дома Goodsprings, салун, магазин, школа, old-west) в LOD-ячейке
  берётся оригинальный низкополигональный NIF; мелкий декор меньше
  `--lod-drop-size` (по умолчанию 96 юнитов) не пишется; terrain/water
  копируются из полной ячейки. Runtime грузит full только для центральной
  ячейки, ring — `.lod.f3m`, при переходе границы роль перезагружается.
  `--no-cell-lod` отключает.
- **Горизонт (`cells/<gx>_<gy>.far.f3m`).** Третий уровень: Chebyshev-радиус 2
  вокруг игрока, всё, что не покрыто near-ring. Только декор (здания и
  деревья), без terrain/water — землю рисует LOD-ковёр. `--far-decimate`
  (0.12) и `--far-drop-size` (320) режут геометрию; деревья (`*.spt`,
  `/trees/`) из drop-size исключены, иначе юкки и кактусы пропадают.
  Runtime: `WORLD_TIER_FAR`, грузится только при `linearSpaceFree() >
  WORLD_FAR_RESERVE` (2 МиБ), без `.game`/коллизий/дверей. 30 файлов на
  Goodsprings — 4.7 МиБ, 111k треугольников против 1.05M у `.lod.f3m`.
  `--no-cell-far` отключает.
- **Decimation (`--decimate`) теперь идёт через attribute-aware QEM `niflod`.**
  `convert_cell.decimate_batches()` вызывает `niflod.nif_adapter`, то есть тот
  же оптимизатор, что и asset tool: UV-швы, hard edges, material boundaries и
  bbox входят в ошибку, а не берутся от ближайшей исходной вершины.  Старый
  `fast_simplification`-путь удалён; при недоступном numpy/niflod запрошенная
  decimation падает с ошибкой, а не подменяется другим алгоритмом.  В
  `cell.json` пишется блок `decimation` с backend и triangle before/after.
  Визуальная/аппаратная приёмка конкретного `--decimate` всё ещё требует
  рендеров и `perf_report`.
- **Мипы.** По умолчанию world-текстуры семплят только уровень 0
  (`mips.txt` включает мипы). Зависание в transparent-проходе на полном мире
  было выборкой мипов cut-out текстур, а не числом треугольников.
- **Память.** newlib 72 МиБ + linear 20 МиБ (было 12). Полный Goodsprings
  в v5 — ~50 МБ на 30 ячеек, в городе 5 ячеек ~17,6 МБ.
- **Fog выключен по умолчанию** (`fog.txt` — opt-in): в FNV это не «стена».
  Дальность 60000, LOD-радиус 2 (20×20 ячеек) закрывает горизонт геометрией.
- **Диагностика.** В лог каждые 300 кадров: средние draws/tris/meshes/culled/
  tev/texbind, CPU update/draw, `C3D_GetDrawingTime/ProcessingTime`,
  `C3D_GetCmdBufUsage()`. Отладочные файлы: `nocull`, `nostate`, `nodist`,
  `drawtrace`, `loadtrace`, `texrefs`, `nomip`/`mips`, `notex`, `noalpha`,
  `notrans`, `nodetail`, `nonormal`, `nosky`, `nolod`, `nocells`, `nofog`,
  `fog`, `nocloudsky`, `batchcolors`, `crosshair`.
- **Тесты:** 110 (`python -B -m unittest discover -s tools/assets`).

**Итоговый прогон (Azahar, 100 % CPU, JIT off, Vulkan, `pan`, 1800 кадров):**

- 5 resident + 25 LOD, авторский LOD центра/кольца;
- **124.4 draw, 139.4k tris, 290.5 мешей, 57 % culled** (в среднем за прогон);
- FPS по окнам 22–26, `worst` 48–59 мс; GPU 33–41 мс, CPU submit ~2.4 мс;
- `linear free` 5.7 МиБ, `vram free` ~104 КиБ, `cmd` 8–12 %;
- 1800/1800 кадров, без зависаний;
- прозрачные меши в ring-ячейках (`.lod.f3m`) не рисуются: именно
  transparent-проход authored LOD валил GPU. Центральная ячейка рисует
  все прозрачные объекты; в кольце они всё равно далеко.

**Известные проблемы / следующий шаг:**

1. Причина зависания transparent-прохода именно на LOD-мешах не доказана:
   zero-normal/tangent чинится в runtime (`fix_packed_vectors`), но
   зависание осталось, поэтому transparent в ring отключён. Диагностика —
   `drawtrace.txt` + `notrans.txt`.
2. `convert_world` пишет старые предупреждения «budget exceeded» — лимиты
   `MAX_F3M_BYTES`/`MAX_TOTAL_BYTES` (2,5/6 МиБ) не соответствуют 20 МиБ
   linear и полному набору; пересчитать или отключить.
3. Attribute-aware QEM (UV seams / material boundaries / hard edges) для
   объектов **без** авторского `_lod.nif` — следующий крупный рычаг
   (в этом чате не делали, decimation отклонён).
4. Object LOD для дальних домов, texture LOD (mip bias), кластеризация
   мелких статиков, удаление скрытой геометрии.
5. LOD ring сейчас ~1,0 млн треугольников на 30 ячеек (29,3 МБ); центр —
   полная геометрия. Для 30 FPS нужно ещё резать ring: QEM без потери
   качества или больше authored-LOD моделей.
6. **Для следующего чата:** в рабочем дереве уже лежит `tools/niflod/`
   (untracked) — детерминированный attribute-aware LOD-инструмент для NIF
   (analyze/classify/simplify/generate_lod/render/validate/export, профили
   static_prop/building/foliage/clutter и т.д.). Его README —
   `tools/niflod/README.md`; им и надо упрощать модели без `_lod.nif`.
   Запуск: `py -3.13 tools/niflod/converter.py ...`.

## Текущее состояние (2026-11-11, M5j + M6: двери мира и HUD)

**Главное:** world-game режим теперь играбелен по дверям. `convert_world.py`
резолвит `XTEL` в `DOOR_SAME_CELL`/`DOOR_EXTERIOR`/`DOOR_INTERIOR` и собирает
`interiors/<formid>.f3m` + `.game` для всех интерьеров, достижимых дверями
региона (Goodsprings: 11 интерьеров). Runtime умеет `world_find_door`,
`enter_interior`/`leave_interior`, `world_release_cells` и
`world_draw_interior`; игрок в мире переведён на fixed step 60 Гц (загрузка
интерьера давала `dt = 0.25` и протаскивала капсулу сквозь пол).

**M6 HUD:** HP/AP/ammo-заглушки, prompt, FPS; `L` — отладочные строки,
`START` — пауза (`START` продолжить, `SELECT` выйти), HUD раз в 60 кадров,
прицел по умолчанию (`nocrosshair.txt` — opt-out).

**Проверено в Azahar** (Vulkan, 100 % CPU, JIT off, `autoplay.txt = doors`,
спавн у двери салуна): цикл салун ↔ улица три раза, внутри `grounded 1`,
linear free 13,7 МиБ в интерьере и 7,3 МиБ в мире, без падений. Двери
работают и в обратную сторону; `waiting_world` держит игрока, пока
destination-ячейка не станет resident.

**Сборка:** `2026-11-11T00:09:59Z-f3560831b2ca`, `fnvload.3dsx` SHA256
`07DBF9DC3170CE04F4CF8709E2C8CA772DC2A72E817A5B5BEF6BE1108503403E`.
Ассеты: `D:\fnv-world-lod` (30 ячеек + 11 интерьеров + 36 LOD-блоков);
копия на карте — `H:\3ds\fnvviewer\world`, бинарник — `H:\3ds\fnvload.3dsx`.
На карте включены `worldonly.txt`, `worldgame.txt` и `spawn.txt` у двери
салуна; `autoplay.txt`/`maxframes.txt` удалены для ручной игры.

**Осталось до конца stage 5:** полный WastelandNV, `WTHR`/`CLMT`, вода
`NNAM`, object LOD, M7 — прогон на железе.

## Текущее состояние (2026-11-10, M5g)

**Стриминг стал плавнее и перестал оставлять дыры.** LOD-ковёр больше не
вырезается под «сконвертированными» ячейками (диагонали и ещё не загруженные
ячейки теперь всегда закрыты LOD), LOD-радиус 1 (9 блоков), отрицательные
координаты блоков считаются floor-делением, ячейка грузится по одному мешу за
кадр с бюджетом, а не целиком. Исправлен refcount текстурного кэша (нулевая
`F3mCell` отдавала слот 0 для всех 160 мешей) — это и был крэш Azahar
`CalculateTileSize`. Подробности и замеры — в разделе M5g ниже.

## Текущее состояние (2026-11-10, M5f)

**Мир Goodsprings:** 30 ячеек, `D:\fnv-world-goodsprings` (сигнатура `format: 15`),
256²-текстуры, 16 LOD-блоков, ~757k треугольников. Копия для Azahar:
`%APPDATA%\Azahar\sdmc\3ds\fnvviewer\world`. Запуск: `sdmc:/3ds/fnv/worldonly.txt`,
спавн отладки — `sdmc:/3ds/fnv/spawn.txt`; текущая сборка — см.
`fnvload build ...` в `fnvplat.log` (на момент записи `2026-11-10T13:01:08Z-c6dd0cd8a7f3`).

**Что исправлено в этой серии (все проверено в Azahar):**

- **Рельеф:** `esm.decode_vhgt` умножал дельты на 1 вместо 8 → рельеф был в 8 раз
  площе, ячейки не сходились по кромкам. Теперь кромки соседей совпадают в 0,
  `REFR.z − terrain` медиана 0. `LAND_DELTA_SCALE` применяется к дельтам.
- **Свет:** TEV рисовал текстурированные меши как `TEXTURE × CONSTANT` и вообще
  не использовал освещение. Теперь `TEXTURE × FRAGMENT_PRIMARY_COLOR`.
  Тёплое солнце (1.0,0.90,0.75), голубой ambient (0.55,0.58,0.64), diffuse
  (0.50,0.47,0.42), emission-подложка 0.05.
- **Туман:** цвет передавался без альфы (`0xB9B4A6` → зелёный). Теперь
  `0xB9B4A6FF`, плотность 6e-5.
- **Чёрные «дыры» на стенах:** alpha=0-щели DXT5-атласов кодировались в
  ETC1A4 как чёрные. `convert_textures.convert_one(force_opaque=True)`
  ставит alpha=255 текстурам, не используемым alpha-test/blend-мешами
  (`convert_cell` собирает `cutout_textures`). Кэш текстур `format: 3`.
- **Вырожденные треугольники `NiTriStrips`** (сшивки) выброшены: у дома было
  4361 из 6559, у архитектуры −30 % треугольников, в бюджет влезло больше
  объектов.
- **`NiMaterialProperty`** (FNV: Ambient, Diffuse, Gloss, Alpha, EmitMultiplier)
  читался со сдвигом — исправлено. `NiVertexColorProperty` и vertex-цвета
  читаются для диагностики.
- **Отладка рендера:** файлы `sdmc:/3ds/fnv/batchcolors.txt`, `notex.txt`,
  `noalpha.txt`, `notrans.txt`; лог `render: batchcell ... colour ...`.

**Открытые вопросы (в порядке приоритета):**

1. ~~**Мелкие чёрные точки, пропадают вблизи.**~~ **M5f:** подтверждено, что
   это мипы (`nomip.txt` убирает точки). Рабочее решение — непрозрачные
   мировые текстуры без мипов; cut-out/terrain мипы сохраняют. Точный
   механизм на уровне GPU не доказан (декодированные мипы чистые).
2. ~~**Память:** ~977 КиБ линейной кучи, ячейки `defer`.~~ **M5f:** ETC1 для
   непрозрачных (4 бита), текстуры в отдельном VRAM-пуле, сборка неиспользуемых
   текстур. Goodsprings держит 5 resident-ячеек без `defer`, VRAM free ~2,3 МиБ.
3. **Near-LOD:** кольцо resident — плюс из 5 ячеек; диагонали рисуются
   level4-LOD (грубая сетка/текстура). Варианты: 3×3-кольцо с terrain-only
   диагоналями или лучший LOD. (Можно расширять: линейной кучи теперь хватает
   на 5 ячеек, дальше упирается в F3M-меши.)
4. **Vertex colors** пока только читаются; при необходимости применить как
   в OpenMW.
5. Дальше по плану стадии 5: погода `WTHR`/`CLMT`, вода `NNAM`, object LOD,
   NPC, двери в `worldgame`.

## Stage 5 M5h: зависание PICA200 и план оптимизации (2026-11-10)

- **Зависание на консоли.** Симптом: первый кадр мира рисуется, затем
  `C3D_FrameBegin` навсегда ждёт GPU; при этом пустой кадр (без sky/LOD/
  cells) работает. Причина — **частично записанный texture output** в общем
  вершинном шейдере `meshview.v.pica`: PICA200 на железе виснет, Azahar
  терпит. Это класс **fix145** из GothicN3DS (`.xy` без `.zw` вешает GPU).
  Исправление: `outtc0/outtc1` строятся в `r3`, `.zw` обнуляются, оба
  выхода пишутся полным `mov ... xyzw`. Правило на будущее: **каждый выход
  каждого vertex shader писать целиком xyzw**.
- **Небо.** Облачная текстура теперь импортируется в VRAM (ETC1 из linear
  на PICA200 — плохой путь), с откатом в linear при нехватке пула.
- **Диагностика.** `frametrace.txt` синхронизирует GPU после каждого
  прохода (`C3D_FrameSync` ждёт 2 VBlank), поэтому 5.8 FPS в логе с
  `frametrace` — артефакт, а не реальная скорость. Для замеров trace
  нужно удалять. `nosky/nolod/nocells/notex/nodetail/nonormal/nofog/
  nocloudsky` позволяют изолировать проход.
- **Выход/power-off.** После `world: N frames` консоль не выключалась
  сразу: `world_free → f3m_unload_cell → f3m_texture_cache_collect →
  C3D_FrameSync()` ждал VBlank, которых в power-меню уже нет. Sync убран
  из collect/clear/gpu_shutdown, free текстур отложен до
  `f3m_draw_cell_pass` (после `FrameBegin(SYNCDRAW)`); добавлены
  `free begin/done`/`gpu shutdown begin/done` и `maxframes.txt = N`.
- **Baseline без trace:** 31.6 FPS в среднем, 50–60 на открытых участках,
  3–4 resident + 9 LOD, `worst` 250 мс (старт/крупная ячейка).
- **План оптимизации:** `docs/PLAN-optimization.md` — P0 (free-fly без
  коллизии, alpha-blend флаг, HUD, state cache, выход), P1 (два vertex
  shader, Forsyth vertex cache, per-mesh culling, merge), P2 (vertex
  packing, небо одним draw, object LOD), P3 (async prefetch, deferred
  texture collect, collision streaming).
- **Сборка:** `2026-11-10T17:03:32Z-e2429b32cae5`, SHA256
  `C1FB34EB49FB0D1FD716D236093231E82D2B9D976DBEDD5B00A822F11DA6780F`.
  До неё шейдерный фикс: `18266cf99637`
  (`76B4C4F24A6E605AA6808103625EC22CB661231DD7E2F3E4C48E2C41AAD16334`).

## Stage 5 M5g: стабильный стриминг и LOD-подложка (2026-11-10)

- **Дыры в мире.** `convert_world.py` вырезал LOD-треугольники под всеми
  сконвертированными ячейками, а runtime держит только плюс-образный ring из
  5 ячеек. Диагонали и ещё не загруженные ячейки оставались без high-res
  геометрии **и** без LOD → обрывы terrain и висящие дома (скриншот
  пользователя). Теперь LOD по умолчанию **не режется** под near-ячейками
  (флаг `--lod-clip-near` возвращает старое поведение для отладки), а
  `--lod-z-offset` поднят до 64: LOD лежит ниже high-res и всегда проигрывает
  depth test. Runtime рисует LOD первым, затем resident-ячейки.
- **Отрицательные координаты LOD.** `world.c` считал блок как `gx / 4`, а C
  округляет к нулю: для Goodsprings (gx −20…−15) выбирался соседний блок.
  Добавлен `floor_div`; теперь блок, накрывающий камеру, действительно
  resident. `WORLD_LOD_RADIUS=1` (9 блоков ≈ 12×12 ячеек) — граница блока
  больше не оставляет пустой горизонт.
- **Загрузка по мешам.** `f3m_cell_load_begin/step/abort` открывают F3M1 и
  читают по одному мешу за вызов. `world_update` крутит шаги не дольше
  `WORLD_LOAD_BUDGET_US` (4 мс) и максимум 8 мешей за кадр; ячейка не
  рисуется, пока не догрузилась, её место закрывает LOD. Полный загрузочный
  затык на границе (раньше — вся ячейка + текстуры) ушёл.
- **Hysteresis и prefetch.** Центр ring’а меняется только после 512 units
  внутри новой ячейки (не дёргается на линии сетки). Следующая ячейка
  выбирается по расстоянию до позиции камеры через 3 с
  (`WORLD_PREFETCH_SECONDS`), т.е. грузится та, в которую игрок летит.
- **Refcount текстур (крэш Azahar).** `f3m_reload_cell_file` вызывает
  `f3m_unload_cell` на свежей нулевой `F3mCell`; `tex_slot` в нулевой памяти
  равен 0, поэтому `free_meshes` 160 раз освобождал слот 0 и ломал refcount.
  `free_meshes` теперь идёт только по `mesh_count`. Это был
  `CalculateTileSize / pixel_format.h` assertion в Azahar; после фикса
  1800 кадров проходят без него.
- **GPU lifetime.** `f3m_texture_cache_collect/clear` вызывают
  `C3D_FrameSync()` перед освобождением: `world_update` идёт до
  `C3D_FrameBegin(SYNCDRAW)`, и предыдущий кадр ещё мог семплить текстуру.
- **Чтение файлов целиком (главный фикс консоли).** Лог с New 3DS показал
  `slow mesh` 50–150 мс на **каждый** меш и `slow collision` 1,1–1,4 с:
  узкое место — не пропускная способность, а сотни мелких `fread` по SD.
  Теперь F3M ячейки, LOD-блоки и `.game` читаются **одним** проходом в
  память и разбираются через `fmemopen`; `.t3x` тоже читается в память и
  импортируется `Tex3DS_TextureImport`. На Azahar коллизия стала 67–93 мс
  (было 1,1–1,4 с), чтение ячейки — 250–435 мс. Лог New 3DS до фикса
  обрывался после `mesh 2` — это был не крэш, а ожидание очередного
  медленного чтения.
- **Детерминированная задержка SD.** `read_delay.c`: `readdelay.txt`
  (`<мс> [<КиБ>]`, например `20 32`) и `readchunk.txt`; перед каждым
  чанком выполняется `svcSleepThread`. Без файла — быстрый путь одним
  большим чтением. Это позволяет воспроизводить 1/5/20/100 мс на
  SSD/эмуляторе; задержка применяется к F3M, LOD, `.game` и текстурам.
- **Диагностика.** Отладочные файлы `nocollect.txt` (не освобождать текстуры),
  `texrefs.txt` (лог refcount’ов), `loadtrace.txt` (фазы загрузки мешей).
  В обычном логе — `slow mesh`, `slow collision`, `slow texture` (>40 мс) и
  `fps/worst ms` каждые 300 кадров.
- **Замер (Azahar, 400 % CPU, Goodsprings, 1800 кадров `autoplay=turn`):**
  5 resident + 9 LOD, ~26–35 FPS, `worst` 42–46 мс в обычных окнах. С
  `readdelay.txt = 20 32` — чтение ячейки 1,5–1,7 с, текстур 50–250 мс,
  стриминг не рвётся. Тесты: 103.
- **Сборка:** `2026-11-10T15:53:57Z-c1bac7194c8c`; `fnvload.3dsx` SHA256
  `756B843FA60C67D754AE5646FC9CFAA7BCD76721875306B14F8E576DD58BCADC`.
  Ассеты `D:\fnv-world-goodsprings` (LOD без вырезания, 16 блоков, 26396
  треугольников); копия для карты — `H:\3ds\fnvviewer\world`. На карте
  `H:\3ds\fnvload.3dsx` (эта сборка), `worldonly.txt` и тестовый
  `spawn.txt`; `readdelay.txt` на карте нет.
- **Azahar, профиль точности:** CPU clock 100 %, CPU/Shader JIT off,
  Software renderer, native 1x, GameControlled sampling, NoFilter, LLE
  audio, deterministic async, exception handler/PICA debug/frame times on.
  Резервный быстрый конфиг — `qt-config.ini.fast-backup`, профиль с GDB
  stub и pause-at-start — `qt-config.ini.max-accuracy-debug`. Важно:
  **Software-рендерер Azahar падает на нашей сцене** (процесс закрывается
  без лога), остальные настройки проверены на Vulkan. Для реального
  прогона переключить `graphics_api=2` (Vulkan) или взять fast-backup.

## Stage 5 M5f: мипы, чёрные точки и VRAM (2026-11-10)

- **Точки — это мипы.** Симптомы: пропадают при приближении, одинаковы на
  одинаковых столбах, не зависят от света/alpha/depth, исчезают в flat-color
  debug. Добавлен `sdmc:/3ds/fnv/nomip.txt`: после импорта текстуры
  `maxLevel = minLevel = 0`. С ним точки уходят, без него возвращаются.
  Базовый слой и декодированные ETC1-мипы чистые, поэтому это поведение
  выборки грубых уровней на GPU, а не «чёрные» тексели в файле.
- **Решение:** `convert_cell` пишет непрозрачные мировые текстуры **без
  мипов** (`mipmaps = not force_opaque`); cut-out (деревья, вывески, заборы)
  и terrain сохраняют мипы. Сигнатура мира `format: 15`, кэш текстур
  `settings.format = 9`. Мир пересобран. Общий набор `cutout_textures_seen`
  не даёт одной и той же текстуре получить разный формат в разных ячейках
  (общий `.t3x`-путь): cut-out всегда побеждает.
- **ETC1 vs ETC1A4:** `auto-etc1` у tex3ds смотрит на раскладку TGA, поэтому
  32-битный непрозрачный TGA всегда становился ETC1A4. `select_format`
  теперь явно выбирает `etc1` без альфы (вдвое меньше тексельной VRAM).
- **Padding:** `dilate_rgb` заполняет RGB в alpha=0 и в чистом чёрном padding
  DXT1-атласов (если чёрного ≤35 %) до ресайза/кодирования. Это чинит мипы
  оставшихся текстур и края cut-out.
- **VRAM:** `Tex3DS_TextureImportStdio(..., vram=true)` — текстуры живут в
  6 МиБ VRAM-пуле, при нехватке/фрагментации откат в linear.
  `f3m_texture_cache_collect()` освобождает текстуры, на которые не ссылается
  ни одна resident-ячейка (вызывается из `f3m_unload_cell`).
- **Замер (Azahar, 400 % CPU):** 5 resident-ячеек вместо 2–3, `defer` нет,
  51 текстура, linear free ~0,94 МиБ, VRAM free ~2,3 МиБ, ~40 FPS в статике.
- **Отладка:** `nomip.txt` (только уровень 0), плюс прежние
  `batchcolors/notex/noalpha/notrans`.
- Тесты: 103.
- **Сборка:** `2026-11-10T14:32:03Z-0e76456eb18a`, `fnvload.3dsx` SHA256
  `1528978054F3120E8AA55BF2AE1F7583C7809C36EA8DC3B164A61C8CC2E02145`;
  артефакты в `%LOCALAPPDATA%\Temp\opencode\fnv-m5f-2026-11-10T14-32-03Z-0e76456eb18a\`.

## Stage 5 M5e: чёрные «дыры» — alpha-щели атласа (2026-11-10)

- **Причина найдена.** Диффузные текстуры архитектуры — DXT5-атласы: в щелях
  между UV-островами alpha=0. `tex3ds`/ETC1A4 превращает такие тексели в
  **чёрные**, а билинейная фильтрация на краях островов затягивает их на стену
  → чёрные полосы/пятна. Проверено: magenta-текстура → пятна исчезают; та же
  текстура с alpha=255 → исчезают.
- **Исправление:** `convert_textures.convert_one(force_opaque=True)` ставит
  alpha=255 для текстур, которые не используются alpha-test/blend-мешами
  (`convert_cell` собирает `cutout_textures`). Формат кэша текстур `format: 3`
  (ключ включает `opaque`), сигнатура мира `format: 9`.
- Свет поднят: ambient (0.55,0.58,0.64), diffuse (0.50,0.47,0.42), тёплое
  солнце (1.0,0.90,0.75), небольшая emission-подложка (0.05,0.045,0.04) —
  тёмная выветренная краска больше не читается как дыры.
- Остались только мелкие чёрные точки (не связаны с текстурами; см. M5d).

## Stage 5 M5d: чёрные точки, strip-дегенераты, материалы (2026-11-10)

- **Вырожденные треугольники стрипов.** `NiTriStrips` содержат
  треугольники-сшивки с повторяющимися индексами. `nif.py` теперь их
  выбрасывает (и в `NiTriShapeData`); у `SCOLgsDocHouse02` было 4361 из 6559,
  у архитектуры минус ~30 % треугольников (и больше объектов влезает в бюджет).
  Сами чёрные точки это **не** убрало: они остаются и с белыми текстурами, и
  при выключенном свете/alpha/fog/clear. Точно установлено только, что они
  принадлежат батчу `craftsmansiding` и **пропадают в flat-color debug-режиме**,
  т.е. завязаны на текстурированный путь рендера. Дальше копать здесь.
- Debug-режим: `sdmc:/3ds/fnv/batchcolors.txt` рисует каждый батч плоским
  уникальным цветом (цвет = f(ячейка, mesh index), в лог пишется
  `render: batchcell ... colour ...`). Дополнительно:
  `notex.txt` (REPLACE текстуры, без света), `noalpha.txt` (alpha test/blend
  выкл.), `notrans.txt` (пропустить transparent-проход) — для локализации
  артефактов. Матрица тестов: длинные тёмные полосы на стене остаются во всех
  режимах — это **содержимое текстуры** `CraftsmanSiding/Home` (тёмная
  выветренная краска), а не дыры; мелкие чёрные точки (видны и с белыми
  текстурами) — отдельный, пока не закрытый артефакт.
- `NiMaterialProperty` в FNV — урезанный вариант Bethesda
  `Ambient, Diffuse, Gloss, Alpha, EmitMultiplier`; старый парсер читал поля
  со сдвигом (ambient→diffuse, diffuse→emissive, gloss→alpha). Исправлено;
  `NiVertexColorProperty` и минимум vertex-цветов теперь читаются для
  диагностики (`NifFile.vertex_color_props`, `vertex_color_min`).
- `conversion_signature` = `format: 8` (мир пересобирается).

## Stage 5 M5c: terrain — масштаб VHGT (2026-11-10)

- **Причина «кубической»/плоской земли.** `esm.decode_vhgt` умножал на 8 только
  float-offset, а байтовые дельты прибавлял как есть. Рельеф был **в 8 раз
  площе**, а ячейки — на собственных вертикальных «якорях»: общие рёбра соседей
  расходились на 28…434 юнита. `blend_terrain_edges`/`TerrainEdges` усредняли
  только кромку, поэтому на каждой границе ячейки возникал узкий (128 юнитов)
  вал/стена — визуально «кубики» и прямые обрывы вдоль сетки 4096.
- **Исправление:** `value += deltas[p] * LAND_DELTA_SCALE`. Проверено на
  WastelandNV, регион Goodsprings: 50 пар соседних ячеек — несовпадение общих
  кромок 0.000; `REFR.z - terrain` по 2227 ссылкам: медиана 0 (было −89…+187),
  p10 −26, p90 +32. VNML-нормали теперь сохраняются (blend ничего не двигает).
- `TerrainEdges.blend`/`blend_terrain_edges` не трогают вершину, если смещение
  < 0.01, и не пересчитывают нормали без реального сдвига.
- `conversion_signature` поднят до `format: 7` — старые каталоги мира
  пересобираются автоматически. **Готовые ассеты нужно переконвертировать**
  (`convert_world.py ... --region=-20,-2,-15,2 --rebuild`); старые `.f3m`/`.game`
  содержат плоскую землю.
- Тесты: 97; обновлены ожидания `test_esm` и новый
  `test_decode_vhgt_scales_deltas`.

## Stage 5 M5b: world render fidelity (2026-11-10)

- **Земля:** `esm.py` читает `BTXT`/`ATXT`/`VTXT`/`VCLR`/`VNML`;
  `terrain_bake.py` композитит 4 базовых квадранта и до 6 альфа-слоёв в
  одну `textures/terrain/<gx>_<gy>.t3x` (тайлинг 2.0/квадрант, VCLR-
  модуляция). Это вернуло дороги, песок и щебень Goodsprings.
- **Деревья:** `TREE` со `.spt` превращается в две скрещённые плоскости
  по `OBND` с `textures/trees/billboards/<edid>.dds`; 311 REFR в регионе.
- **Небо:** `convert_world.py` кладёт `textures/sky/nv_wastelanduppersky.t3x`
  (+ horizon clouds). Runtime рисует градиентный купол, проецирует облачную
  текстуру на верхнюю полусферу и включает PICA-туман 1..60000.
- **Свет:** направление солнца фиксировано в мире и переводится в view-space
  каждый кадр; ambient поднят до 0.48.
- **DXT3/DXT5 alpha:** `dds.py` терял альфа-блок (цветовой блок перезаписывал
  alpha 255). Теперь прозрачность сохранена: кусты-билборды, вывески, окна и
  стекло рисуются с alpha-test/blend, а не сплошными прямоугольниками.
- **Detail-карта земли:** поверх запечённого атласа runtime подмешивает
  базовую текстуру квадранта, тайлящуюся 8× (TEV stage 1, 25%); `FLAG_DETAIL`
  в F3M, `normal_tex` = detail-карта.
- **FPS:** backface culling по `two_sided` + frustum culling ячеек/LOD.
- **Память:** `CTRU_HEAP_SIZE` 72 МиБ (stage 3 требует запас), `CTRU_LINEAR_SIZE`
  12 МиБ; сумма 84 МиБ из 96 МиБ heap-области. 64/16 и 68/12 давали
  длительную паузу stage 3 на `LoadForm ~62k`, поэтому heap возвращён к 72,
  а linear увеличен за счёт VirtualAlloc-арены (она не используется).
- **Регион Goodsprings 30 ячеек** (512 terrain, 128 textures, cell budget
  25000): 808k треугольников, 16 LOD, ~35 МиБ на SD; Azahar 400% CPU:
  5 resident + 1 LOD, ~38 текстур, 3,5 МиБ linear free, **~30 FPS**.
- **Режимы:** `worldonly.txt` — free-fly; `worldgame.txt` (вместе с
  `worldonly.txt`) — тот же каталог, но с капсулой игрока, гравитацией и
  коллизией по resident-ячейкам. Двери пока не активируются.
- **Не сделано:** весь WastelandNV, погодные `WTHR`-пресеты, NPC, вода
  `NNAM`, object LOD, world-game переходы в интерьеры (двери уже пишутся
  в `.game`, но в `worldgame` не активируются).
- **Stage 3:** финальная сборка проходит `LoadDataFiles returned 1` на
  `FalloutNV.min.esm` (11,2 с, Azahar). Полный ESM в Azahar снова упирается
  в известное долгое чтение на `LoadForm 61591` (одинаково при 64/68/72 МиБ
  heap), поэтому heap возвращён к 72 МиБ; полный прогон на железе — за
  пользователем.
- **Сборка:** `2026-11-10T04:56:51Z-b282b7e056b5`; `fnvload.3dsx` SHA256
  `1C4570B417CC7BA9DB6887EDE07F9BB246E8A3AC08394E49F474EC3392532FB8`.
  Артефакты: `%LOCALAPPDATA%\Temp\opencode\fnv-m5b-2026-11-10T04-56-51Z-b282b7e056b5\`.
  Готовый регион: `D:\fnv-world-goodsprings` (258 файлов, 34,6 МиБ).
- Тесты: `python -B -m unittest discover -s tools/assets -p 'test_*.py'`
  — 96 тестов.

## Stage 5 M5: per-cell world (2026-11-10)

- `tools/assets/convert_world.py` конвертирует exterior WRLD в
  `cells/<gx>_<gy>.f3m` (F3M1) + `.game` (G5M1), `lod/<bx>_<by>.f3m`
  и `world.idx` (`W5M1`, writer/reader — `world_index.py`). ESM и BSA
  открываются один раз, модели/текстуры кэшируются между ячейками;
  `_world_cache.json` пропускает неизменившиеся ячейки, `--rebuild` —
  форсирует. Terrain-швы сглаживаются по соседним `LAND` без хранения
  всех мешей (`TerrainEdges`).
- Runtime: `world.c/.h` читает индекс, держит плюс-образный ring из
  5 ячеек и один LOD-блок, выгружает дальние до загрузки новых.
  `render_f3m` получил `f3m_load_cell_file`/`f3m_reload_cell_file` и
  path-keyed texture cache с refcount (общий для всех resident-ячеек).
  `game_data_read_scene`/`game_data_scene_free` дают per-cell G5M без
  глобального singleton; `collision_set_cell_source` направляет
  коллизию в resident-ячейки.
- Режим: `sdmc:/3ds/fnv/worldonly.txt` (пустой — каталог по умолчанию,
  строка с `/` — свой путь) запускает free-fly `world_run.c`.
  `spawn.txt` — `x y z yaw_deg [pitch_deg]`; `autoplay.txt` `look`
  стоит и вращается, иначе летит вперёд (1800 кадров).
- Проверено в Azahar (сборка `2026-11-10T02:08:42Z-86f517d0b697`):
  Goodsprings 30 ячеек (`--region=-20,-2,-15,2`), 16 LOD-блоков,
  ~19 МиБ на SD, 5 resident + 1 LOD, 28–31 текстура, linear free
  **2,0–2,5 МиБ**, ~23 FPS при 400% CPU; финальный прогон — 1800 кадров,
  `world: flew 1800 frames`, без падений. Дома (SCOL
  `SCOLgsDocHouse02`) и дороги рисуются.
- Ограничение: ячейка грузится целиком, а `--max-cell-triangles`
  (по умолчанию 20 000) отбрасывает часть объектов в плотных ячейках.
  Приоритет: SCOL/architecture (дома) → ACTI/CONT/TERM/FURN → декор;
  `--max-model-triangles` (40 000) отсекает гигантские SCOL (кукуруза,
  заборы). Следующий шаг — разделить terrain/props или резать props на
  под-чанки, чтобы держать все объекты при 1,5–2 МиБ запаса.
- Тесты: `python -B -m unittest discover -s tools/assets -p 'test_*.py'`
  — 86 тестов, включая `test_world_index.py` и `test_world_convert.py`.
- Опции: `convert_world.py --dry-run` перечисляет ячейки;
  `--cell-reports` пишет JSON на ячейку; `--no-normal-maps`,
  `--max-texture 64`, `--lod-max-texture 64` — рабочий бюджет для 3DS.

## Stage 5 M1/M2 (2026-11-10, играбельный terrain-срез)

- `esm.py` читает `REFR.XTEL` (`RefInfo.teleport`: form ID, позиция,
  поворот, flags) и держит `refs_by_id`; `RefInfo.teleport` покрыт тестом.
- `tools/assets/game_data.py` — writer/reader `G5M1`: terrain 33×33 на
  ячейку, spawn, двери (`XTEL`) и зарезервированные static shapes.
  `convert_area.py --game-data [--spawn x,y,z[,yaw]]` пишет `area.game`
  рядом с `area.f3m`; двери ищутся по мировой позиции (persistent REFR).
- Runtime разделён: `render_f3m.c/.h` (F3M1/F3M2 + GPU + draw),
  `stream.c/.h` (кольцо 3×3 + lod), `game_data.c/.h` (G5M1),
  `collision.c/.h` (terrain heightfield), `player.c/.h` (капсула,
  гравитация, ввод), `hud.c/.h` (нижний экран), `game.c/.h` (fixed step).
  `render_test.c` остался debug-просмотрщиком.
- Режимы: `play.txt` — stage 5 после stage 3; `gameonly.txt` — сразу
  stage 5; `renderonly.txt` — stage 4; `autoplay.txt` — unattended
  (1800 кадров, идёт вперёд и поворачивает).
- Проверено в Azahar (сборка `2026-11-10T…`, Goodsprings 3×3,
  `area.game` 40 504 байт, 14 дверей): 600 кадров, игрок на terrain,
  `grounded 1`, streaming 10 resident, linear free 6,77 МиБ → 1,05 МиБ,
  FPS ~30 на 100% CPU. Stage 4 после refactor тоже 600 кадров без ошибок.
- Ограничение этой вехи: статика (стены/дома) и двери ещё не
  обрабатываются — M3 (bhk) и M4 (`interact.c` + interior scene) дальше.

### Stage 5 M3 (2026-11-10, static collision)

- `nif.py` читает bhk: `bhkCollisionObject` → `bhkRigidBody(T)` →
  `bhkMoppBvTreeShape` → `bhkPackedNiTriStripsShape`/`hkPackedNiTriStripsData`,
  а также box/convex/capsule/sphere/list/transform. Havok-геометрия
  масштабируется на `HAVOK_SCALE = 7.0`; convex/capsule/sphere сводятся к OBB,
  packed tri-strips остаются треугольниками.
- `convert_area.py --game-data` пишет в `area.game` 61 shape / 3852
  треугольника для Goodsprings 3×3; каждый shape имеет world AABB.
- Для финальной площади `--include-ref 0x1055e0` (салун) и
  `--include-ref 0x10636f` (дверь) добавляют persistent-REF, которые не
  попадают в `--max-refs`: 8 ячеек, 70 shape / 4602 треугольника,
  `area.f3m` 4,35 МиБ, `area.game` 128 552 байта, budget OK.
- `collision.c`: OBB против AABB игрока (15-осевой SAT) и triangle mesh
  (sphere samples вдоль капсулы); горизонтальные поверхности выше terrain
  поддерживают полы зданий, дороги остаются за terrain heightfield.
- Проверено в Azahar: спавн на полу салуна (`spawn.txt`), игрок упирается
  в стену и скользит вдоль неё, сквозь стену не проходит. В финальной
  площади спавн в Goodsprings (`-71680, 2048`) стоит на terrain.
- Сборка `2026-11-09T22:25:45Z-4bffe17c10c6`, `fnvload.3dsx` SHA256
  `B87F73D6737CC97A0715905C3744BDC506683D290D627B5A1DAECFC1A2518FA2`.
  Azahar: Goodsprings, 7 resident, linear free ~1,9 МиБ, FPS ~20 при
  100% CPU (финальная площадь больше прежней 3×3).

### Stage 5 M4 (2026-11-10, двери и interior)

- `convert_area.py --interior <cell>` собирает `interior.f3m` (F3M1) +
  `interior.game` (G5M interior-сцена). Для салуна: `GSProspectorSaloonInterior`,
  `--center 470,492 --radius 800 --signatures STAT,FURN,DOOR,ACTI,CONT,TERM`,
  `interior.f3m` 2,79 МиБ, `interior.game` 110 254 байта, 123 shapes.
- `interact.c`: луч из камеры 128 units по AABB дверей; prompt «A: open»
  на нижнем экране; `A` запускает fade (12 кадров), загрузку второго мира
  и постановку игрока в `XTEL.dest_pos`/`dest_yaw+π`.
- `game.c`: exterior `area.f3m` ↔ interior `interior.f3m`; после перехода
  30 кадров cooldown и settle. Дверные bhk-боксы исключены из collision.
- `resolve_floors`: отдельный проход по горизонтальным треугольникам после
  статики; обнуляет `vel.z`, поэтому игрок стоит на полу интерьера.
- Проверено в Azahar: цикл `салун ↔ улица` несколько раз,
  `interior 1/0`, `grounded 1`, без падений и утечек; linear free
  ~1,9 МиБ после каждого перехода.
- **V-flip:** tex3ds/PICA200 используют bottom-left origin (`v=0` — низ
  текстуры), а NIF/Gamebryo — top-left (D3D). Поэтому V инвертируется
  (`v' = 1-v`) по умолчанию. Без этого атласные надписи берут не те
  строки атласа: «PROSPECTOR SALOON» на салуне превращалась в мусор.
  `--no-flip-v` оставлен для отладки. Ассеты пересобраны; проверено в
  Azahar — надпись на салуне читается.
- Сборка `2026-11-09T23:46:33Z-3fbb48a0101b`, `fnvload.3dsx` SHA256
  `F6A142B209F376A264A32B605A449A512FC1FFE052C19481C1BB6045BAEE0785`.
- **Дальше — M5:** полный рендер мира. `convert_world.py` пишет per-cell
  `cells/<gx>_<gy>.f3m` + `.game` и `world.idx`, все renderable-объекты;
  runtime грузит ячейки из каталога с общим texture cache и LOD. План —
  `docs/PLAN-stage5.md`, §10 (M5).

## Cell pipeline (2026-11-09, stage 4 рисует настоящую ячейку)

- Добавлен офлайн-путь «ESM → NIF → F3M1»:
  - `tools/assets/esm.py` — минимальный TES4/ESM reader (GRUP, сжатие, XXXX,
    CELL/REFR/MODL);
  - `tools/assets/cell_probe.py` — инвентаризация ячеек;
  - `tools/assets/convert_cell.py` — сборка одной интерьерной ячейки;
  - `tools/assets/f3m.py` — общий writer/reader F3M1;
  - `tools/assets/gamefs.py` — единый индекс loose/BSA;
  - `nif.py` — подклассы NiNode, `NiAlphaProperty`, `NiStencilProperty`,
    `BSShaderNoLightingProperty`, fallback UV/normal, флаги alpha/unlit.
- Пилот `RanchHouseInterior03` (`0x0010561A`): 26 REFR, 25 с геометрией,
  10 базовых форм (AudioMarker пропускается), 5 текстур, 5206 вершин /
  9047 треугольников; `cell.f3m` 221 299 байт, текстуры 192 105 байт.
- `platform/fnvload` stage 4 выбирает `sdmc:/3ds/fnvviewer/cell.f3m`
  (fallback — `scene.f3m`), читает `camera.txt`, рисует opaque, затем
  transparent (`C3D_AlphaBlend`, без записи depth), `MAX_MESHES=64`.
- **Проверено в Azahar** (сборка `2026-11-09T12:54:28Z-5664f83dc605`):
  `LoadDataFiles returned 1`, `Stage 3 finished (258.3 s)`,
  `stage 4: scene sdmc:/3ds/fnvviewer/cell.f3m`,
  5 мешей (1 transparent), 600 кадров, `linear free 6775808 -> 5899008`.
- **Проверено на New 3DS** (та же сборка `5664f83dc605`):
  `LoadDataFiles returned 1`, `Stage 3 finished (900.2 s)`,
  `stage 4: scene sdmc:/3ds/fnvviewer/cell.f3m`, 5 мешей (1 transparent),
  `render: 3044 frames`, `linear free 6775808 -> 5899008`.
  Краш-дампа нет; в логе только ожидаемые `MISSING`-заглушки и
  `ClearIdleData: skipped`. Ячейка отрисована на железе.
- `fnvload.3dsx` SHA256:
  `9648828620F15CADA6C720D1AC58A9DC6ADA3194E9146B91E750590491D59AC7`.

Команды:

```bash
python tools/assets/cell_probe.py --game "D:/.../Fallout New Vegas enplczru" \
    --cell RanchHouseInterior03 --details
python tools/assets/convert_cell.py --game "D:/.../Fallout New Vegas enplczru" \
    --cell RanchHouseInterior03 --out D:/fnv-cell --max-texture 256
python tools/assets/test_assets.py
python tools/assets/test_esm.py
python tools/assets/test_cell.py
```

Ограничения MVP: только `FalloutNV.esm`; exterior/water/portals/LOD нет;
transparent-батчи не сортируются по треугольникам; зеркальные UV-острова
ломают handedness TBN (PICA200 выводит bitangent как `N x T`).

## Быстрые прогоны (2026-11-09)

Добавлены два opt-in режима, чтобы не ждать 15 минут на каждом изменении
`cell.f3m`/камеры/текстур:

- **`sdmc:/3ds/fnv/renderonly.txt`** — `main.cpp` пропускает стадии 0–3 и
  сразу вызывает stage 4. В Azahar это секунды; полный stage 3 не нужен.
  Удалить файл — вернуться к обычному запуску.
- **`sdmc:/3ds/fnv/master.txt`** — имя мастер-файла в `Data/` (одна строка).
  Позволяет держать на карте полный `FalloutNV.esm` и тестовый
  `FalloutNV.min.esm`, переключаясь без переименования 245 МиБ.
- **`tools/assets/trim_esm.py --minimal`** — мастер только с одной ячейкой:
  ~9,9 МиБ вместо 245 МиБ. Проверено:
  - native `fnvemu`: `LoadDataFiles returned 1`, 6 с (полный — 401 с);
  - Azahar: `LoadDataFiles returned 1`, `Stage 3 finished (18.1 s)`
    (полный — 258 с), stage 4 — 600 кадров.
  Это тестовый мастер, не для игры: нет WRLD и большинства групп.

На карте уже лежат `FalloutNV.min.esm` и `master.txt` с
`FalloutNV.min.esm`; полный `FalloutNV.esm` не тронут. Для полного прогона
удалить/переименовать `master.txt`. Актуальная сборка:
`2026-11-09T13:55:58Z-1a48b956305f`, SHA256 `fnvload.3dsx`
`6D7668490173A074D4FEDAC60F9100B97749DB9BE4750129DEF377EE03EAB703`.

## Несколько ячеек (F3M2, 2026-11-09)

- `tools/assets/convert_cells.py` собирает несколько ячеек в `cells.f3m`
  (контейнер F3M2) + общий `textures/`; `cell.f3m` остаётся fallback.
- `render_test.c` читает F3M2, держит в памяти только текущую ячейку и
  переключает L/R; `autocycle.txt` переключает каждые 240 кадров для
  unattended-прогонов.
- Проверено в Azahar: 3 ячейки (`RanchHouseInterior03`,
  `NovacMotelRoomQueen1`, `QJMachineShop`), 83 меша, все три загружаются и
  переключаются без ошибок; `cells.f3m` 2 619 258 байт, текстуры 2 788 580
  байт. F3M1 `cell.f3m` по-прежнему работает.
- Сборка `2026-11-09T14:17:37Z-88136f4ce963`, SHA256 `fnvload.3dsx`
  `50806A942C617563D255EAB54DDDE7713E4E56CD83EED0849B32435EB66D828F`.
  На железе multi-cell ещё не проверен.

## Материалы: alpha test, unlit, normal maps (2026-11-09)

- `NiAlphaProperty` теперь даёт не только blend, но и test + threshold +
  test function (биты 9, 10-12, следующий байт). Функция сохраняется в F3M
  (flags bits 16-19 как func+1; 0 = старые файлы, трактуется как GREATER) и
  маппится в `GPU_TESTFUNC` (порядок Gamebryo и PICA200 разный). Blend и test
  могут сочетаться.
- `BSShaderNoLightingProperty` больше не пропускается по умолчанию: runtime
  отключает fixed-function lighting и модулирует текстуру белым.
  `--skip-unlit` оставлен для сравнения; `--include-unlit` — no-op.
- Normal maps: слот 1 `BSShaderTextureSet` читается как normal map. Конвертер
  пишет их отдельно в RGB8 (`--max-normal`, по умолчанию 64 для ячеек и 256
  для одной модели) — блочное сжатие портит векторы. Tangent считается из
  позиций/UV при записи F3M.
- PICA200 делает bump в lighting unit: `C3D_LightEnvBumpSel(1)`,
  `GPU_BUMP_AS_BUMP`, normal map в texture unit 1. Vertex shader собран из
  `examples/3ds/graphics/gpu/normal_mapping` и выводит `texcoord1` +
  normal-quaternion.
- Формат F3M1/F3M2 поднят до версии 2: `u32 flags`, `u32 normal_length`,
  `char normal[]`, 11 float на вершину (`+ tx ty tz`). Runtime читает и
  версию 1 (без tangent — подставляется перпендикуляр к нормали).
- `DDS`: добавлены BC4/BC5 (ATI1/ATI2), Z восстанавливается из XY.
- Бюджет: `--max-texture 256`, `--max-normal 64`; для `NovacMotelRoomQueen1`
  это ~0,7 МиБ GPU на normal maps. `--max-normal 128` даёт ~2,9 МиБ и может
  не влезть в линейную кучу 8 МиБ вместе с геометрией и diffuse.
- Unlit-плоскости окон (`BSShaderNoLightingProperty`, пустая glow-карта,
  emissive = 1) теперь не выбрасываются: цвет берётся из
  `NiMaterialProperty.emissive`, runtime рисует их через `GPU_REPLACE` при
  **привязанном** light env. Маркеры (`*Marker*`) по-прежнему пропускаются.
- **Важный порядок отрисовки:** если unlit/untextured-меш нарисовать первым в
  TEV-проходе, PICA200 начинает отдавать белый цвет для последующих lit-мешей
  (диффузная текстура «исчезает»). Runtime рисует сначала все textured-меши,
  затем untextured; `f3m._draw_order` пишет файл в том же порядке. Проверено
  в Azahar: Ranch снова с обоями и окнами, без белой заливки.
- Проверено офлайн: `RanchHouseInterior03` (8 батчей, 6 normal maps,
  3 alpha-test, 1 unlit), `NovacMotelRoomQueen1` (50 батчей, 44 normal maps)
  и `QJMachineShop` (31 батч, 28 normal maps) собираются в F3M2; тесты
  `test_assets.py`/`test_cell.py` зелёные.
- Blend-режимы `NiAlphaProperty` (source/dest AlphaFunction) сохраняются в F3M
  (flags bits 20-23/24-27 как func+1) и применяются per-mesh: аддитивные
  эффекты (`SRC_ALPHA, ONE`) больше не рисуются как обычный alpha-blend.
- Unlit-textured модулируется константой (материальная alpha/tint),
  unlit-untextured — `GPU_REPLACE`; мип-фильтр текстур — linear.
- Собрано: `2026-11-09T15:27:10Z-1d3ffc90b36d`, `fnvload.3dsx` SHA256
  `463DB8258E1205FE71450DD5949AB8EB0C205CE88A040FA08408CD6089862C0A`.
  `cells.f3m` (v2, 3 380 882 байт) и текстуры разложены в `D:/fnv-cells` и
  Azahar SD; `fnvload.3dsx`/`fnvviewer.3dsx` — в Azahar. В Azahar Ranch
  проверен: обои, пол и окна на месте, белой заливки нет.
- **На железе step 1 подтверждён** (сборка `1d3ffc90b36d`): 3 ячейки,
  2246 кадров, текстуры на месте, краш-дампа нет. Скриншоты Luma —
  `H:/luma/screenshots/2011-01-04_14-28-56.803_top.bmp` и соседние.

## Exterior: `area.f3m` (2026-11-09)

- `esm.py`: читаются `WRLD` (EDID), exterior-`CELL` с `XCLC` (grid x/y),
  `world_id`, `exterior_cells()`, `world_by_edid()`, `cells_near(x,y,r)`.
  Exterior REFR уже попадали в общий `_refs_by_cell`, отдельный парсер не нужен.
- **Исправлен разбор VHGT.** Байтовые дельты накапливаются внутри строки, а
  первый vertex каждой строки отсчитывается от первого vertex предыдущей
  строки, а не от последнего. Старый плоский `cumsum` искривлял каждую строку:
  у Goodsprings медиана `|REFR.z - terrain|` была 9348 юнитов, после исправления
  — 19. Соседние ячейки теперь совпадают по форме общих рёбер (std 0); остаётся
  постоянный перепад высот на границе (до ~1.9 тыс. юнитов), его сглаживает
  усреднение общих вершин (рёбер и углов) в `convert_area.blend_terrain_edges`.
  После сглаживания шов между terrain-мешами — 0 юнитов.
- `convert_area.py`: выбирает exterior-ячейки в радиусе вокруг точки/ячейки,
  запускает `convert_cell.py` с фиксированным `--center/--radius` (фильтр по
  ближайшим REFR), сливает per-cell F3M1 в один `area.f3m` + общие текстуры,
  пишет `area.json` и камеру сверху/со стороны (не eye-level, иначе земля и
  объекты ниже фрустума).
- `--max-refs` теперь оставляет **ближайшие** REFR, а не первые по порядку ESM.
- Stage 4 порядок: `area.f3m` → `cells.f3m` → `cell.f3m` → `scene.f3m`.
  Чтобы вернуться к интерьерам, удалить/переименовать `area.f3m`.
- **Terrain:** `LAND`/`VHGT` → сетка 33×33 (128 юнитов), нормали из высот,
  UV тайлятся (`--land-uv`, по умолчанию 16). Базовая текстура —
  `LTEX.TNAM → TXST.TX00`. `convert_area` включает terrain по умолчанию,
  `--no-land` отключает.
- **Вода:** `CELL.XCLW` (высота; `+FLT_MAX` = воды нет) и `CELL.XCWT`
  (WATR). Из WATR читаются `NNAM` (normal/noise-карта), `ANAM` (opacity) и
  `DNAM` (shallow/deep/reflection RGB). Плоскость воды красится по shallow-цвету
  из DNAM (alpha-blend + two-sided); `NNAM` пока не используется, потому что
  в простом lit-проходе bump-карта без water-шейдера даёт красную плитку.
  Для ячеек без `XCWT` берётся `NVCleanWater`. `convert_area` включает воду по
  умолчанию (`--no-water`, `--water-alpha`, `--water-uv` — repeats для будущей
  normal-карты). Runtime рисует water-меши первыми в transparent-проходе;
  текстуры теперь с `GPU_REPEAT` (иначе тайлящиеся UV земли обрезаются).
- **ABGR:** TEV-константа на PICA200 хранится как ABGR, а `render_test.c`
  паковал RGBA. Белые/серые меши не выдавали ошибку, а зелёная вода
  рендерилась бордовой. Исправлены `load_mesh` и `C3D_TexEnvColor`.
- **LOD:** `meshes\landscape\lod\<world>\<world>.level4.xN.yN.nif` — блок 4×4
  ячейки, один меш и одна текстура на блок. `convert_area` берёт блоки вокруг
  выбранных ячеек (`--lod-rings`, по умолчанию 1), отбрасывает треугольники,
  целиком накрытые high-res ячейками (только там, где реально есть terrain;
  под ячейками без `LAND` LOD остаётся), и опускает LOD на `--lod-z-offset`
  (16) для борьбы с z-fighting. Текстуры LOD — ETC1, `--lod-max-texture 128`.
  `--no-lod`, `--lod-max-blocks 24`.
- **DDS:** исправлены смещения в `_uncompressed` (RGBBitCount читался из маски);
  вода в FNV — несжатый `RGB32`, раньше падала с «bit count 16711680».
- **Test Goodsprings 3×3** (`--radius 3000 --max-refs 10 --max-texture 128
  --max-normal 32 --lod-max-texture 64`): 9 ячеек, 39 батчей
  (после слияния материалов через границы ячеек), 76 001 вершина,
  162 584 треугольника; `area.f3m` 4 324 117 байт, текстуры 353 664 байта,
  оценка GPU 4,73 МиБ. Лимит площади поднят до 5 МиБ (файл) / 7 МиБ (оценка),
  чтобы LOD не считался ошибкой.
- **Вода, проверка на реальной ячейке** `0x000DDEE4` (Lake Mead, grid 7,14,
  XCLW 3000, NVCleanWaterNoReflect): 1 ячейка + 9 LOD-блоков, 13 батчей,
  12 237 вершин, 41 455 треугольников, `area.f3m` 788 551 байт.
- **Проверено в Azahar** (сборка `2026-11-09T20:04:13Z-f32f8686800d`,
  SHA256 `B99CDC4240B6F97865885D960BB17FA56E8EDEACAD0F4AD75A30E487F30B23E5`):
  Goodsprings 3×3 и Lake Mead грузятся, 600 кадров, `MISSING`/ошибок текстур
  нет. Снимки окна Azahar (PrintWindow) подтвердили: high-res terrain с
  объектами, LOD-горы на горизонте, вода — зелёная плоскость на XCLW.
  Найден и исправлен ABGR-баг TEV (вода была бордовой).
- **Streaming по камере:** `convert_area.py --stream` пишет F3M2, по одной
  записи на ячейку (`cell_<gx>_<gy>`) плюс запись `lod`. Runtime распознаёт
  имена, держит кольцо `s_stream_radius=1` (3×3) вокруг камеры и `lod`,
  дальние ячейки выгружает. Камера свободная: circle pad — движение,
  D-pad/C-stick — поворот; `autocycle.txt` двигает камеру вперёд для
  unattended-прогонов. В Azahar: 600 кадров, resident 4 → 10 → 7 → 4,
  linear free 4,9 → 1,05 → 3,5 МиБ, ошибок нет; `D:/fnv-area-stream`
  (10 записей, 4 326 671 байт).
- Следующий шаг — проверка streaming на New 3DS и multi-layer terrain
  (`ATXT`/`VTXT`), если швы по текстурам будут мешать.




## Обновление upstream (2026-11-09, stage 3 восстановлен)

- Актуальный `fnv_decomp` `91e1b6e8d8bb` собран заново: **2887 из 2989** unit'ов
  (decompcc -> stitch -> dataextract -> make). Сборка `039b65ba23c9`
  (`2026-11-09T12:19:48Z`).
- **Stage 3 снова проходит на обоих стендах:**
  - native `fnvemu`: `LoadDataFiles returned 1`, `fnvemu: finished`,
    `result: exited normally`, 191 с;
  - Azahar (3DS): `LoadDataFiles returned 1`, `Stage 3 finished (464.6 s)`,
    следом stage 4 дорисовал тестовую модель.
- Причина серии падений — **потерянные при upstream-переименованиях обходы**, а не
  отдельные баги. Сравнение старых рабочих объектов (`fnvload/fnvload/obj`) с
  новыми показало, что ABI-патч `FNV_VSLOT_THIS` для виртуальных аллокаторов не
  перенесён на новые имена: `AllocateZeroedMemory` снова читал размер из `this`
  (vtable-указатель `0xC5B520`), поэтому каждый `AddString` выедал ~12.9 МиБ и
  stage 3 падал в `memset(NULL)`. Возврат: `tools/decompcc/forkfix/vslot_this.py`.
- Остальные guard'ы/обходы, добавленные после аудита:
  `tools/decompcc/forkfix/stage3_guards.py` (facegen reset, null `g_thePlayer` в
  `SortTopicList`/`CharacterProgression_InitializeData`), `platform/src/shims.c`
  (FormHeap zeroing, `TESDataHandler` 0x400→0x2000 в `main.cpp`/`emu_main.c`,
  dummy region manager, map `buckets==0`, `??_G` для `ExtraXTarget` и
  `TESPatrolPackageData`, `TESAmmo_GetAmmoEffectList`).
- Локальные правки upstream: `tools/decompcc/fork-patches/0100-upstream-2026-11-09-build-fixes.patch`
  плюс два скрипта выше (запускать после `0100`).
- Запуск отладчика: путь к игре в `run.sh` **обязательно в кавычках** (пробелы в
  `Fallout New Vegas enplczru`); иначе `FNV_ROOT` обрезается и master file «не найден».

## Статус

- **Stage 3 проходит на всех трёх стендах** (сборка `a440d72e6f4c`): Azahar
  (`LoadDataFiles returned 1`, `Stage 3 finished.`), native `fnvemu`
  (`LoadDataFiles returned 1`, `exited normally`, 465 с), **New 3DS**
  (`LoadDataFiles returned 1`, лог `H:\3ds\fnv\fnvplat.log`).
  На железе последний watchdog — `alive 399` (≈33 мин на `LoadForm 66552`),
  затем загрузка завершилась; нового crash-дампа нет.
- **Первый рендер на железе работает.** `platform/3dsviewer` загружает
  `scene.f3m` + `.t3x`, сконвертированные `tools/assets/convert_model.py`, и
  рисует статическую модель (проверено на `snowglobedisplay.nif`:
  366 вершин, 741 треугольник, текстура 512×512 ETC1).
- **Stage 4 работает на железе** (сборка `210f0f6c4484`): после
  `LoadDataFiles` тот же процесс инициализирует citro3d, грузит
  `sdmc:/3ds/fnvviewer/scene.f3m` и рисует модель. Пользователь подтвердил:
  рендер нормальный, артефактов нет.
- **Причина прежних зелёных артефактов — формат верхнего экрана, а не текстура.**
  `consoleInit(GFX_TOP)` в libctru переключает экран на **GSP_RGB565_OES**
  (2 байта на пиксель), а render target выводит **RGB8** (3 байта).
  Stage 4 теперь переносит консоль на нижний экран, возвращает верхнему
  `GSP_BGR8_OES`, включает двойную буферизацию и вызывает
  `gfxSwapBuffersGpu()`/`gspWaitForVBlank()` до первого кадра.
  Проверка порядка `C3D_Init` до импорта текстур (сборка `20f1510688b6`)
  проблему не решила.
- **Предыдущая сборка `1ec8fc75ff96` на железе упала** на `LoadForm 66552`:
  дамп 37, `PC=0x004cb764` (`TESForm::GetFormType`, `r0=0`),
  `LR=0x0051e6f8` (`InitReference`). Причина — шим `GetUsesLeveledTemplate`
  делал lazy-init значения из `+0x24`, не проверив, что это шаблон типа
  `0x2C/0x2D`. На консоли «мусор» прошёл эвристику (heap + vtable),
  в эмуляторах — нет.
- **Последняя железная проверка Stage 3 — сборка `a440d72e6f4c`**
  (`H:\3ds\fnvload.3dsx` тогда содержал её; лог —
  `fnvload build 2026-11-08T23:15:08Z-a440d72e6f4c`).
- **Логирование ручного режима исправлено в `2797b3a0c8d5`:** `wait_start()`
  теперь пишет сообщения через `SAY`, поэтому `Stage 3 finished` и приглашения
  попадают в `fnvplat.log` и без `auto.txt`.

## Успешная сборка

- ID: `2026-11-09T02:45:26Z-210f0f6c4484` (Stage 3 + Stage 4, экран RGB8)
- Артефакты:
  `%LOCALAPPDATA%\Temp\opencode\fnv-stage4-format-2026-11-09T024526Z-210f0f6c4484\`
- `fnvload.3dsx` на SD (`H:\3ds\fnvload.3dsx`), SHA256
  `D26A93521955100F7AD026C330D58C3169F64EE71CF6582F7AED921DA5CB243A`.
- **Проверено на железе:** Stage 3 `LoadDataFiles returned 1` (1816 с),
  Stage 4 — 1181 кадр, рендер без артефактов.

## Что было исправлено

1. **Сборка больше не превращает runtime в ловушки.**
   `platform/fnvload/tools/gen_named_traps.py` не мог открыть `libctru.a` по MSYS-пути
   внутри response-файла и молча делал trap из `initSystem`/`consoleInit`. Теперь пути
   нормализуются через `cygpath`, ошибка `nm` фатальна, а `tools/verify_boot.py`
   проверяет startup-символы и границы секций после линковки.

2. **Null-player getter.**
   `__fnv_F_0089f4e0` (`PlayerCharacter::GetGrabObject`) не падает при `g_thePlayer == 0`
   (дамп 35: `FAR=0x638`, деструктор `TESObjectREFR`).

3. **Azahar как быстрый стенд.**
   Локальный ESM (SHA256 `50991D...64E7C1`), `auto.txt` для запуска stage 3 без кнопок,
   `cpu_clock_percentage=400` (обязательно `\default=false`). GDB-стаб Azahar:
   `use_gdbstub=true`, порт 24689; обычные прогоны — `use_gdbstub=false`.

4. **3DS-специфичные bad-object guards** (`ce8b872`):
   - `__RTDynamicCast`: проверка vtable и первого слота — иначе прыжок в `defaultConsole`
     (`PC=0x00CBCB68`).
   - `FindIdleArrayEntry`: отклонение невалидного указателя списка (`0x1bb2`).
   - `--wrap __fnv_F_008a1760` (`Actor_GetCurrentWeaponAnimType`) и
     `--wrap __fnv_F_00445a10` (`QueueModelAnimations`): невалидный `actor=0x1bb2`
     не доходит до `HasHealth`/`GetActiveWeapon`.
   - `--wrap __fnv_F_00410020` (`BaseExtraList::RemoveExtra`): невалидный
     `apExtra=0x00C0E920` пропускается.
   - `--wrap __fnv_F_005f0b00` (`TESActorBase::GetHealth`): holder `this+0xb0 == 0`
     даёт 0 вместо `bx` в ноль.
   - `__fnv_F_00aa1460` заменён безопасным shim'ом с логом `delete begin/end`
     (диагностика освобождения списка анимаций).

5. **Native-эмулятор** (`e09fd30`): `tools/fnvemu/build.sh` передаёт те же четыре
   `--wrap`, иначе `__real_*` не линкуются.

6. **Проверка типа шаблона в `GetUsesLeveledTemplate`** (`a440d72`).
   Шим `__fnv_F_0047cdb0` брал `*(self+0x24)` и запускал `fnv_lazy_init_form`,
   если указатель лежал в heap и его первый word был похож на vtable. Этого мало:
   на железе в поле оказался reference, его `InitItem` ушёл в `InitReference`
   с нулевой базой (`crash_dump_00000037`: `PC=0x004cb764`, `r0=0`,
   `LR=0x0051e6f8`). Теперь шим читает реальный тип формы и делает lazy-init
   только для `0x2C/0x2D` — ровно тех типов, которые принимает оригинальный
   `0x0047cdd0`. Дополнительно `--wrap __fnv_F_00401170` (`GetFormType`):
   null-форма возвращает 0 с записью в лог. Поведение больше не зависит от
   содержимого памяти, поэтому эмуляторы и консоль сходятся.

Коммиты: `ce8b872`, `9bc15f4`, `e09fd30`, `2674b97`, `a440d72` (и более ранние — в `git log`).

## Как повторить

### Возврат обходов после upstream

```bash
python tools/decompcc/forkfix/vslot_this.py --decomp /path/to/fnv_decomp
python tools/decompcc/forkfix/stage3_guards.py --decomp /path/to/fnv_decomp
```

Оба скрипта идемпотентны (`--check` показывает изменения без записи). После них
пересобрать затронутые unit'ы (`bsniallocator.cpp`, `nistandardallocator.cpp`,
`bsfacegenmanager.cpp`, `tesrace.cpp`, `tesdatahandler.cpp`), сшить их через
`merge-one.py` и пересобрать платформу. Признак успеха — `LoadDataFiles returned 1`.

### 3DS

```bash
# devkitPro MSYS2
cd /c/Users/vasya/Downloads/fnvload/fnvload
make -j4 EXE='D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru/FalloutNV.exe' \
         UNITS='C:/Users/vasya/Downloads/units.json'
```

Сборка: `C:\devkitPro\msys2\usr\bin\bash.exe /c/Users/vasya/AppData/Local/Temp/build3ds.sh`.
Не забыть синхронизировать `platform/src/*.c`, `platform/fnvload/Makefile`,
`platform/fnvload/tools/*` из репозитория в рабочую папку.

### Azahar

- SD: `%APPDATA%\Azahar\sdmc\3ds\fnv\`
  (`Data\FalloutNV.esm` — локальная копия, `Fallout.ini`, `auto.txt`;
  junction на `H:` больше не использовать).
- 3dsx: `%APPDATA%\Azahar\sdmc\3ds\fnvload.3dsx`.
- CPU: `cpu_clock_percentage\default=false`, `cpu_clock_percentage=400`.
- GDB: `use_gdbstub\default=false`, `use_gdbstub=true`, `gdbstub_port=24689`;
  `gdb-hang.cmd` делает `target remote localhost:24689` и блокирующий `continue`,
  затем `info registers`/`bt`.
- Лог приложения: `%APPDATA%\Azahar\sdmc\3ds\fnv\fnvplat.log`;
  лог Azahar: `%APPDATA%\Azahar\log\azahar_log.txt` (при исключении бывает ~100 МБ —
  удалять перед прогоном).

### Native fnvemu

```bash
wsl
cd ~/fnvemu
cp /mnt/c/Users/vasya/Documents/CELite/platform/src/shims.c \
   /mnt/c/Users/vasya/Documents/CELite/platform/src/msvcrt.c src/
./build.sh /mnt/c/Users/vasya/Downloads/fnvload/fnvload
FNVEMU_TIMEOUT=1100 ./run.sh "/mnt/d/SteamLibrary/steamapps/common/Fallout New Vegas enplczru"
```

`tools/fnvemu/build.sh` — источник истины для `--wrap`.

### Разбор аппаратного дампа

```bash
python tools/emu/luma_dump.py H:/luma/dumps/arm11/crash_dump_XXXXXXXX.dmp fnvload.elf
```

Печатает регистры (`pc`/`lr` с символами), ARM/Thumb-окно вокруг `pc` и адреса
стека, попавшие внутрь функций этого ELF. ELF и дамп должны быть от одной
сборки — сверять `fnvload build ...` в `fnvplat.log`. Добавить `--stack`,
чтобы увидеть все слова.

## Важные оговорки

- **Не считать Azahar доказательством железа.** Тайминги, неинициализированная память
  и SD могут отличаться; wrappers — защитные обходы, а не доказанная первопричина.
  Демонстрация: `1ec8fc75ff96` проходила оба эмулятора и падала на железе из-за
  мусорного указателя, который там прошёл эвристику `heap + vtable`. Проверять
  реальные типы/инварианты, а не «похоже на объект».
- **Долгая пауза ~33 минуты на `LoadForm 66552` — это реальное чтение**, не deadlock.
  Кэш чтения пробовали: он замедлил (`fnvemu` 847 с против 588 с; Azahar ~24 мин
  против ~13) и был откатан. Ускоряет `cpu_clock_percentage=400`.
- **`setvbuf` 64 КиБ не помогает** (проверено в Azahar, сборка `95bee43d4262`):
  загрузка не дошла до `LoadForm 66552` за 25 минут, тогда как с буфером по
  умолчанию доходила за 12–33 минуты. Доступ к ESM случайный, read-ahead только
  добавляет физических чтений. Следующий шаг — offset-keyed block cache с
  метриками (hit rate, число физических чтений), а не большой stdio-буфер.
  Stage 3 теперь печатает своё время: `Stage 3 finished (N.N s)`.
- **После `Stage 3 finished`** идут `MISSING` деструкторы (`_InitObj`, `AF3980`,
  `_obj_00af35e0` и т.п.) — это завершение процесса, к stage 3 не относится.
- **`auto.txt`** — opt-in. На аппаратном SD его может не быть; тогда приложение
  ждёт A/B. В Azahar он лежит в локальной папке.
- **`__fnv_F_00aa1460`** сейчас переопределён shim'ом, который зовёт игровой
  `__fnv_F_00401030`; в логе первые 20 `delete begin/end`. Если понадобится
  вернуть оригинал — убрать strong-определение и пересобрать, но сначала проверить,
  что stage 3 не откатится.
- **Текущая сборка подтверждена на железе** (`H:\3ds\fnvload.3dsx`).

## Следующие шаги

0. **План перехода к игре:** `docs/PLAN-stage5.md` — playable slice
   (игрок, коллизия, двери, HUD) на предварительно собранных F3M2 + `G5M`.
   Живые ESM/NIF, скрипты, AI и Jolt — этап 6.
1. **`cell.f3m` проверен на железе** (сборка `5664f83dc605`): stage 3
   `LoadDataFiles returned 1` за 900.2 с, stage 4 загрузил `cell.f3m` и отрисовал
   3044 кадра без дампа. Осталось визуально сверить комнату с игрой и решить,
   нужны ли правки камеры/материалов. Быстрый прогон с `FalloutNV.min.esm`
   и `master.txt` на железе ещё не проверен — ожидается ~минута вместо 15.
2. **Материалы готовы и проверены на железе** (alpha test, unlit, normal maps;
   см. раздел выше). Exterior: исправлен VHGT, добавлены вода и level4 terrain
   LOD; `area.f3m` собирается (Goodsprings 3×3 — 39 батчей / 162 тыс.
   треугольников / 4,3 МиБ) и проверен в Azahar (600 кадров, без missing).
   Streaming по камере (`--stream`, F3M2 + 3×3 ring) тоже проверен в Azahar.
   Осталось прогнать F3M1/stream на New 3DS и посмотреть швы/воду/LOD. Дальше —
   multi-layer terrain (`ATXT`/`VTXT`), если швы по текстурам будут мешать.
   Instancing не даёт выигрыша, пока ячейка укладывается в 5–50 draw calls.
3. Логирование ручного режима **исправлено** в `2797b3a0c8d5`.
4. Если железо снова упадёт: прислать `fnvplat.log` + дамп Luma, разобрать
   `tools/emu/luma_dump.py ... fnvload.elf`. Воспроизвести в Azahar
   (400%, локальный ESM), при необходимости включить GDB-стаб и снять `bt`.
5. После любого изменения снова прогнать native `fnvemu` и Azahar; не коммитить
   игровые ассеты/ESM/exe/`fnv_data.o`.


## 2026-11-11: original UI pass (M6b)

The HUD and lower screen now use art and typefaces from the retail game
instead of procedural placeholders:

- `tools/ui/build_ui_assets.py` extracts Monofonto Large and Fixedsys from
  `Fallout - Textures2.bsa`, pre-scales them for the 3DS, and packs the HUD /
  Pip-Boy icons into alpha atlases.  Generated C and `.t3x` files are
  committed, so `make` does not need the game for normal builds.
- The top screen is the amber New Vegas HUD: corner HP/AP meters, the original
  scrolling compass strip, ammo panel, discovery banner, stealth eye and
  minimal `[A] OPEN DOOR` prompt.
- The lower screen is a flat Pip-Boy 3000 page: `LVL/HP/AP/XP` status line,
  `STATS` and `ITEMS` pages with the Vault Boy head, SPECIAL icon row, original
  category icons, and underlined `STAT ITEMS DATA MAP` tabs.
- Host previews render both screens to PPM:
  `tools/ui/preview_top.c` and `tools/ui/preview_pipboy.c`.
- Tests: `test_pipboy` and `test_top_ui` pass; the save test's NPC link error
  is unrelated and comes from the in-flight NPC work.

See `docs/UI-ASSETS.md` for the pipeline and record layout.

## 2026-11-14: hardware crash / interior persistence / stream lifetime

Full audit: `build/audit/2026-11-14-hardware-fixes/`.

- Hardware dump `crash_dump_00000040` (build `2026-11-13T23:40:25Z-faef...`)
  was matched byte-for-byte to the paired ELF: `_free_r+0xC4` at vaddr
  `0x9EB2A8`, i.e. a wild pointer in `free()`, not a libc bug. Cause not
  proven; several ownership/validation defects were found and fixed.
- Azahar reproduces a second signature (camera right): `Undefined Instruction`
  in a created thread, `R0=&s_prefetch`, return address outside `.text`.
- Fixed: interior never loaded in the current tree (`f3m_load_cell_into` vs
  `f3m_load_cell_into` name mismatch -> named trap); interior went blank after
  ~1 s (`world_draw_interior` never reset the shared draw list); giant LOD
  vegetation was silently dropped (`>32767` vertices).
- Fixed: synchronous LOD/prop loads shared the incremental mesh state machine
  and its slice counter with the streamer; added `f3m_cell_load_busy()`.
- Fixed: failed texture imports left a half-initialised `C3D_Tex` that was
  later evicted and deleted, which made `linearSpaceFree()` jump to ~134 MiB.
- Added: mesh header/slice validation (`f3m_validate.*`), strict prefetch
  identity (path+offset+size), linear allocation ledger, character texture
  refcount release, capsule movement gate at the dataset edge / unloaded cell,
  unclamped `worst_ms`, rate-limited log flushing (200 ms).
- Converter: `XESP` is now parsed and `ref_state.py` resolves the supported
  initial enable state once per cell; unresolved chains are kept and reported.
  **World data was not regenerated yet.**
