# fnvload — первый запуск стартового кода игры на New 3DS

Этап 1: платформенный слой + все 1923 объекта игры + C++ статические инициализаторы exe (таблица `_initterm`).
Загрузки ESM здесь ещё нет — сначала смотрим, как далеко доходит инициализация.

## Нужно
devkitARM + libctru (MSYS: `pacman -S --needed python`), ваш `FalloutNV.exe`, `units.json`.

## Команды (MSYS, каждая строка отдельно, пути с прямыми слэшами)
```
make data EXE='D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru/FalloutNV.exe' UNITS='C:/fnv-tools/units.json'
make
```
`make data` читает ваш exe и ничего из него не копирует наружу; в конце печатает найденные таблицы инициализаторов.
Результат — `fnvload.3dsx` → на SD в `/3ds/`.

## Запуск
Лог: `sdmc:/3ds/fnv/fnvplat.log`. Последняя строка перед вылетом `static init i/N: 0xADDR` называет виновника.
Пришлите весь `fnvplat.log` (и `fnvload.map`, если просили).

## Быстрые прогоны

- `sdmc:/3ds/fnv/renderonly.txt` — пропустить стадии 0–3 и сразу рисовать
  `sdmc:/3ds/fnvviewer/cells.f3m` / `cell.f3m` (секунды вместо полного ESM).
  Удалите файл, чтобы вернуться к обычному запуску.
- `sdmc:/3ds/fnvviewer/area.f3m` — exterior-кусок мира, собирается
  `tools/assets/convert_area.py`; stage 4 предпочитает его остальным сценам.
  В area уже входят terrain (исправленный VHGT), вода (`XCLW`/`XCWT`) и
  level4 terrain LOD вокруг выбранных ячеек. Runtime рисует воду в
  transparent-проходе и включает `GPU_REPEAT` для тайлящихся текстур.
- `area.f3m`, собранный с `--stream`, — F3M2: `cell_<gx>_<gy>` + `lod`.
  Runtime держит 3×3 ячеек вокруг камеры и `lod`, дальние выгружает.
  Управление: circle pad — движение, D-pad/C-stick — поворот.
  `autocycle.txt` двигает камеру вперёд для unattended-прогонов (для
  ручного осмотра файл удалить). F3M1 `area.f3m` работает по-старому.
- `sdmc:/3ds/fnvviewer/cells.f3m` — несколько ячеек (F3M2). L/R переключают
  ячейки; в памяти держится только текущая. `sdmc:/3ds/fnv/autocycle.txt`
  переключает их каждые 240 кадров для unattended-прогонов.
- Формат F3M1/F3M2 — версия 2 (normal map, tangent, материал-флаги). Runtime
  ещё читает v1, но для новых материалов пересоберите сцены
  `convert_cell.py`/`convert_cells.py` (normal maps — RGB8, `--max-normal`,
  по умолчанию 128).
- `sdmc:/3ds/fnv/master.txt` — имя мастер-файла в `Data/` (одна строка,
  например `FalloutNV.min.esm`). Позволяет держать на карте и полный ESM, и
  обрезанный тестовый, не переименовывая 245 МиБ. Без файла используется
  `FalloutNV.esm`.
- Обрезанный ESM собирается на ПК:
  ```
  python tools/assets/trim_esm.py --esm ".../FalloutNV.esm" \
      --cell RanchHouseInterior03 --out D:/fnv-quick/Data/FalloutNV.min.esm --minimal
  ```
  С ним stage 3 в Azahar занимает ~18 с (полный — ~258 с); native `fnvemu` —
  ~6 с (полный — ~401 с). Это тестовый мастер: в нём только одна ячейка и
  минимальный набор глобальных групп, играть на нём нельзя.

## Stage 5: playable slice

- `sdmc:/3ds/fnv/play.txt` — после stage 3 запускает игру вместо debug-просмотра.
- `sdmc:/3ds/fnv/gameonly.txt` — пропускает стадии 0–3 и сразу запускает
  stage 5 (быстрая итерация на готовых `area.f3m` + `area.game`).
- `sdmc:/3ds/fnv/autoplay.txt` — unattended-прогон: игрок идёт вперёд и
  поворачивает, максимум 1800 кадров. Для ручной игры файл удалить.
