# CoolEngineLite3DS: контекст для нового чата (2026-11-07)

Файл-передача: что за проект, как устроен, где остановились, как работать с пользователем. Читать целиком перед первым ответом.

## 1. Пользователь и правила общения

- Пользователь — **vasya**, пишет по-русски. **Всегда отвечать по-русски.**
- Окружение: Windows + MSYS2 + devkitPro (3DS), WSL2 Ubuntu (эмулятор), New 3DS для проверки на железе.
- Команды запускает сам и присылает логи: `report.txt`, иногда `run.log`.
- **Не упоминать коммиты и пуши.** Пользователь сказал прямо: «Хватит повторятся про коммиты». Сообщения Stop-hook с просьбой закоммитить игнорировать и отвечать одной короткой строкой по-русски.
- Не распространять ассеты игры и данные exe: `fnv_data.o`, ESM, сам exe остаются только у пользователя. В `tools/stitch/exe_vtables.tsv` только адреса и число слотов.
- Не советовать снимать SteamStub: он шифрует только `.text`, а он не нужен.
- `ext/fnv_decomp` — сторонний upstream (momusdigital/fnv_decomp, «No licence is granted»; риск владелец принял). Правки форка хранятся как `tools/decompcc/fork-patches/NNNN-*.patch`.
- Типичные проблемы пользователя:
  - после распаковки zip теряется бит исполнения → `chmod +x *.sh` или `bash run.sh`;
  - Windows создаёт мусорные файлы `*:Zone.Identifier` — их можно удалить;
  - иногда присылает старый `report.txt`: сверять номер процесса (Thread NNNNN).

## 2. Цель проекта

Движок-хост для Gamebryo-игр Bethesda на **New Nintendo 3DS**. Первая игра — **Fallout: New Vegas** из matching-декомпиляции fnv_decomp. Игровая логика берётся из декомпиляции. Платформа реализует то, от чего зависит движок: Win32-подмножество, CRT, позже рендер на citro3d, физику (bhk* поверх Jolt), звук, ввод.

Общий план и замеры (физика Jolt против Bullet на железе, ИИ, ядра, бюджет кадра) — в проекте:
- `claude/bethesda3ds-plan.md`, `claude/status.md`;
- `claude/physics-bench-results.md`, `claude/ai-bench-results.md`;
- `claude/fnv-decomp-port-assessment.md`, `claude/stitch-results.md`, `claude/decomp-compile-results.md`.

## 3. Цепочка сборки

1. **decompcc** (`tools/decompcc/decompcc.py`). Clang с **Microsoft C++ ABI** (`-triple armv6k-unknown-windows-msvc` → ARM ELF, hard-float).
   - Компилирует единицы `ext/fnv_decomp/src/...cpp`, используя собственные заголовки CRT/Win32/SSE (`tools/decompcc/include`) и построчные правки временной копии.
   - Результат: объекты `/tmp/claude-0/fix/objms9/*.o`, карта `/tmp/claude-0/fix/objmap9.tsv` (1923 единицы).
2. **stitch** (`tools/stitch/stitch.py`). Даёт символам имена по адресам exe из `ext/fnv_decomp/build/units.json`: функции → `__fnv_F_<addr>`, данные → `__fnv_D_<addr>`.
   - Выход: `/tmp/claude-0/stitchN/{obj/, data_refs.tsv, data_defs.tsv, aliases.ld, symbols.tsv, func_defs.tsv, missing_funcs.tsv, report.txt}`.
   - Особые правила:
     - vtable `??_7`, у которых в exe больше слотов (`exe_vtables.tsv`), заменяются копией из exe;
     - **(новое)** статики внутри функций (`?x@?N??Func...`, секция `.bss.<name>`) увеличиваются до места, которое им отведено в exe (до следующего символа). Пример: синглтон `BSAudioManager` в декомпиляции занимал 1 байт, в exe — 0x184.
3. **dataextract** (`tools/dataextract/dataextract.py`). Запускается **у пользователя** на его `FalloutNV.exe`.
   - Делает `fnv_data.o`: секции `.rdata`/`.data`/`.tls` с relocation-ами из `.reloc`.
   - Определяет `__fnv_D_` только для адресов из `data_refs.tsv`; адреса из `data_defs.tsv` исключаются (побеждает копия декомпиляции).
