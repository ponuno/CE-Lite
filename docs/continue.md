# Продолжение работы над fnvemu (Fallout: New Vegas → эмулятор)

Актуально на 2026-11-08. Этот файл — краткая инструкция, чтобы продолжить с любого места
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

- Стадии 0, 1a, 1b, 2 проходят. Стадия 3 (конструктор TES + `TESDataHandler::LoadDataFiles`)
  доходит до инициализации форм/ссылок и падает примерно через 5–7 минут.
- Последнее падение (после правки extra-data): `TESLeveledList::PopulateContainerWithLeveledItems`
  (`0x00487f70+0x17c`), но вызов идёт из `InventoryChanges::FUN_004d1440` (`0x004d1440`).
  Этот путь **не** проходит через шим `0x00488350`, поэтому проверка указателя leveled-списка там
  не срабатывает.
- MISSING: 25 записей (см. `docs/missing-triage.md`, там же реализованные и отложенные).
- Уже сделано (кратко):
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

## 5. Следующие шаги

1. Разобрать `InventoryChanges::FUN_004d1440` (`0x004d1440`): откуда берётся указатель
   leveled-списка перед `PopulateContainerWithLeveledItems`.
2. Добавить такую же проверку/ленивое разрешение, как в `0x00488350`:
   - `this` должен быть настоящим `TESLeveledList` (vtable в `.rodata`, не просто «в куче»);
   - если в записях LVLO остались сырые formID — вызвать `TESLeveledList::InitItem`
     (`0x00488570`) с владеющей формой (`self - 0x30`).
3. Пересобрать и прогнать, разобрать следующий отчёт.
4. Закрывать MISSING по приоритету из `docs/missing-triage.md`:
   `SetEditorID_AtRuntime`, `~TESFile`, `TESConditionItem`, vtable-слоты (`slotN`, `vfn_NN`),
   SpeedTree random, Havok-заглушки.
5. Долгосрочно: пересшивка устаревших объектов (полный пайплайн decompcc → stitch → fnvload),
   а не только шимы.

## 6. Правила

- Не выкладывать в репозиторий ассеты игры, exe, `fnv_data.o`, ESM — только код.
- Не советовать снимать SteamStub.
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