- Ассеты: `sdmc:/3ds/fnvviewer/area.f3m` (F3M2, `--stream`) и
  `sdmc:/3ds/fnvviewer/area.game` (`G5M1`, `convert_area.py --game-data`).
- Управление: circle pad — ходьба, C-stick/D-pad — обзор, B — прыжок,
  X — присед, Y — бег/шаг, A — дверь, L/R — вкладки Pip-Boy, START —
  настройки, SELECT — выход. Нижний экран — живой Pip-Boy (см. ниже).
- В этой итерации работают terrain heightfield + bhk static shapes
  (`G5M`), двери (`XTEL`) и переход exterior ↔ interior: луч 128 units,
  prompt «A: open» на нижнем экране, короткий чёрный fade, загрузка
  `interior.f3m`/`interior.game` и возврат через дверь. Дверные bhk-боксы
  в коллизию не пишутся, чтобы не блокировать проём.
- `sdmc:/3ds/fnvviewer/interior.f3m` + `interior.game` собираются
  `convert_area.py --interior <cell> --game-data`.
- `sdmc:/3ds/fnv/spawn.txt` — отладочный override spawn: `x y z yaw_deg`.
- `autoplay.txt`: пустой — идёт прямо, `turn` — по кругу, `look` — стоит
  и вращается (удобно для дверного цикла), A нажимается каждые 120 кадров.
- V-координаты текстур инвертируются по умолчанию: tex3ds/PICA200
  используют bottom-left origin, NIF/Gamebryo — top-left (D3D). Без этого
  надписи из атласа читаются как мусор. `--no-flip-v` — только для
  отладки; `--flip-v` — устаревший no-op.

## Pip-Boy (нижний экран)

- Нижний экран — не консоль, а программный 2D-интерфейс 320x240 прямо в
  линейный BGR8-фреймбуфер (без VRAM-рендертаргета): статус-строка, вкладки
  STAT/ITEMS/DATA/MAP, подсказки и уведомления.
- В live-режиме мир продолжает симулироваться; `L/R` переключают вкладки,
  `START` открывает настройки, касание выбирает вкладку/строку/кнопку.
- `ITEMS` — модальный инвентарь: приостанавливает симуляцию
  (`PIPBOY_PAUSE_INVENTORY`), категории WEAP/ARM/AID/MISC/AMMO/FAV,
  `A` — использовать/надеть, `X` — фильтр, `Y` — избранное, `B` — закрыть.
  Данные идут через `PipBoyInventoryOps`; пока это демонстрационный набор,
  помеченный `DEMO`.
- `SETTINGS` (`START`) — модальные настройки (`PIPBOY_PAUSE_SETTINGS`):
  громкости-заглушки, чувствительность обзора, инверсия Y, тема
  GREEN/AMBER/BLUE, scanlines, flicker, debug HUD, вкладка по умолчанию,
  переназначение кнопок, сброс и возврат в игру.
- Настройки хранятся отдельно от сохранений в
  `sdmc:/3ds/fnv/pipboy.cfg` (версионированный `key=value`; битый файл
  заменяется значениями по умолчанию).
- `STAT` показывает уровень/HP/AP/XP/радиацию/состояние/эффекты/локацию/
  время и SPECIAL; `DATA` — квесты, журнал, локации и статистику; `MAP` —
  сетку мира, маркеры дверей, позицию игрока, панорамирование и зум.
- Debug HUD (в настройках) показывает позицию, ячейку, resident, FPS,
  linear free и тайминги UI. В лог каждые 300 кадров пишется строка
  `pipboy: tab ... update ... draw ... glyphs ... rects ... notify ...`.
- `sdmc:/3ds/fnv/events.log` — структурированный event-лог для отладки:
  `t=<ms> f=<frame> cat=<CATEGORY> event=<name> key=value ...`. Пишутся
  загрузка/выгрузка ячеек с байтами геометрии и временем, импорт текстур
  (VRAM/linear, бюджет 4 МиБ + 768 КиБ резерва), изменения streaming-ring,
  двери/переходы, сохранения, физика и heartbeat раз в 60 кадров с
  `linear_free`/`vram_free`/`heap_used`/`heap_free`/FPS/временами кадра.
  Разбор: `python tools/eventlog/analyze.py events.log`. Подробности:
  `docs/EVENT-LOG.md`.