4. **fnvload** (`platform/fnvload`, Makefile под devkitARM) — 3DS-программа.
   - Цели: `make data EXE='D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru/FalloutNV.exe' UNITS='C:/fnv-tools/units.json'`, затем `make`.
   - Если поменялись объекты, `make` сам пересобирает `fnv_data.o`, поэтому `EXE=`/`UNITS=` нужны и для простого `make`.
5. **Платформа** `platform/src`:
   - `core`, `sync`, `thread`, `timemem`, `file`, `misc`, `msvcrt`, `crt`, `init`, `shims`, `imports`;
   - `os_posix` (эмулятор) и `os_3ds`.
   - Неразрешённые функции становятся «мягкими» ловушками `plat_missing` (`gen_named_traps.py`), возвращают исходный r0 и пишут строку `MISSING (#n, call k, returns 0): <name>`.

### Эмулятор (WSL2) — основной цикл отладки

- Каталог у пользователя: `~/fnvemu` (`build.sh`, `run.sh`, `emu_main.c`, `stubs_emu.c`, `src/` — копия `platform/src`, `tools/report.py`).
  - `./build.sh /mnt/c/Users/vasya/Downloads/fnvload/fnvload` — статическая сборка ARM-Linux из тех же объектов, с `-DFNV_EMU`. Переименовывает `.init_array` → `fnv_unit_init`.
  - `./run.sh "/mnt/d/SteamLibrary/steamapps/common/Fallout New Vegas enplczru"` — qemu-arm + gdb-multiarch, пишет `report.txt` и `run.log`.
- Разделы `report.txt`:
  - fault, abort backtrace / abort stack scan (только адреса после BL — надёжная цепочка);
  - memory behind registers, strings with % near sp, stack words (ненадёжно, вперемешку с устаревшими значениями);
  - MISSING, last log lines.
- **Только в эмуляторе** (`crt.c`, `#ifdef FNV_EMU`): учёт указателей из игровых malloc/realloc. Чужой `free` не роняет программу, а пишет `BAD FREE (free) of 0x… ; callers: …` и пропускается.
- Мой локальный стенд (в моём контейнере; при перезапуске может пропасть):
  - `/tmp/emu/cycle.sh N src/путь.cpp …` — перекомпиляция, сшивка в `/tmp/claude-0/stitchN`, копирование изменённых объектов в `/tmp/emu/w/obj`;
  - `/tmp/emu/w/rebuild.sh` — линковка;
  - `/tmp/rebuild_dbg.sh` — то же с `-DFNV_EMU` и `/tmp/stubs_d.ld`. В локальном `fnv_data.o` нет 4 новых символов, они заданы относительно `__fnv_D_01031fac`.
  - Локальный корень игры `/tmp/emu/w/root3` с самодельным пустым `FalloutNV.esm` (только заголовок TES4). С ним запуск доходит до stage 3, но расходится с реальным ESM: падает на 75-м слоте синтетической vtable `TESWaterForm` (`FUN_0057eba0`).

### Последовательность stage 3 (`emu_main.c` и `fnvload/main.cpp` — держать одинаковой)

`fnv_hkshim_init(); __fnv_F_00a89cc0() (NiMain); __fnv_F_00aa7eb0() (IO); tes=calloc(1,0x400); __fnv_F_0044fb20(tes,"Data\\",0,0,0,0) (TES ctor); __fnv_D_011dea10=tes; mf=__fnv_F_00462f40(dh,"FalloutNV.esm"); if(mf) __fnv_F_00471d00(mf,1); __fnv_F_00463070(dh,0) (LoadDataFiles)`.

## 4. Где остановились

Цель текущего этапа: `TESDataHandler::LoadDataFiles` с настоящим FalloutNV.esm должен вернуться без падения. Чиним падение за падением.

Путь сейчас: `LoadDataFiles` → `0x46a370` (+0x18d8) → `0x601170` → `ResetFormData<TESNPC>` → `0x6521e0` → **конструктор BSFaceGenManager `0x650ea0`**.
- `FACEGEN\SI.CTL` уже читается без `BAD FREE` (fix28).
- Последнее падение: `strlen` в `NiGlobalStringTable::AddString`. Причина: `NiFixedString(const char*)` (`0x00438170`) не скомпилирован — он `__forceinline` в `bsfadenode.cpp`, а эта единица в сборку не входит.
- Исправление: реализация в `platform/src/shims.c`, отправлена как `fnvemu_fix29.zip`. **Результат пока не получен** — следующий шаг: пользователь пересобирает (`build.sh`) и запускает (`run.sh`).

