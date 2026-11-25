# Продолжение работы над fnvemu (Fallout: New Vegas → эмулятор)

> Краткая точка входа для нового чата: [`docs/HANDOFF.md`](HANDOFF.md).
> В нём статус, успешная сборка, команды и известные оговорки.

Актуально на 2026-11-09. Этот файл — краткая инструкция, чтобы продолжить с любого места
(включая новый чат/другой ПК).

## 0. Быстрый старт

1. Открыть репозиторий `C:\Users\vasya\Documents\CELite` (ветка `main`) и WSL2 Ubuntu.
2. Прочитать: `docs/CONTEXT.md`, `docs/missing-triage.md`, этот файл.
3. Синхронизировать правки платформы в рабочую копию сборки:
   `platform/src/*.c` → `~/fnvemu/src/` (build.sh компилирует именно оттуда).
4. Собрать и прогнать (см. §2).
5. Разобрать `report.txt` (см. §3) и продолжить по §5.

## 1. Где что лежит

| Что | Путь |
|---|---|
| Репозиторий (источник истины) | `C:\Users\vasya\Documents\CELite` |
| Рабочая копия сборки в WSL | `~/fnvemu` (`build.sh`, `run.sh`, `emu_main.c`, `src/`, `tools/`) |
| Декомпиляция fnv_decomp | `/tmp/fnv_decomp` (`src/`, `include/`, `build/units.json`) |
| Сшитые объекты + `fnv_data.o` | `/mnt/c/Users/vasya/Downloads/fnvload/fnvload` |
| `units.json` | `C:\Users\vasya\Downloads\units.json` |
| Игра | `/mnt/d/SteamLibrary/steamapps/common/Fallout New Vegas enplczru` |
| Отчёт прогона | `~/fnvemu/report.txt`, полный лог `~/fnvemu/run.log` |
| ELF для triage | `~/fnvemu/work/emu.elf`, gdb-вывод `~/fnvemu/work/gdb.out` |

Важно: репозиторий — источник истины, но `build.sh` собирает из `~/fnvemu/src/`.
После правок `platform/src/*.c` их надо скопировать в `~/fnvemu/src/`.
Ассеты игры, `fnv_data.o`, ESM и exe в репозиторий не выкладываются.

## 2. Сборка и прогон

```bash
wsl
cd ~/fnvemu
set -o pipefail
./build.sh /mnt/c/Users/vasya/Downloads/fnvload/fnvload
FNVEMU_TIMEOUT=900 ./run.sh "/mnt/d/SteamLibrary/steamapps/common/Fallout New Vegas enplczru"
```

- Сборка ~40 с, прогон до падения ~5–7 мин (стадия `LoadDataFiles`).
- **Не** делать `./build.sh | tail && ./run.sh` без `pipefail`: статус канала теряется, и при
  ошибке компиляции запустится старый `emu.elf` (так уже было).
- `run.sh` пишет `report.txt` (кратко) и `run.log` (полностью).
- Для длинных пауз можно поднять `FNVEMU_TIMEOUT`; по умолчанию 900 с.

### 3DS (New 3DS)

Проверено 2026-11-08: сборка с этими шимами проходит (`fnvload.3dsx`, devkitARM/libctru).

#### Исправление немедленного падения (после 21:48)

- **Подтверждённая причина:** `gen_named_traps.py` передавал `/opt/devkitpro/libctru/lib/libctru.a`
  внутри response-файла нативному Windows `nm`. MSYS не преобразует пути внутри файла; `nm`
  возвращал ошибку и частичный stdout. Генератор игнорировал код возврата и превращал
  `initSystem`, `consoleInit`, `gfxInitDefault`, `__system_argc/argv` в ловушки.
  В сохранённом ELF `initSystem` — `ldr ip; b plat_missing_tramp`, а не старт libctru.
- Дампы 32–34 падают в `mkdir` с `FindDevice == -1`, `FAR=0x34`. Отсутствие устройства
  объясняется пропущенным `initSystem`, **не нормальным порядком конструкторов**.
  Перенос логирования сам по себе не исправлял запуск; прежние объяснения были ошибочными.
- Теперь пути нормализуются через `cygpath` для Windows/MSYS Python; ошибка `nm` останавливает
  сборку. Символы границ секций и `__real_*` не превращаются в ловушки. `runtime.ld` задаёт
  отсутствующий в `3dsx.ld` `__data_start = ADDR(.data)` для RTTI-проверки указателей.
- `tools/verify_boot.py` вызывается после линковки: запрещает runtime-ловушки и проверяет
  данные startup/Hunger. Проверка отвергает сохранённый сломанный ELF, принимает исправленный.
  10 unit-тестов: `python -B -m unittest discover -s tools -p 'test_*.py'` из папки fnvload.
- Каждый relink создаёт уникальный `fnvload build <UTC timestamp>-<ID>`, независимо от возраста
  `main.o`. Перед заменой бинарника сохранять парные ELF/map/3dsx вне репозитория.
- Убраны malloc-owned буферы `setvbuf`: они не освобождались при `fclose`; ускорение на железе
  не было измерено. Оставлены штатные буферы libc. Зануление игровых аллокаций пока сохранено
  как workaround, а не доказанное исправление spinlock; stage 3 и его порядок не менялись.