- Тесты чистой логики (хост): `make -C tests run` — 152 проверки Pip-Boy +
  146 проверок верхнего HUD.
  Подробности: `docs/PIPBOY.md`, `docs/TOP-UI.md`.
- Верхний экран: игровой HUD (`top_ui.*`) — прицел по существующему лучу
  двери, prompt, компактные HP/AP/патроны, индикаторы урона, уведомления,
  диалог и маркеры. Мир остаётся главным; инвентарь/квесты/карта — только
  на нижнем экране. Отладочные файлы: `dialogue.txt` (демо-диалог) и
  `damage.txt` (периодический урон).
- **Стабильность stage 5:** консольный вывод отключается после перехода на
  GPU-экран (`os_log_console(0)`), иначе `plat_log` писал RGB565-текст в
  BGR8-фреймбуфер верхнего экрана. TEV-константы HUD помечаются dirty на
  каждый цветовой run, поэтому все элементы не красятся в первый цвет кадра.
  Геометрия выгружаемых ячеек освобождается только после
  `C3D_FrameBegin(SYNCDRAW)`. Текстурный кэш держит 4 МиБ VRAM + 768 КиБ
  резерва. Меши >32767 вершин и прозрачные меши >16384 треугольников
  (кукуруза/плотная растительность) по умолчанию пропускаются;
  `bigmeshes.txt` включает их обратно для проверки на железе.

## Stage 5 M5: per-cell world

- `sdmc:/3ds/fnv/worldonly.txt` — пропускает стадии 0–3 и запускает
  free-fly просмотр каталога мира. Строка с `/` в файле задаёт каталог,
  иначе используется `sdmc:/3ds/fnvviewer/world/`.
- `sdmc:/3ds/fnv/worldgame.txt` — тот же каталог, но с капсулой игрока,
  гравитацией и коллизией по resident-ячейкам. Двери активны: луч 128 units,
  prompt «A: open», переход в `interiors/<formid>.f3m` и обратно.
- `interiors/` собирает `convert_world.py` для всех интерьеров, достижимых
  дверями региона (по умолчанию; `--no-interiors` отключает). Это те же
  `G5M1`-сайдкары с коллизией и обратными дверями.
- L/R — вкладки Pip-Boy, START — настройки, SELECT — выход; касание
  выбирает вкладку/строку/кнопку. Прицел включён по умолчанию;
  `nocrosshair.txt` убирает его для A/B.
- Ассеты собирает `tools/assets/convert_world.py`: `world.idx` (W5M1),
  `cells/<gx>_<gy>.f3m` + `.game`, `lod/<bx>_<by>.f3m`, общий
  `textures/`. Runtime держит **3×3 collision ring** (Chebyshev 1: 5 ячеек с
  полным рельефом + 4 диагонали `.far` со своим `.game`), **горизонт**
  (Chebyshev 2, `.far`) и 9 LOD-блоков, общий кэш текстур с refcount.
- **Экран загрузки после каждого перехода.** Спавн, двери, вход/выход из
  интерьера и остановка капсулы на границе ячейки проходят через
  `world_wait_ready()`/`world_wait_cell()`: сначала полностью грузится окно
  (ячейки + горизонт + LOD), и только потом игра отдаёт управление. Прогресс
  показывается как `CELLS / LOD` на верхнем экране.
- **Память.** Полная ячейка — 1–5 МиБ, весь мир 90 ячеек в 20 МиБ linear heap
  не помещается. `make_room_for()` при нехватке памяти выгружает сначала
  дальний горизонт и LOD-подложку, затем неприоритетные full-ячейки, чтобы
  ячейка под игроком всегда могла стать full. `WORLD_LOD_RADIUS=1` (9 блоков,
  12×12 ячеек) вместо 25 блоков.
- LOD по умолчанию **не вырезается** под high-res ячейками: он рисуется
  первым и лежит на 64 юнита ниже, поэтому во время подгрузки ячейки (и на
  диагоналях) горизонт остаётся закрытым. `--lod-clip-near` — старое
  поведение, для отладки.
