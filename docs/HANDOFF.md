# Handoff: Fallout: New Vegas на New 3DS (2026-11-09)

Это краткая точка входа для нового чата. Полная история — `docs/continue.md`.

## Статус

- **Stage 3 полностью проходит в Azahar** на настоящем 3dsx: `LoadDataFiles returned 1`,
  `Stage 3 finished.` (~187 с при 400% CPU, локальный ESM).
- **Native `fnvemu` тоже проходит:** `LoadDataFiles returned 1`, `exited normally`,
  359.92 с с теми же обёртками.
- **Аппаратная проверка финальной сборки ещё идёт** (пользователь проверяет на консоли).
  Последняя подтверждённая железная точка — сборка `ce8db20184f3` доходила до
  `LoadForm 66552` и падала; финальная сборка `1ec8fc75ff96` на железе ещё не подтверждена.
- `H:` сейчас **не смонтирован**, поэтому успешная сборка на SD не скопирована.
  Проверить ID в консольном логе: `fnvload build 2026-11-08T22:09:04Z-1ec8fc75ff96`.
  Если там `d7a6...`/`ce8d...` — консоль запускает старую сборку.

## Успешная сборка

- ID: `2026-11-08T22:09:04Z-1ec8fc75ff96`
- Артефакты:
  `%LOCALAPPDATA%\Temp\opencode\fnv-fixed-2026-11-08T220904Z-1ec8fc75ff96\`
- `fnvload.3dsx`: 12 654 468 байт,
  SHA256 `EC5B9A27558C690BBADBBCE480F658E08D6AAEF10291DC9E5703DDE178132701`
- Скопировать в `H:\3ds\fnvload.3dsx`, когда SD появится.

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

Коммиты: `ce8b872`, `9bc15f4`, `e09fd30`, `2674b97` (и более ранние — в `git log`).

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

## Важные оговорки

- **Не считать Azahar доказательством железа.** Тайминги, неинициализированная память
  и SD могут отличаться; wrappers — защитные обходы, а не доказанная первопричина.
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
- **Успешная сборка не на SD** (`H:` не смонтирован).

## Следующие шаги

1. Дождаться консольного прогона. Проверить в `fnvplat.log` строку
   `fnvload build ...` — должна быть `2026-11-08T22:09:04Z-1ec8fc75ff96`.
   Если нет — скопировать артефакт на SD и повторить.
2. Если железо упадёт: прислать `fnvplat.log` + дамп Luma. Воспроизвести в Azahar
   (400%, локальный ESM), при необходимости включить GDB-стаб и снять `bt`.
3. После любого изменения снова прогнать native `fnvemu` и Azahar; не коммитить
   игровые ассеты/ESM/exe/`fnv_data.o`.