- Исправленный ELF собран и статически проверен. **Аппаратный запуск ещё не подтверждён.**
- Сборка `2026-11-08T19:04:18Z-32a908aa49ac` **запустилась на железе** и дошла до stage 3:
  `LoadForm 66552`, 27 MiB прочитано, лог создан, падения до `main` больше нет.
  Парные ELF/map/3dsx/дампы 32–34 сохранены в
  `%LOCALAPPDATA%\Temp\opencode\fnv-fixed-2026-11-08T190418Z-32a908aa49ac\` и
  `fnv-before-startup-fix\`.
- **Дамп 35 (следующий баг):** `PC=0x00173484` (`__fnv_F_0089f4e0`,
  `PlayerCharacter::GetGrabObject`: `ldr r0,[r0,#0x638]`), `r0=0`, `FAR=0x638`,
  `LR=0x0051dd90` — внутри `TESObjectREFR` deleting-destructor (`0x0055a430`).
  Причина: `g_thePlayer` (exe `0x011dea3c`) ещё null, потому что игрок создаётся
  **после** `LoadDataFiles`; деструктор вызывает геттер без проверки.
  Исправление: `__fnv_F_0089f4e0` в `shims.c` возвращает null для null/невалидного
  `this`; следующий за ним `ClearGrabObject` тогда не вызывается.
  Заодно добавлен `\n` в диагностическую строку `class: ... dropped`.
- Перед дампом 35 `LoadForm` стоял на 66552 ~33 минуты (watchdog alive 399),
  при этом счётчик libc-чтений медленно рос (~1–5 KiB/s, почти все чтения <4K).
  Пользователь подтвердил (2026-11-08): это было **долгое чтение**, а не зависание.
  Счётчик чтений показывает завершённые вызовы libc, а не физические SD-операции;
  скорость чтения на железе остаётся низкой, но отдельного «зависания» здесь нет.

#### Azahar: быстрый прогон настоящего 3dsx

- Azahar установлен: `C:\Program Files\Azahar\azahar.exe` (2126.1.2, MXE). В
  `%APPDATA%\Azahar\config\qt-config.ini` уже `is_new_3ds=true` и `use_cpu_jit=true`.
- SD эмулятора: `%APPDATA%\Azahar\sdmc\`. Для прогона создана папка
  `3ds\fnv\`, в ней `Fallout.ini`, `auto.txt` и **локальная** копия
  `Data\FalloutNV.esm` (245 650 747 байт, SHA256
  `50991D36804B7D1E70DF1AFD7471B72F0E29D1B456EE2516A9717C002564E7C1`,
  совпадает с PC). Junction на `H:\3ds\fnv\Data` больше не используется:
  первый прогон Azahar через нестабильную SD-связь дошёл до `LoadForm 23800`
  за ~40 с, затем получил ошибку чтения, вызвал `FormatMessageA` и упал в
  `TESFile::NextChunk` на пустом слоте виртуального метода (`PC=0`,
  `LR=0x004E74AC`). Локальная копия убирает этот фактор.
- `auto.txt` — opt-in: `main.cpp` пропускает ожидание A/B и сразу запускает stage 3.
  На аппаратном SD этого файла нет, поэтому поведение железной сборки не меняется.
- Запуск: `azahar.exe %APPDATA%\Azahar\sdmc\3ds\fnvload.3dsx`.
  Лог приложения пишется в `%APPDATA%\Azahar\sdmc\3ds\fnv\fnvplat.log`,
  лог самого Azahar — в `%APPDATA%\Azahar\log\azahar_log.txt`.
- Azahar ускоряет именно **I/O и CPU** (JIT + файлы на SSD), но не заменяет
  проверку на железе: тайминги, неинициализированная память и поведение SD
  могут отличаться. Он полезен как промежуточный слой между `fnvemu` и 3DS:
  `fnvemu` быстрее для логики, Azahar проверяет libctru/newlib/3DS-память.
- Замер первого прогона: `LoadForm 23800` за ~40 с (12 MiB) против 66 552 форм
  за ~33 минуты на железе; для воспроизведения 3DS-специфичных падений это
  на порядки быстрее. Azahar пишет огромный лог при исключении (первый раз
  получилось ~100 МБ) — перед прогоном его лучше удалять/ограничивать.
- **Кэш чтения не помог:** проба кэша первых 24 MiB ESM в RAM дала 847 с в
  `fnvemu` против 588 с без кэша и ~24 мин в Azahar против ~13 мин. Узкое
  место — 2,15 млн мелких чтений/ожиданий, а не диск; кэш только добавил
  накладные расходы и 24 MiB кучи. Изменение откатано, в репозитории его нет.
- **Рабочий рычаг скорости:** `cpu_clock_percentage` в
  `%APPDATA%\Azahar\config\qt-config.ini`. Нужно выставить **и**
  `cpu_clock_percentage\default=false`, **и** `cpu_clock_percentage=400`;
  при `default=true` Azahar игнорирует значение и пишет 100. С JIT и
  `is_new_3ds=true` прогон до того же краха занял **312,7 с** вместо ~780 с
  при 100% (~2,5x). После теста вернуть `default=true`, `=100`, чтобы не
  ускорять другие игры.
- **УСПЕХ в Azahar (2026-11-09):** сборка `2026-11-08T22:09:04Z-1ec8fc75ff96`
  с локальным ESM и `cpu_clock_percentage=400` прошла stage 3 полностью:
  `LoadDataFiles returned 1`, `memory after LoadDataFiles: heap+vm 38356 KiB`,
  `Stage 3 finished.` Прогон занял ~187 с. Последующие `MISSING` — только
  деструкторы при завершении (`_InitObj`, `AF3980`, `_obj_00af35e0` и т.п.),
  на stage 3 они не влияют.
- **Контрольный native `fnvemu`** с теми же обёртками (`tools/fnvemu/build.sh`
  теперь передаёт четыре `--wrap`) прошёл stage 3: `LoadDataFiles returned 1`,
  `result: exited normally`, **359.92 с** (без обёрток было ~588 с).
- Цепочка 3DS-специфичных падений и исправлений (все проверены в Azahar):
  - `__RTDynamicCast` теперь проверяет vtable и её первый слот (иначе был
    прыжок в `defaultConsole`, `PC=0x00CBCB68`).
  - `FindIdleArrayEntry` отклоняет невалидный указатель списка (`0x1bb2`).
  - `--wrap __fnv_F_008a1760` / `__fnv_F_00445a10`: невалидный `actor=0x1bb2`
    в `QueueModelAnimations` пропускается (был `HasHealth`/`GetGrabObject`
    через null-vtable).
  - `--wrap __fnv_F_00410020`: `BaseExtraList::RemoveExtra` не трогает
    невалидный `apExtra` (`0x00C0E920`, нулевой .data-объект).
  - `--wrap __fnv_F_005f0b00`: `TESActorBase::GetHealth` возвращает 0, если
    holder `this+0xb0` ещё нулевой.
  - `__fnv_F_00aa1460` заменён безопасным shim'ом с логом
    `delete begin/end` (диагностика зависания/освобождения списка анимаций).
- **GDB-стаб Azahar:** в `[Debugging]` поставить
  `use_gdbstub\default=false` + `use_gdbstub=true`, порт `gdbstub_port=24689`;
  `gdb-hang.cmd` делает `target remote`, затем блокирующий `continue` и при
  SIGSEGV печатает регистры/`bt`. Именно так найдено
  `#1 __fnv_F_008a1760 (Actor_GetCurrentWeaponAnimType)`, `#2 __fnv_F_00445a10`.
  Не включать GDB-стаб в обычных прогонах: Azahar тогда ждёт клиента.
- Успешная сборка **ещё не на SD**: `H:` был отмонтирован. Она сохранена в
  `%LOCALAPPDATA%\Temp\opencode\fnv-fixed-2026-11-08T220904Z-1ec8fc75ff96\`;
  SHA256 `fnvload.3dsx`:
  `EC5B9A27558C690BBADBBCE480F658E08D6AAEF10291DC9E5703DDE178132701`.
  Скопировать в `H:\3ds\fnvload.3dsx`, когда диск появится.
- Предыдущая аппаратная сборка `d7a6c15ffb95` устарела; её артефакты лежат в
  `%LOCALAPPDATA%\Temp\opencode\fnv-fixed-2026-11-08T203702Z-d7a6c15ffb95\`.
- Предыдущая сборка `ce8db20184f3` на железе дошла до того же `LoadForm 66552`,
  затем 33 минуты читала, прошла `MISSING #23/#24` и оставила 16 строк
  `GetClass: actor base ... after InitItem` без `LoadDataFiles returned`.
  Дамп к ней не приложен, поэтому причина остановки не установлена; Azahar
  нужен, чтобы воспроизвести это за минуты, а не за 33 минуты.
- Предыдущая сборка `ce8db20184f3` и её ELF/map/3dsx сохранены в
  `%LOCALAPPDATA%\Temp\opencode\fnv-fixed-2026-11-08T195325Z-ce8db20184f3\`.
  `tools/verify_boot.py` требует, чтобы `__fnv_F_0089f4e0` был **сильным**
  определением (T): иначе shim не перекрыл weak-тело юнита.
  Эмуляторные прогоны (старый и с null-player shim) дали
  `LoadDataFiles returned 1`, `result: exited normally`.
  Коммит с этими изменениями: `14c1228` (`main`).

```bash
# из devkitPro MSYS2
cd /c/Users/vasya/Downloads/fnvload/fnvload
# синхронизировать platform/src из репозитория перед сборкой
make -j4 EXE='D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru/FalloutNV.exe' \
         UNITS='C:/Users/vasya/Downloads/units.json'
```

- `fnvload.3dsx` → SD `/3ds/fnvload.3dsx`; игра в `sdmc:/3ds/fnv/` (`Data/FalloutNV.esm`, `Fallout.ini`).
  Если `Data/` там нет, загрузчик берёт тестовую площадку `sdmc:/3ds/fnvplat_test/` (пишет об этом в лог).
  Другую папку можно указать одной строкой в `sdmc:/3ds/fnv/root.txt` (путь с `/` на конце) — пересборка
  не нужна. Журнал всегда остаётся в `sdmc:/3ds/fnv/fnvplat.log`.
- `main()` на New 3DS вызывает `osSetSpeedupEnable(true)` (804 МГц + L2); соотношение времени
  CPU и физических SD-операций не измерено. На старом 3DS остаётся 268 МГц.
- В логе есть след памяти игры: `memory ...: free N KiB, heap+vm M KiB, heap left L KiB, peak P KiB`.
  `heap+vm` — `mallinfo().uordblks` (игра выделяет через `_malloc`, т.е. newlib-кучу) плюс
  закоммиченные страницы `VirtualAlloc`; `heap left` — свободные блоки уже выделенной libc-кучи
  (`fordblks`), не весь остаток её бюджета; `peak` — максимум редких замеров, не high-water mark.
  `os_mem_free` на 3DS не меняется при маппинге страниц `svcControlMemory`, поэтому раньше он показывал
  одно и то же число на всех стадиях; для оценки нехватки памяти смотреть на `heap+vm`/`heap left`.
- **Важно:** MemoryManager игры в этом стартапе не инициализирует свои `VirtualAlloc`-арены
  (`InitializeHeaps`/`Initialize` — трапы), поэтому `operator new`/`FormHeap_Allocate` уходят в
  `_malloc` → newlib `malloc`. Значит, на 3DS узкое место — `__ctru_heap_size` (`CTRU_HEAP_SIZE`
  в `os_3ds.c`), а не арена `VirtualAlloc`. При нехватке памяти увеличивать newlib-кучу и
  уменьшать linear heap.
- Если мастер-файл не найден, stage 3 теперь **не вызывает** `LoadDataFiles`: пишет `master file NOT FOUND`
  с подсказкой про `root.txt` и выходит. Раньше пустой список файлов доводил загрузчик до падения.
- **Важно:** `platform/fnvload/tools/` — источник истины. В рабочей папке сборки
  (`C:\Users\vasya\Downloads\fnvload\fnvload\tools\`) копия `gen_named_traps.py` устарела
  (3376 байт вместо 5364): она делала trap-функцию из **любого** неопределённого символа, включая
  MSVC-данные (`?gHungerStages~~3PA…A`). Чтение такого «глобала» возвращало слово инструкции
  `0xe51fc000` → data abort (дамп 31: `InsertHungerStage`, `FAR=0xe51fc000`). Новая версия кладёт
  данные в BSS (168 объектов). **Перед сборкой 3DS синхронизировать `tools/` из репозитория.**
- **Важно:** объекты игры содержат `.init_array`; их конструкторы должны запускаться только из
  `plat_run_unit_ctors` после `plat_run_boot`. Правило `.initobjs.done` теперь переименовывает
  `.init_array → fnv_unit_init` во **всех** `obj/*.o` (раньше список `inputs/init_objs.txt` устаревал,
  и `_GLOBAL__sub_I_global_object_initializers_o2_variant` вызывал `operator new` до инициализации
  аллокатора → data abort до `main`). Если такой краш повторился — удалить `.initobjs.done` и
  пересобрать (или `make clean`).
- Стадии 1b/2 на 3DS замедляла не работа конструкторов, а лог каждой из 51 230 ячеек
  (десятки тысяч записей на SD и в консоль). Теперь по умолчанию пишется только каждая 1024-я
  ячейка; чтобы вернуть подробный лог (например, для поиска упавшего static init), создайте
  `sdmc:/3ds/fnv/verbose.txt`. Сами инициализаторы выполняются всегда — пропускать их нельзя.
- **Важно:** `build/imports.o` должен линковаться **как объект** (а не из `libfnvplat.a`), иначе
  `fnv_data.o` оставляет `__fnv_imp_*` UDF-ловушками. Без него первый же
  `InterlockedCompareExchange` в глобальном конструкторе падает (`PC = 0x9474e0` в старом ELF).
  С `imports.o` символ становится `b InterlockedCompareExchange` (проверено `objdump`).
- В линковке также обязательны `-Wl,--wrap=free -Wl,--wrap=realloc`: `main.cpp` подменяет их, чтобы
  освобождение не-malloc указателей не портило heap 3DS. Оба флага и `build/imports.o` были потеряны
  в репозиторной копии Makefile и восстановлены 2026-11-08.
- Адресные проверки шимов используют `#ifdef __3DS__`: text `0x00100000`, rodata/data
  `0x00996000..0x00CE9000`, heap `0x01000000..0x40000000`.
- Память: замер на эмуляторе (2026-11-08) — после `LoadDataFiles` игра держит **36 383 KiB**
  (`mallinfo().uordblks`); настоящий пик не измерен. Размер ESM сам по себе не равен расходу RAM.
  В `os_3ds.c` newlib-куча поднята до 72 МиБ
  (`CTRU_HEAP_SIZE`), linear heap уменьшен до 8 МиБ (было 16/24). Если на железе `heap+vm` подойдёт
  к 72 МиБ — поднимать до 88–92 МиБ (предел области `0x08000000..0x0E000000` — 96 МиБ вместе с linear).

## 3. Triage отчёта

```bash
~/fnvemu/triage.sh ~/fnvemu/report.txt \
  --units /mnt/c/Users/vasya/Downloads/units.json \
  --decomp /tmp/fnv_decomp \
  --elf ~/fnvemu/work/emu.elf
```

- В `report.txt`: `fault`, `backtrace`, `memory behind registers`, `stack words…`, `MISSING`.
- `tools/emu/triage.py` — то же из репозитория; `tools/emu/pc_hist.py` — агрегация PC/syscall
  сэмплов (`FNVEMU_PC=1`); `tools/stitch/audit_symbols.py` — аудит units.json по адресам.
- Для незнакомого адреса: искать `@fnv 0x<addr>` в `/tmp/fnv_decomp/src`, имя — в `units.json`.

## 4. Текущее состояние

- **Стадия 3 пройдена: `TESDataHandler::LoadDataFiles` вернул 1**, прогон завершился нормально
  (`exited normally`, ~349 с, FalloutNV.esm). Стадии 0, 1a, 1b, 2 и 3 проходят.
- **Stage 4 рисует реальную ячейку.** `tools/assets/convert_cell.py` собирает
  `RanchHouseInterior03` в `cell.f3m`; `fnvload` выбирает его вместо тестовой
  `scene.f3m`. В Azahar (сборка `5664f83dc605`): `LoadDataFiles returned 1`,
  `Stage 3 finished (258.3 s)`, 5 мешей (1 transparent), 600 кадров,
  `linear free 6775808 -> 5899008`. На New 3DS та же сборка: `LoadDataFiles returned 1`,
  `Stage 3 finished (900.2 s)`, `render: 3044 frames`, без краш-дампа.
- **3DS-сборка с этими шимами также проходит**: `make` в `fnvload/` (devkitARM, libctru) собрал
  `fnvload.3dsx` без ошибок. Адресные проверки вынесены в макросы `FNV_VTABLE_*`/`FNV_HEAP_*`/
  `FNV_CODE_*` (`#ifdef __3DS__`: text 0x00100000, rodata/data 0x00996000..0x00CE9000,
  heap 0x01000000..0x40000000).
- Первый запуск на железе (08.11, 12:xx) падал **до `main`**: старый `.initobjs.done` не переименовывал
  `.init_array` у новых объектов, и `_GLOBAL__sub_I_global_object_initializers_o2_variant` вызывал
  `operator new` до `plat_run_boot` (data abort PC=`__fnv_F_00aa1070`, LR=`__fnv_F_00405630`).
  Makefile теперь переименовывает `.init_array` во **всех** `obj/*.o`; в новом ELF `.init_array`
  содержит только 3 платформенных конструктора, игра — в `fnv_unit_init`.
- **Второй краш на железе (08.11, 17:xx):** stage 3 дошёл до настоящего ESM (`Data/` найден,
  master file `0x817a7e0`, 245 650 747 байт), но упал в `TESNPC::ResetFormData` → `BSFaceGenManager`
  → lock-free string map. Дамп `crash_dump_00000030`: data abort, `FAR=0`, `PC=0x0043833c`
  (`GetBucketIndex`, чтение `*key`, `key=NULL`). Причина — потерянные аргументы в декомпиляции
  обёрток `modelloader.cpp` `0x00449530`/`0x00449580`/`0x004495d0`: перекомпилированный код
  полагался на `r1`/`r2` после `0x00449f80`, а он их затирает; на 3DS (`-O2`) в `r1` оказался 0.
  Шимы с явной передачей `key`/`value` добавлены в `shims.c`. Проверено на эмуляторе с корнем,
  где есть только `FalloutNV.esm` (без BSA, как на SD): `LoadDataFiles returned 1`, heap 36 270 KiB.
- **Зависание после `MISSING #18`** (08.11, 18:xx): лог обрывается на `?Size~AIList_CreatureInit`
  / `??1ItemChangeListNode`, дампа нет; консоль не реагирует. На эмуляторе сразу после этих
  вызовов идёт чтение ESM, поэтому добавлена диагностика для следующего прогона:
  - `watchdog: alive N` каждые 5 с (отличить «завис весь процесс» от «главный поток ждёт»);
  - `NiFile read begin/end` для чтений ≥1 МиБ (застряли в `fread`/SD или нет);
  - `wait begin/end` для `WaitForMultipleObjects(INFINITE)` (дедлок IO-потока);
  - `_ReadBarrier`/`_ReadWriteBarrier` теперь настоящий `DMB` (`__atomic_thread_fence`), а не
    только compiler barrier: lock-free map на ARMv6K иначе может крутиться на устаревших данных;
  - на New 3DS вызывается `osSetSpeedupEnable(true)` (804 МГц + L2).
- **Причина зависания (GDB, 08.11):** главный поток стоял в `BSSpinLock::Lock` (`0x0040fbf0`),
  `r4` = спинлок; по нему `[+0]=0x20`, `[+4]=0x10000010` — мусор, а не ID живого потока.
  `TESObjectCELL`/его `RecursiveSpinLock` не инициализируется декомпилированным ctor'ом; оригинальный
  аллокатор игры отдавал нулевые страницы, а newlib `malloc` — переиспользованную память. Исправление:
  `_malloc`/CRT `malloc` → `calloc(1, n)`, у `realloc` зануляется хвост (`crt.c`). Это же закрывает
  класс «объект создан, но поля — мусор»; проверено control-прогоном на эмуляторе.
- **Зависание после этого сместилось** (спинлок больше не крутится), поэтому в watchdog добавлены
  счётчики — по строке `watchdog: alive N, LoadForm X (+d), waits Y (+d), reads Z (+d) M MiB, last type T`
  сразу видно причину: растёт `reads` — I/O (медленная SD); стоит `reads`, растёт `waits` — ожидание
  объекта (дедлок с IO-потоком); стоят все — цикл в коде игры (нужен GDB). Шим
  `BSSpinLock::Lock` (`0x0040FBF0`) при спине >1 с пишет `spinlock stuck: lock=… owner=… me=…`.
- Последняя правка, закрывшая стадию: `PlayerCharacter::GetCharacterProgressionInfo` (`0x00464E10`)
  при `g_thePlayer == NULL` возвращает нулевой объект прогрессии (последняя строка `LoadDataFiles`
  вызывает `g_thePlayer->GetCharacterProgressionInfo()->CharacterProgression_InitializeData()`).
- Ошибки декомпиляции/ABI, найденные и закрытые в этой сессии (подробности — в комментариях `shims.c`):
  - путь `InventoryChanges::InitLeveledItems` (`0x004D1440`) не проходил через шим `0x00488350`:
    сырые LVLO-ID (`0x01083E1`) разрешаются в `0x004BFFB0`/`0x00487BE0` до `Populate`;
  - `MersenneTwister::GetRandomGenerator` (`0x00476C00`) — singleton через настоящий ctor;
  - `NiTMapBase::RemoveAll` (`0x00438AF0`) не доверяет битым `count`/таблице;
  - `BSAudio` (`DAT_011F6D98`) — нулевой stand-in в `init.c`, `Ready()` = false;
  - `Actor_GetClass`/`TESActorBase::GetClass` (`0x00884350`/`0x00502430`): класс проверяется как
    настоящая форма (heap + vtable), диапазон vtable расширен до конца `.data` (`0x00E78000`), иначе
    `IsGuard` вызывался на строке `"pipb"`;
  - ABI-рассинхрон возврата структур: `0x0056FA00` (GetRotation) и `0x0056FB10` (GetMinBounds)
    вызываются как member (`this=r0, out=r1`), а определены как free `__fastcall` (sret=r0, arg=r1);
    шимы реализуют member-конвенцию;
  - `IdleAnimationManager` ctor/dtor (`0x00600AD0`/`0x00600B00`): адрес vtable был записан строкой
    `"@\r`"`; шим оставляет vtable базового ctor (`0x0104A0D0` → ELF `0x00B920D0`);
  - `NiTMapBase::GetAt`/`SetAt` (`0x00853130`/`0x0084D310`): **важно** — `IsKeysEqual` получает
    значение ключа `*(node+4)`, а не адрес `node+4`; проверка vtable/таблицы; раньше все поиски в
    картах (включая `TESForm::GetFormByID`) проваливались, из-за чего шли нулевые `LoadForm`;
  - `BGSDefaultObjectManager::Instance` (`0x0058D680`) — статический инстанс (DOBJ);
  - `ParentCellData::GetContainingCell` (трап): `this = ref+0x18`, ячейка `ref+0x40` (`this+0x28`);
  - `NiTListBase::GetHeadPos` (`0x00559450`): null/low `this` → пустой список (водная система ещё null);
  - `IdleAnimationManager::FindIdleArrayEntry` (`0x00600700`): путь без `\\` больше не даёт
    `match+1 = 1` и `strcpy_s(d=1, ...)`; `ClearIdleData` (`0x00600170`) и
    `SetWeaponFiles` (`0x005FF950`) пока no-op — ModelLoader не отдаёт совместимый список;
  - `TESDataHandler::LoadForm` (`0x004601D0`): реконструкция тела + создание формы для `case 89`
    (AVIF), которую декомпиляция потеряла (`LoadForm(pOldForm = 0)`); форма добавляется в data handler;
  - `crt.c`: `strcpy_s`/`strcat_s`/`strncpy_s` отвергают указатели ниже нулевой страницы; строковые
    функции (`strlen`/`strcmp`/`strrchr`/`strchr`/`strstr`/`strncmp`) переживают null.
- MISSING в финальном прогоне: 28 записей (см. `docs/missing-triage.md`); `GetRandomGenerator`,
  `GetContainingCell` и часть CRT закрыты. Появились `_Deallocate` (`0x00411c50`/`0x0041fd80`) и
  `0x004812f0` (поиск подстроки в ModelLoader/idle).
- Уже сделано ранее (кратко):
  - `gen_named_traps.py`: data-символы (`?name~~3…A`) получают BSS, а не code-thunk;
    исключены `__init_array*`/`__preinit_array*`/`__fini_array*`.
  - CRT: `fabs`, `abs`, `floor`, `ceil`, `vsprintf`, `sprintf_s`, `strcpy_s`, sized `_delete`.
  - `__RTDynamicCast`: отбрасывает указатели ниже `__data_start` (сырые formID/код).
  - `g_osGlobals` (exe `0x011dea0c`): нулевой stand-in с `mainThreadID` в `plat_run_boot`.
  - Ленивая инициализация базовых форм (`GetActorBase`/`GetClass`), `TESNPC::InitItem`.
  - Шимы: `GetOrCreateQuestInfo`, `AddTopic`, `0x464e30`, `0x452830`, `FUN_00572b60`,
    `0x87f9f0`, `FUN_004826d0`, `TESModel::Get/SetModelFilePath`, `ExtraLevCreaModifierCtor`,
    `GetUsesLeveledTemplate` (+ разрешение LVLO через `TESLeveledList::InitItem`),
    `PopulateContainerFromReference` (`0x488350`) с проверками и пустой записью контейнера,
    `TeleportData::FUN_0043a590` с null-guard, обрезка повреждённых extra-data ссылок в `0x5d43c0`.

## 4a. Stage 5: M1/M2 (2026-11-10)

- Данные: `esm.py` читает `XTEL` (`RefInfo.teleport`), `game_data.py`
  пишет/читает `G5M1` (`area.game`): terrain 33×33, spawn, двери, static
  shapes. `convert_area.py --game-data` кладёт файл рядом с `area.f3m`.
- Runtime: `render_f3m`, `stream`, `game_data`, `collision`, `player`,
  `hud`, `game`; `render_test.c` — только debug-просмотр.
- Управление: circle pad, C-stick/D-pad, B — прыжок, X — присед, Y — бег,
  START — выход. Нижний экран — FPS/позиция/cells/linear free.
- Проверено в Azahar на Goodsprings 3×3 (`--stream --game-data`): 600
  кадров, игрок стоит на terrain (`grounded 1`), 10 resident (9 ячеек +
  lod), linear free 1,05 МиБ, FPS ~30 при `cpu_clock_percentage=100`.
  Stage 4 после refactor — 600 кадров без ошибок.
- Не сделано (следующие вехи): bhk static collision (M3), двери/interior
  (M4), crosshair/полный HUD (M5), железо (M6).

### Stage 5 M3: static collision (2026-11-10)

- `nif.py`: bhk-парсер (collision object/rigid body/MOPP/packed tri-strips/
  box/convex/capsule/sphere/list/transform), `HAVOK_SCALE = 7.0`.
- `convert_area.py --game-data`: world-space OBB/triangle shapes + AABB в
  `area.game`; финальная площадь 8 ячеек — 70 shape, 4602 треугольника,
  `area.f3m` 4,35 МиБ, `area.game` 128 552 байта, budget OK.
  `--include-ref 0x1055e0/0x10636f` добавляет persistent-салун и дверь,
  которые не попадают в `--max-refs`.
- `collision.c`: 15-осевой SAT для OBB, sphere samples для triangle mesh,
  полы зданий выше terrain; дороги/землю по-прежнему держит terrain.
- Проверено в Azahar: спавн на полу салуна, стена не проходится (игрок
  скользит вдоль неё). `spawn.txt` — отладочный spawn, `autoplay.txt` с
  пустым содержимым идёт прямо, `turn` — по кругу.
- Дальше: M4 двери/interior.

### Stage 5 M4: двери и interior (2026-11-10)

- `convert_area.py --interior <cell>`: `interior.f3m` (F3M1) +
  `interior.game` (G5M). Для салуна 2,79 МиБ / 123 shape; `--signatures`
  и `--center/--radius` оставляют входную часть.
- `interact.c`: луч 128 units по AABB дверей, prompt «A: open» на нижнем
  экране. `A` → fade 12 кадров → загрузка второго мира → игрок в
  `XTEL.dest_pos`/`dest_yaw+π`, 30 кадров cooldown/settle.
- Дверные bhk-боксы не пишутся в collision. `resolve_floors` — отдельный
  проход по горизонтальным треугольникам после статики; обнуляет `vel.z`.
- Проверено в Azahar: цикл `салун ↔ улица` несколько раз, `grounded 1`,
  `interior 1/0`, linear free ~1,9 МиБ, без падений.
- **V-flip:** tex3ds/PICA200 используют bottom-left origin, NIF/Gamebryo —
  top-left (D3D), поэтому V инвертируется по умолчанию. Без этого
  атласные надписи («PROSPECTOR SALOON» на салуне) читаются как мусор:
  UV попадают в чужие строки атласа. `--no-flip-v` — только для отладки.
  Ассеты пересобраны; проверено в Azahar.
- Дальше: M5 — полный рендер мира (`convert_world.py`, per-cell streaming,
  все renderable-объекты), затем M6 HUD/crosshair и M7 железо.

### Stage 5 M5 (2026-11-10): per-cell world

- `tools/assets/convert_world.py` — первая веха M5: весь exterior WRLD (или
  `--region x0,y0,x1,y1`) в каталог. На ячейку: `cells/<gx>_<gy>.f3m`
  (F3M1) + `.game` (G5M1); отдельно `lod/<bx>_<by>.f3m` (level-4 блок 4×4)
  и `world.idx` (`W5M1`, writer/reader `world_index.py`).
- ESM и BSA-индекс открываются **один раз** (в `convert_area` было
  по процессу на ячейку); `convert_cell.convert_cell_core()` выделен из
  `main()` как API, модель/текстуры кэшируются между ячейками. Повторный
  запуск пропускает ячейки с совпавшей подписью (`_world_cache.json`);
  `--rebuild` форсирует. `_textures.json` кэширует t3x.
- Terrain-швы: `TerrainEdges` усредняет только общие вершины по соседним
  `LAND`, не держа все меши в памяти, — ячейку можно сразу писать.
- Runtime: `world.c/.h` (индекс, плюс-образный ring 5 ячеек, 1 LOD-блок,
  выгрузка до загрузки), `world_run.c` (free-fly по `worldonly.txt`).
  `render_f3m` получил загрузку одиночных F3M1-ячеек и path-keyed texture
  cache с refcount. `game_data_read_scene`/`game_data_scene_free` — per-cell
  G5M без глобального singleton; `collision_set_cell_source` направляет
  коллизию в resident-ячейки.
- Бюджеты конвертера: приоритет SCOL/architecture (дома) → интерактив →
  декор; `--max-model-triangles` 40k, `--max-cell-triangles` 20k.
  Для Goodsprings 30 ячеек: 16 LOD-блоков, ~19 МиБ на SD.
- Azahar (сборка `2026-11-10T02:08:42Z-86f517d0b697`): 5 resident + 1 LOD,
  28–31 текстура, linear free **2,0–2,5 МиБ**, ~23 FPS при 400% CPU,
  финальный прогон 1800 кадров, `world: flew 1800 frames`, без падений.
  Видны SCOL-дома (`SCOLgsDocHouse02`), дороги, заборы.
- Ограничение: ячейка грузится целиком; в плотной ячейке часть объектов
  не влезает в `--max-cell-triangles`. Дальше — terrain/props split или
  под-чанки props, затем полный WastelandNV и двери в world-режиме.
- Тесты: 86 всего, новые `test_world_index.py`, `test_world_convert.py`.

### Stage 5 M5b: рендер ближе к оригиналу (2026-11-10)

- **Многослойная земля.** `esm.py` читает `BTXT` (4 базовых слоя по
  квадрантам), `ATXT`+`VTXT` (альфа-слои, сетка 17×17), `VCLR` и `VNML`.
  `tools/assets/terrain_bake.py` композитит слои в одну текстуру ячейки;
  тайлинг 2.0 на квадрант (как `fLandTextureTilingMult`), `VCLR` модулирует,
  `VNML` идёт в меш. Раньше бралась только первая базовая текстура, поэтому
  не было дорог, песка и щебня. Флаги: `--terrain-bake-size` (512/1024),
  `--terrain-texture-size`, `--terrain-tiling`, `--no-bake-terrain`,
  `--rebuild-terrain`. `convert_area.py` тоже включён по умолчанию.
- **SpeedTree.** `TREE`-REF со `.spt` больше не пропускаются: по `OBND`
  строятся две скрещённые плоскости с билбордом
  `textures/trees/billboards/<edid>.dds` (alpha-test, two-sided). В регионе
  Goodsprings это 311 REFR. Билборды идут в приоритете перед мелким декором.
- **Небо и туман.** `convert_world.py` конвертирует
  `textures/sky/nv_wastelanduppersky.dds` (и horizon clouds) в `textures/sky/`.
  Runtime рисует градиентный купол; верхняя полусфера проецирует игровую
  облачную текстуру (equirect), включён PICA-туман 1..60000, density 9e-5.
  Солнце больше не привязано к камере: направление `(0.35,0.45,0.82)`
  переводится в view-space в `f3m_camera_begin`.
- **DXT3/DXT5 alpha (важный баг).** `dds.py` декодировал альфа-блок
  DXT3/DXT5, а затем цветовой блок записывал `(r,g,b,255)` поверх него.
  Все cut-out текстуры (билборды деревьев, вывески, окна, стекло) были
  непрозрачными прямоугольниками. Теперь colour-блок сохраняет alpha;
  добавлен тест `test_dxt3_alpha_is_preserved`. Кэш текстур инвалидирован
  (`settings.format=2`), ячейки пересобраны (`signature.format=5`).
- **Detail-карта земли.** Запечённый атлас теряет крупный план, поэтому
  в F3M у terrain-меша появился `FLAG_DETAIL` (bit 5): `normal_tex` — это
  не normal map, а базовая текстура квадранта, которую vertex shader
  тайлит 8× через uniform `tex1Scale`. TEV stage 1 смешивает 25% detail и
  75% атласа по формуле PICA `(A-B)*C+B`. `--max-detail 128`.
- **Производительность.** Добавлены backface culling по `two_sided` и
  отсечение ячеек/LOD по пирамиде видимости: на плотной сцене FPS вырос
  почти вдвое. Бюджет ячеек — приоритеты SCOL/architecture → TREE →
  камни/растения → ACTI/CONT/TERM/FURN → декор.
- **Память.** `os_3ds.c` (и копия в `platform/fnvload/`) оставляет newlib
  **72 МиБ** и поднимает linear до **12 МиБ** (сумма 84 из 96 МиБ; арена
  VirtualAlloc не используется). Варианты 64/16 и 68/12 дважды упирались в
  длительную паузу stage 3 на `LoadForm ~62k`; с 72 МиБ heap stage 3
  исторически проходил, а 12 МиБ linear дают 3,5 МиБ запаса миру.
- **Измерения (Azahar, 400% CPU):** 30 ячеек Goodsprings
  (`--region=-20,-2,-15,2`), 808 тыс. треугольников, 16 LOD-блоков,
  512-террейн, 128-текстуры, budget 25000: 5 resident + 1 LOD,
  ~38 текстур, 3,5 МиБ free, **~30 FPS**; до culling/30k было 15 FPS на 60k.
  Скриншот: салун, вывеска, столбы, кусты и облака видны.
  `worldgame.txt` проверен: капсула стоит на terrain (`grounded`), ходит по
  resident-ячейкам, FPS ~21.
- **Ещё нет:** полный WastelandNV (только регион), NPC/существа, погодные
  пресеты `WTHR`, анимированная вода/`NNAM`, object LOD, HUD-crosshair
  (крестик вызывается, но в Azahar пока не виден — TODO), переходы из
  `worldgame` в интерьеры (двери пишутся в `.game`, активации пока нет).
- **Сборка:** `2026-11-10T04:56:51Z-b282b7e056b5`, `fnvload.3dsx` SHA256
  `1C4570B417CC7BA9DB6887EDE07F9BB246E8A3AC08394E49F474EC3392532FB8`.
  Артефакты — `%LOCALAPPDATA%\Temp\opencode\fnv-m5b-2026-11-10T04-56-51Z-b282b7e056b5\`,
  готовые ассеты — `D:\fnv-world-goodsprings` (34,6 МиБ).
- Тесты: 96, включая `test_terrain_bake.py`, `TREE`-билборд, DXT3-alpha и
  новые поля LAND в `test_esm.py`.

### Stage 5 M5g: стабильный стриминг и LOD-подложка (2026-11-10)

- **Почему мир выглядел рваным.** `convert_world.py` вырезал LOD под *всеми*
  сконвертированными ячейками, а runtime держит плюс из 5 ячеек. Диагонали
  (и любая ещё не загруженная ячейка) не имели ни high-res меша, ни LOD.
  Теперь LOD не режется по умолчанию (старое поведение —
  `--lod-clip-near`), `--lod-z-offset` = 64, а runtime рисует LOD до
  resident-ячеек. High-res всегда выигрывает depth test, LOD виден только
  там, где ячейка ещё не готова.
- **Отрицательные координаты.** `world.c` делил `gx / 4` с округлением к
  нулю; для Goodsprings (gx −20…−15) выбирался не тот LOD-блок. Добавлен
  `floor_div`. `WORLD_LOD_RADIUS=1` — 9 блоков, 12×12 ячеек.
- **Пошаговая загрузка.** `f3m_cell_load_begin/step/abort`: F3M1 читается по
  одному мешу за вызов, `world_update` ограничивает шаги 4 мс / 8 мешей.
  Пока ячейка не догружена, её закрывает LOD. `WORLD_CELL_HYSTERESIS=512`
  не даёт ring’у дёргаться на границе; порядок загрузки — по позиции камеры
  через `WORLD_PREFETCH_SECONDS=3`.
- **Refcount текстур.** `f3m_reload_cell_file` вызывает `f3m_unload_cell` на
  нулевой `F3mCell`; `tex_slot` в нулевой памяти = 0, поэтому
  `free_meshes` освобождал слот 0 для всех 160 мешей и ломал refcount.
  Теперь цикл идёт до `mesh_count`. Это был крэш Azahar
  `CalculateTileSize`/`pixel_format.h`. Плюс `C3D_FrameSync()` перед
  освобождением текстур: `world_update` выполняется до `FrameBegin`.
- **Чтение целиком.** Лог с New 3DS: `slow mesh` 50–150 мс на каждый меш,
  `slow collision` 1,1–1,4 с — тысячи мелких `fread` по SD. Теперь F3M,
  LOD и `.game` читаются одним проходом в память (`fmemopen`), текстуры —
  в память перед `Tex3DS_TextureImport`. На Azahar: коллизия 67–93 мс,
  ячейка 250–435 мс. Лог консоли обрывался на `mesh 2` не из-за крэша, а
  из-за очередного медленного чтения.
- **Детерминированная задержка SD:** `read_delay.c`,
  `sdmc:/3ds/fnv/readdelay.txt` (`<мс> [<КиБ>]`, напр. `20 32`) и
  `readchunk.txt`; `svcSleepThread` перед каждым чанком. Без файла — один
  большой `fread` (быстрый путь). Задержка покрывает F3M/LOD/`.game`/t3x.
- **Диагностика:** `nocollect.txt`, `texrefs.txt`, `loadtrace.txt`, логи
  `slow mesh` / `slow collision` / `slow texture` (>40 мс), `fps/worst`
  каждые 300 кадров.
- **Замер (Azahar, 400 % CPU):** 1800 кадров, 5 resident + 9 LOD, ~26–35 FPS,
  `worst` 42–46 мс; с `readdelay=20 32` чтение ячейки 1,5–1,7 с, текстур
  50–250 мс, стриминг стабилен. Тесты: 103. Сборка
  `2026-11-10T15:53:57Z-c1bac7194c8c`, SHA256
  `756B843FA60C67D754AE5646FC9CFAA7BCD76721875306B14F8E576DD58BCADC`.
- **Azahar:** профиль точности (100 % CPU, JIT off, Software, 1x, LLE,
  deterministic async, exception/PICA debug) записан в `qt-config.ini`;
  быстрый бэкап — `qt-config.ini.fast-backup`, отладочный с GDB —
  `qt-config.ini.max-accuracy-debug`. Software-рендерер падает на сцене,
  для прогонов использовать Vulkan (`graphics_api=2`).

### Stage 5 M5h: PICA200 hang и план оптимизации (2026-11-10)

- **Зависание на железе.** Первый кадр мира рисуется, затем
  `C3D_FrameBegin` вечно ждёт GPU; пустой кадр работает. Причина — общий
  вершинный шейдер `meshview.v.pica` писал texture output частично (`.xy`
  без `.zw`); PICA200 виснет, Azahar терпит. Это класс **fix145** GothicN3DS.
  Фикс: `outtc0/outtc1` строятся в `r3`, `.zw=0`, полный `mov xyzw`.
  Правило: каждый выход vertex shader писать целиком.
- **Небо:** облачная ETC1-текстура теперь грузится в VRAM (linear ETC1 на
  PICA200 — плохой путь), fallback linear.
- **`frametrace.txt`** синхронизирует GPU после каждого прохода; 5.8 FPS с
  ним — артефакт (`C3D_FrameSync` ждёт 2 VBlank). Для замеров удалять.
- **Выход/power-off:** `world_free → … → C3D_FrameSync` ждал VBlank,
  которых в power-меню нет. Sync убран из collect/clear/gpu_shutdown,
  текстурный free отложен до `f3m_draw_cell_pass`; `maxframes.txt = N`
  для автотеста выхода. Логи `free begin/done`, `gpu shutdown begin/done`.
- **Baseline без trace:** 31.6 FPS среднее, 50–60 на открытых участках,
  3–4 resident + 9 LOD, `worst` 250 мс.
- **План:** `docs/PLAN-optimization.md` — P0 free-fly без `.game`,
  alpha-blend флаг, HUD, state cache, выход; P1 два shader-варианта, Forsyth
  vertex cache, per-mesh culling, merge; P2 vertex packing, небо одним
  draw, object LOD; P3 async prefetch, deferred collect, collision streaming.
- Сборка `2026-11-10T17:03:32Z-e2429b32cae5`, SHA256
  `C1FB34EB49FB0D1FD716D236093231E82D2B9D976DBEDD5B00A822F11DA6780F`.

### Stage 5 M5f: мипы, чёрные точки и VRAM (2026-11-10)

- **Чёрные точки = мипы.** Они пропадают при приближении (уровень 0 чистый)
  и исчезают, если заставить GPU брать только уровень 0. Добавлен
  отладочный файл `sdmc:/3ds/fnv/nomip.txt`: после импорта текстуры
  выставляются `maxLevel = minLevel = 0`. С ним точки полностью уходят, с
  прежними текстурами возвращаются → артефакт в цепочке мипов, а не в
  базовом слое. Декодирование ETC1-мипов (собственный декодер t3x)
  подтвердило: в базовом слое и в мипах нет «чёрных» текселей, поэтому
  точный механизм на уровне GPU пока не доказан.
- **Рабочее решение:** непрозрачные мировые текстуры пишутся **без мипов**
  (`convert_cell`: `mipmaps = not force_opaque`). Cut-out-текстуры (деревья,
  вывески, заборы) и terrain сохраняют мипы. Мир пересобран,
  `conversion_signature.format = 15`, кэш текстур `settings.format = 9`.
- **Единый формат на путь.** `convert_world` передаёт общий набор
  `cutout_textures_seen`: если текстура где-то используется как cut-out, она
  кодируется с alpha во всех ячейках (общий `.t3x`-путь), и обратно в ETC1 не
  понижается. Иначе `mobilehome02nv`/`metalworkquad01` получали разный формат
  в разных ячейках.
- **ETC1 для непрозрачных.** `tex3ds -f auto-etc1` смотрит на раскладку TGA
  (32-битный TGA всегда ETC1A4), поэтому `select_format` теперь явно
  выбирает `etc1` для изображений без альфы и `etc1a4` с альфой. Это вдвое
  меньше тексельной VRAM и требует меньше места на SD.
- **Заполнение padding.** `dilate_rgb` перед ресайзом/кодированием
  размножает RGB в alpha=0-тексели, а для DXT1-атласов (alpha нет) — в
  чистый чёрный padding; текстура, где чёрного >35 %, считается реально
  тёмной и не трогается. Оставшиеся мипы (cut-out, terrain) формируются уже
  из чистых краёв.
- **VRAM.** Текстуры импортируются в отдельный 6 МиБ VRAM-пул
  (`Tex3DS_TextureImportStdio(..., vram=true)`) с откатом в linear при
  нехватке/фрагментации. `f3m_texture_cache_collect()` освобождает
  текстуры, на которые больше не ссылается ни одна resident-ячейка
  (вызывается из `f3m_unload_cell`). Раньше они висели до заполнения кэша.
- **Результат (Azahar, 400 % CPU, Goodsprings):** 5 resident-ячеек вместо
  2–3, `defer` больше нет; 51 текстура, linear free ~0,94 МиБ,
  VRAM free ~2,3 МиБ. FPS ~40 в статичной сцене.
- Тесты: 103 (`dilate_rgb`, padding, выбор формата).
- **Сборка:** `2026-11-10T14:32:03Z-0e76456eb18a`; `fnvload.3dsx` SHA256
  `1528978054F3120E8AA55BF2AE1F7583C7809C36EA8DC3B164A61C8CC2E02145`.
  Артефакты: `%LOCALAPPDATA%\Temp\opencode\fnv-m5f-2026-11-10T14-32-03Z-0e76456eb18a\`.
  Готовые ассеты: `D:\fnv-world-goodsprings` (копия в `sdmc:/3ds/fnvviewer/world`).
- Открыто: если мипы понадобятся обратно, нужно понять, почему сэмплирование
  грубых уровней даёт чёрные точки, и либо чинить цепочку, либо использовать
  alpha-aware/coverage-aware генерацию.

### Stage 5 M5e: alpha-щели атласов и «чёрные дыры» (2026-11-10)

- Причина чёрных полос на стенах: DXT5-атласы имеют alpha=0 в щелях между
  UV-островами; ETC1A4 делает такие тексели чёрными, билинейная фильтрация
  затягивает их на поверхность. Проверено magenta-текстурой и alpha=255.
  `convert_one(force_opaque=True)` ставит alpha=255 текстурам, не
  используемым alpha-test/blend (`cutout_textures` в `convert_cell`); кэш
  текстур `format: 3`, мир `format: 9`.
- Наблюдение vasya: **мелкие чёрные точки пропадают вблизи** → мипы.
  У cutout-текстур `-m box` усредняет RGBA, в верхних мипах RGB чернеет.
  План: alpha-weighted мипы или дилатация RGB в alpha=0 (padding) перед
  кодированием; временно — без мипов для cutout. (Реализовано в M5f:
  padding-дилатация + непрозрачные текстуры без мипов.)
- Память: ~977 КиБ свободно, ячейки `defer`; для `force_opaque` можно писать
  ETC1 (4 бита) вместо ETC1A4 (8 бит). (Сделано в M5f.)

### Stage 5 M5d: чёрные точки и strip-дегенераты (2026-11-10)

- `NiTriStrips` содержат вырожденные треугольники-сшивки (повторяющиеся
  индексы). `nif.py` теперь их выкидывает в `NiTriStripsData` и
  `NiTriShapeData` (у `SCOLgsDocHouse02` было 4361 из 6559; у архитектуры
  −30 % треугольников). Чёрные точки это полностью **не** вылечило: они
  остаются с белыми текстурами и при отключённых свете/alpha/depth/culling/
  fog/clear; пропадают только в flat-color debug. Принадлежат батчу
  `craftsmansiding`. Причина всё ещё открыта.
- Debug-переключатели (файлы в `sdmc:/3ds/fnv/`): `batchcolors.txt`,
  `notex.txt`, `noalpha.txt`, `notrans.txt`. Матрица: длинные тёмные полосы —
  это текстура (выветренная краска), мелкие точки остаются и с белыми
  текстурами — отдельный артефакт.
- Отладка: `sdmc:/3ds/fnv/batchcolors.txt` → каждый батч плоским уникальным
  цветом (seed = ячейка + mesh index), лог `render: batchcell <cell> mesh N
  colour XXXXXXXX`. Так найдено, что точки принадлежат `craftsmansiding`.
- `NiMaterialProperty` (FNV): `Ambient, Diffuse, Gloss, Alpha, EmitMultiplier`;
  старый парсер читал со сдвигом. Исправлено. `NiVertexColorProperty` и
  минимум vertex-цветов читаются для диагностики.
- `conversion_signature` = `format: 8`.

### Stage 5 M5c: масштаб VHGT (2026-11-10)

- `decode_vhgt` умножал на `LAND_DELTA_SCALE` (8) только offset, а дельты
  прибавлял сырыми. Из-за этого рельеф был в 8 раз площе, а общие кромки
  соседних ячеек расходились на 28…434 юнита. Усреднение кромок в
  `TerrainEdges`/`blend_terrain_edges` превращало этот перепад в узкий вал
  вдоль каждой границы (визуально «кубики», прямые обрывы по сетке).
- Теперь `value += deltas[p] * LAND_DELTA_SCALE`. На Goodsprings (25 ячеек,
  50 пар соседей) несовпадение кромок 0.000; `REFR.z - terrain` (2227 ссылок)
  медиана 0, p10 −26, p90 +32. Нормали VNML сохраняются: blend не двигает
  вершины, если |Δz| ≤ 0.01, и не пересчитывает нормали без сдвига.
- `conversion_signature` = `format: 7`, поэтому мир пересобирается сам; готовые
  ассеты всё равно нужно переконвертировать (`convert_world.py --rebuild`).
- Тесты: 97 (`test_decode_vhgt_scales_deltas`, обновлённые ожидания в
  `test_esm.py`).

### Stage 5 M5i: полный мир, авторский LOD и 24-байтная вершина (2026-11-10)

- **Все объекты.** Бюджеты `--max-cell-triangles`/`--max-model-triangles`
  отключены (`0`): 30 ячеек Goodsprings — **1,71 млн треугольников**,
  1,76 млн вершин (раньше с бюджетом 25k было 757 тыс.).
- **F3M v5, 24 байта/вершина** (`f3m.py`, `render_f3m`): позиция `int16`
  вокруг центра меша (`origin`, `scale` в заголовке), UV float32, нормаль
  и тангент `s8`. 44 → 24 байта. Runtime читает v1–v5.
- **PICA не нормализует integer-атрибуты.** Первый вариант шейдера умножал
  позицию на `32767/scale` (как нормализованный short) — весь мир уезжал за
  фрустум, на экране были только небо и обрывки. В шейдер приходит **сырое
  целое** (проверено по исходникам Citra/Azahar: `f24::FromFloat32(data[comp])`),
  поэтому правильный множитель — `1/scale`; нормали/тангенты шейдер
  нормализует сам. После фикса город рисуется корректно.
- **Авторский LOD.** `cells/<gx>_<gy>.lod.f3m` — ring-ячейки с игровыми
  `*_lod.nif` (Goodsprings: дома, салун, general store, школа, old-west),
  мелкий декор < `--lod-drop-size 96` не пишется, terrain/water копируются
  из полной ячейки. Runtime: full только для центра, ring — `.lod.f3m`;
  при смене центра роль перезагружается (`WorldCellSlot.lod_file`).
- **Decimation.** Первый `--decimate` на `fast_simplification` был отклонён:
  QEM без UV-швов рвёт атласы. Позже production path переведён на
  attribute-aware QEM `niflod` через `tools/niflod/nif_adapter.py`; старый
  geometry-only fallback удалён. `--decimate` остаётся opt-in до визуальной и
  аппаратной приёмки.
- **Per-mesh culling + spatial split.** `--mesh-bin 2048`, AABB в `F3mMesh`,
  отсечение по 4 боковым плоскостям, near/far, мелкий дальний декор.
  37 % мешей без split, 48 % со split; `nocull.txt`/`nodist.txt` — A/B.
- **Кэш состояния GPU** в `f3m_draw_cell_pass`: TEV, blend, cull, alpha,
  texbind, tex1Scale, posScale/origin. `nostate.txt` — A/B.
- **Память:** newlib 72 МиБ + linear **20 МиБ** (было 12). Полный мир в v5
  ~50 МБ на 30 ячеек; в городе 5 ячеек ~17,6 МБ.
- **Мипы:** по умолчанию только уровень 0 (`mips.txt` включает обратно) —
  выборка мипов cut-out текстур вешала GPU; `nomip`-прогон дошёл до 1200+
  кадров.
- **Fog** по умолчанию выключен (`fog.txt` — opt-in), LOD-радиус 2
  (20×20 ячеек), дальность 60000.
- **Диагностика:** средние draws/tris/meshes/culled/tev/texbind, CPU/GPU
  времена, `C3D_GetCmdBufUsage()`; `drawtrace.txt` — последний меш перед
  зависанием.
- **Тесты:** 110. Новые: `test_alpha_blend_flag_is_explicit`,
  vertex-cache reorder, `test_split_batches_by_world_bin`,
  `test_decimate_*`, 24-байтная раскладка F3M.
- **Финальный прогон `D:\fnv-world-lod`** (Azahar, 100 % CPU, JIT off,
  Vulkan, pan, 1800 кадров): 5 resident + 25 LOD, **124.4 draw / 139.4k tris /
  57 % culled**, FPS 22–26, `worst` 48–59 мс, `linear free` 5.7 МиБ,
  `vram free` ~104 КиБ, `cmd` 8–12 %, без падений. Прозрачные меши в
  ring-ячейках (`.lod.f3m`) **не рисуются**: их transparent-проход вешал
  GPU (центр рисует все прозрачные объекты). Причина не доказана;
  `fix_packed_vectors` чинит zero-normal/tangent, но зависание осталось.
- **Сборка:** `2026-11-10T20:11:21Z-73e182e9c93f`, `fnvload.3dsx` SHA256
  `86CE4E9C11287A098B143101800E7C76AE962675710DD1E7F94769C55483CB71`.
  Артефакты: `%LOCALAPPDATA%\Temp\opencode\fnv-m5i-2026-11-10T20-11-21Z-73e182e9c93f\`.
  Готовый мир: `D:\fnv-world-lod` (30 ячеек full + 30 `.lod.f3m`, 36 LOD-блоков).
- **Открыто:** attribute-aware QEM для моделей без `_lod.nif`; пересчёт
  старых лимитов `MAX_F3M_BYTES`/`MAX_TOTAL_BYTES`; object/texture LOD;
  причина transparent-hang на authored LOD; дальнейшее снижение ring
  (1,0 млн tris) до бюджета 30 FPS.


### Stage 5 M5j + M6: двери мира, интерьеры и HUD (2026-11-11)

- **Двери в per-cell мире.** `game_data.door_destination()` резолвит `XTEL`
  в `DOOR_SAME_CELL`/`DOOR_EXTERIOR`/`DOOR_INTERIOR` и `dest_cell` (form ID).
  `convert_world.py` пишет это в `cells/<gx>_<gy>.game`; `convert_area.py`
  использует тот же helper (в area-режиме `game.c` по-прежнему переключает
  сцены сам).
- **Интерьеры.** `convert_world.py` собирает все интерьеры, достижимые
  дверями региона, в `interiors/<formid>.f3m` + `.game` (Goodsprings: 11;
  `--no-interiors` отключает, `--interior-max-texture 128` по умолчанию).
  Это те же `G5M1`-сайдкары с коллизией и обратными дверями.
- **Runtime.** `world_find_door` ищет дверь по resident-ячейкам;
  `enter_interior`/`leave_interior` освобождают кольцо мира
  (`world_release_cells`), грузят интерьер и переключают collision source;
  `world_draw_interior` рисует одну ячейку без неба/LOD. `waiting_world`
  держит игрока, пока destination-ячейка не станет resident.
- **Fixed step.** Игрок в мире обновляется шагом 1/60 с (до 4 шагов за
  кадр). Без этого загрузка интерьера давала `dt = 0.25`, гравитация
  протаскивала капсулу сквозь пол (наблюдалось падение с 3460 до −20000).
- **Collision dedupe.** Интерьер отвечает на все grid-запросы, поэтому
  3×3-обход в `resolve_static`/`resolve_floors` пропускает уже проверенную
  ячейку (иначе 310 shapes × 9).
- **M6 HUD.** HP/AP/ammo-заглушки, prompt, FPS; `L` — debug-строки,
  `START` — пауза (`START` resume, `SELECT` quit), HUD раз в 60 кадров,
  прицел по умолчанию (`nocrosshair.txt` — opt-out). `autoplay.txt = doors`
  — unattended-цикл дверей.
- **Проверено в Azahar:** цикл салун ↔ улица три раза, `grounded 1` внутри,
  linear free 13,7 МиБ в интерьере / 7,3 МиБ в мире, без падений.
- **Тесты:** `python -B -m unittest discover -s tools/assets` — 115
  (добавлены `door_destination`, `collect_interiors`, `interior_paths`).
- **Сборка:** `2026-11-11T00:09:59Z-f3560831b2ca`, `fnvload.3dsx` SHA256
  `07DBF9DC3170CE04F4CF8709E2C8CA772DC2A72E817A5B5BEF6BE1108503403E`.
  Ассеты — `D:\fnv-world-lod`; копия на карте — `H:\3ds\fnvviewer\world`.

1. **Стадия 3 закрыта (эмулятор).** На 3DS stage 3 теперь доходит до настоящего ESM; следующий
   прогон на железе должен пройти `LoadDataFiles` (проверено на эмуляторе с ESM-only корнем):
   - после успеха — ассеты: BSA/текстуры/модели (`Fallout - Meshes.bsa` 1 ГБ, `Fallout - Misc.bsa`
     1.9 МБ и т.д.), затем рендер на citro3d;
   - вернуться к настоящей idle-группировке: `ClearIdleData` (`0x00600170`) и `SetWeaponFiles`
     (`0x005FF950`) сейчас no-op, потому что ModelLoader отдаёт несовместимые списки;
   - потоковая загрузка ESM **не нужна** на этом этапе: живая память после `LoadDataFiles` 36 МиБ,
     newlib-куча на 3DS 72 МиБ (см. §2);
   - готов первый шаг конвертера ассетов: `tools/assets/` читает BSA v104,
     декодирует DXT1/3/5 и через `tex3ds` делает `.t3x` (ETC1, mipmaps,
     `manifest.json`). Нормали `*_n.dds` теперь конвертируются отдельно в RGB8 (см. раздел про материалы);
   - NIF-конвертер (`nif.py`, `convert_model.py`) и `platform/3dsviewer`
     проверены на железе: статическая модель с текстурой рисуется citro3d
     (`snowglobedisplay.nif`, 366 вершин, 512×512 ETC1);
   - stage 4 встроен в `fnvload`: после `LoadDataFiles` тот же процесс
     поднимает citro3d, грузит `sdmc:/3ds/fnvviewer/scene.f3m` и рисует тестовую
     модель. В Azahar — 600 кадров, штатный выход; на железе ждёт проверки.
     Alpha test, unlit и normal maps добавлены (F3M v2); следующий этап —
     exterior и загрузка по радиусу;
   - `setvbuf` 64 КиБ для игровых файлов проверен и откатан: в Azahar загрузка
     не дошла до `LoadForm 66552` за 25 минут (с буфером по умолчанию — 12–33).
     ESM читается случайно; нужен offset-keyed block cache с метриками, а не
     read-ahead. Время stage 3 теперь пишется в лог (`Stage 3 finished (N.N s)`).
   - железо на сборке `1ec8fc75ff96` упало на `LoadForm 66552` (`PC=0x004cb764`,
     `TESForm::GetFormType` при `r0=0`). Это был шим `GetUsesLeveledTemplate`:
     он делал lazy-init значения `+0x24`, не проверив тип шаблона. Исправлено в
     `a440d72`: перед lazy-init проверяются типы `0x2C/0x2D`, плюс добавлен
     null-safe `--wrap __fnv_F_00401170`. Сборка `a440d72e6f4c` проходит
     native, Azahar и железо (`LoadDataFiles returned 1`).
2. **Первый рендер реальной ячейки (MVP, 2026-11-09).** Офлайн-пайплайн
   `esm.py` → `cell_probe.py` → `convert_cell.py` собирает `RanchHouseInterior03`
   (26 REFR, 25 с геометрией, 5 текстур, ~9,0 тыс. треугольников) в
   `cell.f3m` + `.t3x` + `camera.txt`. `fnvload` stage 4 выбирает `cell.f3m`
   (fallback — `scene.f3m`), рисует opaque и transparent, читает камеру.
   Проверено в Azahar: `LoadDataFiles returned 1`, `Stage 3 finished (258.3 s)`,
   `stage 4: scene .../cell.f3m`, 600 кадров, `linear free 6775808 -> 5899008`.
   **Проверено на New 3DS** (сборка `5664f83dc605`): `LoadDataFiles returned 1`,
   `Stage 3 finished (900.2 s)`, `render: 3044 frames`, дампа нет.
   Для итераций добавлены `renderonly.txt` (сразу stage 4) и
   `master.txt` + `tools/assets/trim_esm.py --minimal`: тестовый ESM ~9,9 МиБ,
   stage 3 в native `fnvemu` ~6 с (полный — 401 с), в Azahar ~18 с
   (полный — 258 с). Это тестовый мастер без WRLD, не для игры.
- **Несколько ячеек (F3M2).** `convert_cells.py` собирает
   `RanchHouseInterior03`, `NovacMotelRoomQueen1` и `QJMachineShop` в
   `cells.f3m` (2 619 258 байт) + общий `textures/` (2 788 580 байт).
   Runtime держит только текущую ячейку и переключает L/R; `autocycle.txt`
   переключает каждые 240 кадров. В Azahar все 3 ячейки (83 меша) грузятся и
   переключаются без ошибок; F3M1 `cell.f3m` остаётся fallback. На железе
   multi-cell ещё не проверен.
   Материалы: alpha test (threshold из `NiAlphaProperty`), unlit
   (`BSShaderNoLightingProperty`, по умолчанию включён) и normal maps
   (slot 1, RGB8, bump в PICA200 lighting unit, tangent в F3M v2).
   Ограничения: только `FalloutNV.esm`, нет exterior/water/portals/LOD;
   transparent-батчи не сортируются; зеркальные UV ломают handedness TBN.
   Тесты: `test_assets.py`, `test_esm.py`, `test_cell.py`,
   `test_trim_esm.py`.
3. Закрывать MISSING по приоритету из `docs/missing-triage.md`:
   `SetEditorID_AtRuntime`, `~TESFile`, `TESConditionItem`, `_Deallocate`, vtable-слоты
   (`slotN`, `vfn_NN`), SpeedTree random, Havok-заглушки.
4. CTDA (условия), затем рендер на citro3d и Havok → Jolt за слоем `bhk*`.
5. Массово исправить остальные vtable-адреса, записанные строковыми литералами (класс ошибок №4);
   список кандидатов: `python3 tools/emu/find_literal_vtables.py /tmp/fnv_decomp/src`. Сейчас такие
   места защищены шимами `GetAt`/`SetAt` и двумя ctors.
6. Долгосрочно: пересшивка устаревших объектов (полный пайплайн decompcc → stitch → fnvload),
   а не только шимы.

## 6. Правила

- Не выкладывать в репозиторий ассеты игры, exe, `fnv_data.o`, ESM — только код.
- Отвечать по-русски.
- Каждый шим в `platform/src/shims.c` сопровождать комментарием: адрес, исходная функция,
  почему шим нужен и какая раскладка используется.
- Не «чинить» MISSING-трапы возвратом 0 там, где ожидается объект: лучше честная реализация
  или явный `plat_log` с объяснением (см. `missing-howto.md`).
- После правки `platform/src/*.c` — скопировать в `~/fnvemu/src/`, иначе сборка не увидит изменений.

## 7. Git

```bash
cd C:\Users\vasya\Documents\CELite
git pull
# ... правки ...
git add <файлы>
git commit -m "..."
git push origin main
```

Учётные данные GitHub в этой машине уже кэшированы (push работает).
Мусорный файл `", x[source], f[size])\nEOF"` в корне не трогать и не коммитить.