- Ячейка читается **по одному мешу за кадр** (`f3m_cell_load_*`, бюджет
  4 мс); пока она не готова, её место занимает LOD. Центр ring’а имеет
  hysteresis 512 юнитов, следующая ячейка выбирается по направлению полёта.
  В лог пишутся `slow mesh`/`slow collision`/`slow texture` (>40 мс) и
  `fps/worst ms` каждые 300 кадров.
- F3M/LOD/`.game` читаются в память **одним** проходом (мелкие SD-чтения
  были главной задержкой на консоли), текстуры — тоже в память перед
  импортом. Для воспроизводимых тестов: `sdmc:/3ds/fnv/readdelay.txt`
  (`<мс> [<КиБ>]`, например `20 32`) и `readchunk.txt`; перед каждым
  чанком выполняется `svcSleepThread`. Без `readdelay.txt` задержки нет.
- **Правило шейдера:** PICA200 на железе вешает GPU, если vertex shader
  записывает texture output частично (`.xy` без `.zw`); Azahar это терпит.
  Каждый выход пишется целиком `xyzw` (fix145 из GothicN3DS).
- **Крупные меши:** один draw ограничен 8192 треугольниками; большие меши
  режутся на несколько индексных диапазонов. Меши с более чем 32767 вершинами
  (плотная кукуруза Goodsprings, 33–46k вершин) по умолчанию **не рисуются**:
  именно они валили Vulkan-бэкенд Azahar. Включить для проверки на железе:
  `sdmc:/3ds/fnv/bigmeshes.txt`. В `events.log` это `mesh_skipped` и
  `big_meshes=N` в `cell_loaded`.
- `sdmc:/3ds/fnv/glowscale.txt` — множитель яркости мягких аддитивных
  источников/лучей (`softglow`/`lightray`), по умолчанию **0.5**; `1` возвращает
  исходную яркость. `lodbias.txt` сдвигает LOD-подложку, `lodfar.txt` режет
  дальние LOD-блоки.
- `sdmc:/3ds/fnv/loadtrace.txt` логирует фазы загрузки мешей (последняя
  строка показывает, на каком чтении всё встало); `nocollect.txt` и
  `texrefs.txt` — отладка кэша текстур.
- `spawn.txt` для world — `x y z yaw_deg [pitch_deg]`; `z <= terrain+200`
  прижимается к земле, больший `z` остаётся точкой обзора. `autoplay.txt`:
  пустой/`turn` — полёт вперёд, `look` — стоит и вращается, 1800 кадров.
- Нижний экран — тот же живой Pip-Boy (STAT/ITEMS/DATA/MAP); FPS, позиция,
  grid, resident cells и linear free — в Debug HUD (настройки) и в лог каждые
  300 кадров (resident/LOD/texture cache).
- Бюджет: при 5 resident-ячейках и 1 LOD в Goodsprings свободно ~2,0 МиБ
  линейной кучи, ~23 FPS в Azahar (400% CPU). Ячейка грузится целиком,
  поэтому `--max-cell-triangles` в конвертере ограничивает число объектов.

## Отладчик (Luma3DS 13.x, вместо фото экрана)
Нужен `arm-none-eabi-gdb` (в MSYS: `pacman -S devkitARM-gdb`, если команды нет).
1. На консоли: меню Rosalina (`L + Вниз + Select`) → `Debugger options...` → `Enable debugger`. Запомните IP.
2. Запустите `fnvload.3dsx`. Он остановится на экране «Attach GDB now…» и ещё не выполнит игровой код.
3. На ПК, в папке `fnvload`:
   ```
   /opt/devkitpro/devkitARM/bin/arm-none-eabi-gdb fnvload.elf -x fnvload.gdb
   (gdb) target extended-remote IP_КОНСОЛИ:4000
   (gdb) info os processes
   (gdb) attach PID          # PID строки с именем 3dsx_app (или вашего загрузчика)
   (gdb) continue
   ```
4. На консоли нажмите A. При краше gdb остановится: введите `report` и пришлите весь вывод.
   Если gdb остановился на `plat_fatal`, тоже `report`.
