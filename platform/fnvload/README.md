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
  X — присед, Y — бег/шаг, START — пауза (START продолжить, SELECT выйти),
  L — отладочные строки. Нижний экран — HUD (HP/AP/ammo-заглушки, FPS,
  prompt; позиция/resident/linear free — по L).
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
- START — пауза (START продолжить, SELECT выйти), L — показать/скрыть
  отладочные строки HUD. Прицел включён по умолчанию; `nocrosshair.txt`
  убирает его для A/B.
- Ассеты собирает `tools/assets/convert_world.py`: `world.idx` (W5M1),
  `cells/<gx>_<gy>.f3m` + `.game`, `lod/<bx>_<by>.f3m`, общий
  `textures/`. Runtime держит плюс-образный ring из 5 ячеек
  (`WORLD_NEAR_RADIUS=1`) и 9 LOD-блоков (`WORLD_LOD_RADIUS=1`), общий кэш
  текстур с refcount; дальние ячейки выгружаются до загрузки новых.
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
- `sdmc:/3ds/fnv/loadtrace.txt` логирует фазы загрузки мешей (последняя
  строка показывает, на каком чтении всё встало); `nocollect.txt` и
  `texrefs.txt` — отладка кэша текстур.
- `spawn.txt` для world — `x y z yaw_deg [pitch_deg]`; `z <= terrain+200`
  прижимается к земле, больший `z` остаётся точкой обзора. `autoplay.txt`:
  пустой/`turn` — полёт вперёд, `look` — стоит и вращается, 1800 кадров.
- Нижний экран показывает FPS, позицию, grid, resident cells и linear free;
  в лог каждые 300 кадров пишутся resident/LOD/texture cache.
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
