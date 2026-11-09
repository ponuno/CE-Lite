# Handoff: Fallout: New Vegas на New 3DS (2026-11-09)

Это краткая точка входа для нового чата. Полная история — `docs/continue.md`.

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
- **Предыдущая сборка `1ec8fc75ff96` на железе упала** на `LoadForm 66552`:
  дамп 37, `PC=0x004cb764` (`TESForm::GetFormType`, `r0=0`),
  `LR=0x0051e6f8` (`InitReference`). Причина — шим `GetUsesLeveledTemplate`
  делал lazy-init значения из `+0x24`, не проверив, что это шаблон типа
  `0x2C/0x2D`. На консоли «мусор» прошёл эвристику (heap + vtable),
  в эмуляторах — нет.
- **Сборка `a440d72e6f4c` подтверждена на железе** (`H:\3ds\fnvload.3dsx`);
  железный лог содержит `fnvload build 2026-11-08T23:15:08Z-a440d72e6f4c`.
- **В железном логе нет строки `Stage 3 finished` не из-за падения:** на SD нет
  `auto.txt`, поэтому `wait_start()` печатает сообщение только на экран
  (`printf`), а не в `fnvplat.log`. После нажатия START процесс штатно вышел —
  отсюда `MISSING` деструкторы в конце. Исправить логирование — в следующей
  сборке (использовать `SAY` и в ручном режиме).

## Успешная сборка

- ID: `2026-11-08T23:15:08Z-a440d72e6f4c`
- Артефакты:
  `%LOCALAPPDATA%\Temp\opencode\fnv-fixed-2026-11-08T231508Z-a440d72e6f4c\`
- `fnvload.3dsx`: 12 654 560 байт,
  SHA256 `36C955AB6F380B4B83534EA00C8D1F0D9488530C862E1FD0F3865DAEF9B92CF3`
- Скопировать в `H:\3ds\fnvload.3dsx` (уже сделано).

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

1. **Первый рендер закрыт.** `tools/assets/convert_model.py` + `platform/3dsviewer`
   выводят статическую модель на железо. Дальше: расширять покрытие NIF
   (другие типы узлов, alpha, normal maps), затем переносить рендер в `fnvload`.
2. **Логирование ручного режима.** Заменить `printf` в `wait_start()` на `SAY`,
   чтобы `Stage 3 finished` и приглашения попадали в `fnvplat.log` и без `auto.txt`
   (сделать в следующей сборке).
3. Если железо снова упадёт: прислать `fnvplat.log` + дамп Luma, разобрать
   `tools/emu/luma_dump.py ... fnvload.elf`. Воспроизвести в Azahar
   (400%, локальный ESM), при необходимости включить GDB-стаб и снять `bt`.
4. После любого изменения снова прогнать native `fnvemu` и Azahar; не коммитить
   игровые ассеты/ESM/exe/`fnv_data.o`.