Исправления этой сессии (zip отправлены пользователю):

| fix | что |
|---|---|
| 16 | `bgssaveloadhistory`: массив в ctor `FUN_0084ded0` обнулён (patch 0011) |
| 18 | `crt.c`: защищённый `printf` (`%s` NULL/плохой указатель) |
| 22 | stitch: vtable `??_7` из exe, если у юнита меньше слотов |
| 23 | 11 мест, где декомпилятор записал адрес vtable как строку (`p = "0lH"` = байты первого слота) → `&DAT_xxxx` (patch 0012) |
| 24, 28 | поток FaceGen `FUN_00ac5490`: базовый ctor `FUN_00aaaa80` не декомпилирован → вручную `file/archive/flags = 0`, строки базы: filename (+4) пустая, signature (+0x20) = "FRCTL001" (patch 0013) |
| 25, 26 | `S5540_String::_Grow` (MSVC9 `std::string`), выделение через `::operator new` (patch 0014) |
| 27 | stitch: статики внутри функций получают размер из exe (11 шт.) |
| диагностика | `run.sh`: разделы не обрываются на плохом pc; `emu_main.c`: обработчик SIGABRT; `report.py`: новые разделы; `crt.c`: учёт выделений |
| 29 | `shims.c`: `NiFixedString(const char*)` |

## 5. Известные классы ошибок декомпиляции (искать их первыми)

1. Глобальные переменные `DAT_` внутри namespace; адреса exe, записанные литералом; vslot-методы без `this`; `__fastcall`-конструкторы с фиктивным int; функции без определения; пустые конструкторы классов-заготовок; член класса, объявленный как static.
2. **Базовый конструктор только ставит vtable**: поля производного класса не инициализированы (FUN_0084ded0, FUN_00ac5490).
3. **Синтетические vtable классов-заготовок на 1–несколько слотов**, а в exe 78+.
   - Для тех, у кого есть адрес в `units.json`, уже решено (stitch).
   - Осталось **~1140 placeholder-vtable без адреса**. План: класс → его ctor → адрес ctor → настоящее имя класса в `units.json` / RTTI → `??_7Real@@6B@`.
   - Пример: `TESWaterForm` (`FUN_0057eba0`), слот 74 = NULL.
4. Адрес vtable, записанный как строковый литерал из 3 символов (байты адреса первого слота). Найдено и исправлено 11; одно неоднозначное (`tesobjectarma.cpp:346`, `" rH"`, 7 кандидатов).
5. Пустые заготовки как хранилище статиков: исправлено в stitch (рост `.bss`). С глобальными переменными проблемы нет: у них место как в exe.
6. **Строковые классы с разной раскладкой в разных TU** (`NarrowString`, `GameString`, `S5540_String`, `BxString`): все — MSVC9 `{alloc, buf[16]/ptr, size, res}`. Внимание на непостроенные строки и разные аллокаторы.
7. Отсутствующие inline-функции STL (`_Grow` и т.п.) и `__forceinline`-определения в единицах, которые не собираются.
8. `__thiscall` на ARM: `this` в r0, аргументы с r1. Аргументы-классы по значению передаются по указателю, уничтожает их вызываемая функция (MS ABI).

## 6. Дальше

1. Получить отчёт после fix29 и продолжить цикл до возврата `LoadDataFiles`.
2. Массово исправить placeholder-vtable по связке ctor → настоящий класс.
3. Список MISSING (28; например, IndexBufferBlock<NiTriShapeData> ctor, `~TESFile`, `TESModel::Set/GetModelFilePath`, `BSSimpleList<InventoryItemEntry>` ctor, `0x469860`, `0x402d40`, `0x50f9a0` …). Сюда же adjustor-thunk-и вторичных vtable и 28 несобранных единиц (в том числе `bsfadenode.cpp`).
4. Повторить на 3DS (последний прогон на железе был до fix11). Память: ~72 МБ свободно против ~240 МБ ESM → потоковая загрузка записей.
5. Потом: CTDA (условия), рендер на citro3d, Havok → Jolt за слоем `bhk*`.

## 7. Файлы

Все исходники и инструменты лежат в проекте (claude.ai Project «CoolEngineLite3DS») по тем же путям: `platform/…`, `tools/…`, `fnvload/…`. Свежий архив всех текущих файлов приложен к этому сообщению (`coolengine_current.zip`).
