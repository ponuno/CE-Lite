# MISSING-триаж (37 записей из `report.txt`, + 4 появившихся позже)

Источник: `report.txt` полного прогона (37 записей `MISSING (#n, call k, returns 0)`), плюс записи,
появившиеся после закрытия первых: `floor`, `ceil`, `MersenneTwister::GetRandomGenerator`,
`AIList_CreatureInit::Size`. После реализованных CRT-функций и шимов в последнем прогоне осталось **25**
записей (см. отчёт).
Классификация — по таблице из `missing-howto.md`: A (CRT/MSVC), B (есть декомпиляция, единица не собрана),
C (`inline`/`__forceinline`), D (`unmatched_name`), E (слот vtable-заготовки), F (не декомпилировано).

Столбец «Адрес» — из `units.json` (`units[].symbols` / `units[].functions`); для `__fnv_F_XXXXXXXX` адрес
берётся из имени. `@fnv`-источник ищется по `/tmp/fnv_decomp/src/**/*.cpp`.

## Сводка

| Вид | Кол-во | Комментарий |
|---|---|---|
| A (CRT) | 9 | реализованы в `platform/src/crt.c` (см. ниже) |
| B (единица не собрана) | 9 | Havok/SpeedTree/некоторые игровые единицы |
| C (inline) | 2 | `IndexBufferBlock`, `ListX` dtor |
| D (имя не сопоставлено) | 10 | нужен адрес/раскладка |
| E (слот vtable) | 3 | не реализовывать — чинить vtable |
| F (нет декомпиляции) | 4 | писать по смыслу |

## Таблица

| # | Имя | Вид | Адрес / источник | Что делаем |
|---|---|---|---|---|
| 1 | `??0IndexBufferBlock<NiTriShapeData>` | C | адреса в `units.json` нет | Шаблонный ctor из header-unit; нужен layout `NiTriShapeData::IndexBufferBlock` — либо собрать header-unit, либо перенести ctor в `shims.c` после разбора полей |
| 2 | `__fnv_F_00d4ba30` | B (Havok) | `0x00d4ba30`, `hkpstoragemeshshape.cpp:602` | Хватит заглушки (Havok заменяется на Jolt) |
| 3 | `__fnv_F_00c93d10` | B (Havok) | `0x00c93d10`, `hkpworld.cpp:3418` | Заглушка |
| 4 | `__fnv_F_00e3e380` | B (Havok) | `0x00e3e380`, `hkxvertexbuffer.cpp:154` | Заглушка |
| 5 | `__fnv_F_00e46300` | B (Havok) | `0x00e46300`, `hkpgravitygun.cpp:82` | Заглушка |
| 6 | `__fnv_F_00b43510` | B | `0x00b43510`, `Random::Set(double)`, `speedtree/librandom_source/robertdavies_random.cpp:69` | Собрать `robertdavies_random.cpp` (Newran) — функция 220 байт, реализация есть в декомпиляции |
| 7 | `__fnv_F_00b43ae0` | B | `0x00b43ae0`, `Normal::Normal()`, там же:48 | Собрать ту же единицу |
| 8 | `__fnv_F_00ec3289` | F | `0x00ec3289`, не в `units.json`; вызывается из `_GLOBAL__sub_I_global_object_initializers_o2*` | Ctor глобального объекта O2-варианта (`GlobalObjectO2_00ec3289 g_0126fb90/…`). Нужно понять класс по адресу 0xec3289; пока объекты остаются нулевыми |
| 9 | `__fnv_F_00ec3a75` | F | `0x00ec3a75`, там же (`GlobalObjectO2_00ec3a75 g_0126fc10(arg0,0,1)`) | То же |
| 10 | `__fnv_F_00a62110` | B | `0x00a62110`, `nipoint3_console.cpp:14`, `gNiPoint3StartupDst = gNiPoint3StartupSrc` | **Реализовано** в `shims.c` (копия 17 DWORD из `0x011aa2a0` в `0x011f4600`) |
| 11 | `__fnv_F_00cbb930` | B (Havok) | `0x00cbb930`, `hkbasesystem.cpp:56` | Заглушка |
| 12 | `??1ItemChangeListNode` | D | `bssimplelist.cpp:793` — только объявление; есть `??_GItemChangeListNode` `0x004702f0` | Нужен адрес обычного dtor; вероятно, удаляет `m_item` и цепочку — пока не реализуем |
| 13 | `__fnv_F_00469860` | B (folded) | `0x00469860`, `TESDataHandler::FormIDExists(unsigned)` (десятки алиасов) | **Реализовано** в `shims.c`: `GetFormByID(id) != 0` |
| 14 | `??1TESFile` | B | `0x004709f0`, `tesfile.cpp:1671`, тело есть | Единица `tesfile.cpp` собрана, но dtor в объекте отсутствует (устаревшие объекты). Правильно — пересшивка/`fork-patch`; временно можно перенести тело в `shims.c` (тянет `CloseTESFile`, `RemoveAll`, `ClearTempIDOwner`, `ClearThreadSafeFiles`) |
| 15 | `__fnv_F_00402d40` | D | `0x00402d40`, `BaseFormComponent::Init` | **Реализовано** пустым (базовый virtual по умолчанию, как `Free`) |
| 16 | `__fnv_F_0050f9a0` | F/D | `0x0050f9a0`; алиасы `TESActorBaseData::FUN_0050f9a0(TESLevItem*)` и др. | Нужен offset поля death item в `TESActorBaseData`; после этого — простой setter в `shims.c` |
| 17 | `?SetModelFilePath@TESModel@@UAAXPBD@Z` | D | `TESModel::m_kModelFilePath` (`BSStringT<char>`, +4) | **Реализовано** в `shims.c` через `BSStringT<char>::Set` (0x004037f0) |
| 18 | `?GetModelFilePath@TESModel@@UAAPBDXZ` | D | там же | **Реализовано** в `shims.c`: вернуть `BSStringT<char>::pString` |
| 19 | `__fnv_F_00404d80` | A | `0x00404d80` = `strcpy_s` | **Реализовано** в `crt.c` (делегирует `__fnv_F_00ec65a6`) |
| 20 | `__fnv_F_0065de30` | D/F | `0x0065de30`, ctor-подобные алиасы (`??0FUN_0065de30…`) | Нужен класс/раскладка; пока не трогаем |
| 21 | `??0FUN_00aaaa80…` | F/E | `0x00aaaa80` = dtor ImageReader | Обходится (fix28); не реализовывать |
| 22 | `_delete` | A | `0x00aa1460` = sized `operator delete` | **Реализовано** в `crt.c`: `_delete(void*, unsigned)` → `operator delete` |
| 23 | `?Call@FUN_004804d0_standin@@UAAXXZ` | E | слот vtable-заготовки | Не реализовывать — подставить vtable из exe (`exe_vtables.tsv`/RTTI) |
| 24 | `?slot0@Texture5415@@UAAXXZ` | E | то же | То же |
| 25 | `__fnv_F_00ec6cde` | A | `0x00ec6cde` = `fabs(double)` | **Реализовано** в `crt.c` |
| 26 | `?ExtraLevCreaModifierCtor@@YAPAXPAX@Z` | B/D | `0x00435040`, `extradataobjects.cpp:1133` | **Реализовано** в `shims.c` (BSExtraData(0x1E), vtable `0x01015e10`, `m_iModifier=4`; вызов идёт через прототип `void*(void*)`) |
| 27 | `__fnv_F_008d0430` | D | `0x008d0430`, `LowProcess::GetCurrentPackageData()` (folded getter) | Нужен offset поля; после — `return *(void**)(this+off)` в `shims.c` |
| 28 | `__fnv_F_00ec6cc4` | A | `0x00ec6cc4` = `vsprintf(char*, const char*, va_list)` | **Реализовано** в `crt.c` |
| 29 | `?__vecDelDtor@FUN_00670b30@@QAAPAXI@Z` | D | `0x00670b30` = `??_E/??_G` (scalar/vector deleting dtor) | Нужен адрес/тело обычного dtor; пока не реализуем |
| 30 | `??1FUN_00670b30` | D | там же (`0x0067f030` — ctor) | То же |
| 31 | `??1TESConditionItem` | D | `tescondition_decls.h`; тела в декомпиляции нет | Нужна раскладка `TESConditionItem`; вероятно, удаляет условие/данные |
| 32 | `?vfn_18@TESModel@@UAAXPBD@Z` | E | слот vtable-заготовки для `SetModelFilePath` | Не реализовывать — чинить vtable; прямая функция теперь есть (п. 17) |
| 33 | `?SetEditorID_AtRuntime@TESForm@@UAA_NPBD@Z` | D | тела в декомпиляции нет | **Важно.** Нужен offset `m_editorID` в `TESForm` и вставка в `ms_pEditorIDMap`; пока не реализовано |
| 34 | `__fnv_F_00eca38d` | A | `0x00eca38d` = `sprintf_s(char*, unsigned, const char*, …)` | **Реализовано** в `crt.c` |
| 35 | `??1ListX@fnv_0061a5a0` | C/D | локальный `ListX` в `SortTopicList` (`testopic.cpp`/staging) | Простой dtor списка (очистка узлов); можно перенести в `shims.c` после сверки с `ListX` |
| 36 | `??1InventoryChanges@fnv_00431890` | D | `inventorychanges.cpp`; тела в декомпиляции нет | Нужна раскладка `InventoryChanges`; вероятно, чистит список и освобождает extras |
| 37 | `__fnv_F_00ec7d40` | A | `0x00ec7d40` = `abs(int)` | **Реализовано** в `crt.c` |
| 38 | `__fnv_F_00ec6940` | A | `0x00ec6940` = `floor(double)` (появилась в следующем прогоне) | **Реализовано** в `crt.c` |
| 39 | `__fnv_F_00ec9e10` | A | `0x00ec9e10` = `ceil(double)` | **Реализовано** в `crt.c` |
| 40 | `__fnv_F_00476c00` | D | `0x00476c00`, `MersenneTwister::GetRandomGenerator()`; `@fnv` в `bsrandom.cpp` не найден | **Реализовано** в `shims.c`: function-local static 0x9CC байт через настоящий ctor `0x00aa5140` (mti=0x271, первое обращение сидирует от `GetTickCount`) |
| 41 | `?Size@AIList_CreatureInit@@UAAIXZ` | D/E | слот vtable-заготовки (`AIList_CreatureInit`) | Появился после закрытия 39; проверить vtable/класс, не реализовывать заглушкой |

## Что уже исправлено в этой итерации

`platform/src/crt.c`:
- `__fnv_F_00ec6cde` — `fabs(double)`
- `__fnv_F_00ec7d40` — `abs(int)`
- `__fnv_F_00ec6940` — `floor(double)`
- `__fnv_F_00ec9e10` — `ceil(double)`
- `__fnv_F_00ec6cc4` — `vsprintf`
- `__fnv_F_00eca38d` — `sprintf_s`
- `__fnv_F_00404d80` — `strcpy_s`
- `_delete(void*, unsigned)` — sized `operator delete`

Сессия 2026-11-08 (стадия 3, после extra-data):
- `shims.c`: разрешение LVLO в путях `0x004BFFB0`/`0x00487BE0` (raw ID `0x01083E1`);
- `shims.c`: `MersenneTwister::GetRandomGenerator` (`0x00476C00`);
- `shims.c`: `NiTMapBase::RemoveAll` (`0x00438AF0`) с проверкой count/table;
- `init.c`: stand-in `BSAudio` (`DAT_011F6D98`), `bInitialized = 0`;
- `shims.c`: проверка `TESClass*` в `0x00884350`/`0x00502430`, диапазон vtable до `0x00E78000`;
- `shims.c`: ABI-шимы возврата структур `0x0056FA00`, `0x0056FB10`;
- `shims.c`: vtable `IdleAnimationManager` (`0x00600AD0`/`0x00600B00`);
- `shims.c`: `GetAt`/`SetAt` (`0x00853130`/`0x0084D310`) — **ключ сравнения передаётся значением
  `*(node+4)`**, иначе `TESForm::GetFormByID` всегда возвращал 0;
- `shims.c`: `BGSDefaultObjectManager::Instance` (`0x0058D680`) — статический инстанс;
- `shims.c`: `TESDataHandler::LoadForm` (`0x004601D0`) — реконструкция + создание формы для case 89;
- `shims.c`: `ParentCellData::GetContainingCell` — `ref+0x40`, трап закрыт;
- `shims.c`: `GetHeadPos` (`0x00559450`) — null/low this;
- `shims.c`: `FindIdleArrayEntry` (`0x00600700`), `ClearIdleData` (`0x00600170`),
  `SetWeaponFiles` (`0x005FF950`) — защита от несовместимого ModelLoader;
- `crt.c`: низкие указатели в `strcpy_s`/`strcat_s`/`strncpy_s` дают `EINVAL`;
  `strlen`/`strcmp`/`strrchr`/`strchr`/`strstr`/`strncmp` переживают null;
- `tools/emu/find_literal_vtables.py` — поиск класса ошибок №4 (адрес в 3-символьном литерале);
- `shims.c`: `0x004812F0` = `strstr` (MISSING #29);
- `shims.c`: `_Deallocate` для `fnv_0041fd80`/`fnv_00411c50` → `operator delete` (MISSING #21/#28);
- `shims.c`: пустой dtor `S_0041fe10_Item` (MISSING #20);
- `shims.c`: `PlayerCharacter::GetCharacterProgressionInfo` (`0x00464E10`) при `g_thePlayer == NULL`
  (последняя строка `LoadDataFiles`, иначе `this+0x878` → SIGSEGV).

`platform/src/shims.c`:
- `__fnv_F_00469860` — `TESDataHandler::FormIDExists`
- `__fnv_F_00402d40` — `BaseFormComponent::Init` (пусто)
- `__fnv_F_00a62110` — копия таблицы `gNiPoint3StartupDst = gNiPoint3StartupSrc`
- `?GetModelFilePath@TESModel@@UAAPBDXZ` / `?SetModelFilePath@TESModel@@UAAXPBD@Z`
- `?ExtraLevCreaModifierCtor@@YAPAXPAX@Z`

Важно: в объектах этого проекта MSVC-имена хранятся с `~` вместо `@` (`?GetModelFilePath~TESModel~~UAAPBDXZ`),
поэтому в `__asm__`-метках новых шимов используются именно `~`-имена. Проверка после сборки:

```
arm-linux-gnueabihf-nm emu.elf | grep -E 'GetModelFilePath~TESModel|SetModelFilePath~TESModel|ExtraLevCreaModifierCtor| T _delete$'
```

Все перечисленные символы должны быть `T` (strong), а не `W` (trap).

## Что нельзя закрыть правкой платформы (нужен пересшив или fork-patch)

- **Вид E**: 23 (`FUN_004804d0_standin::Call`), 24 (`Texture5415::slot0`), 32 (`vfn_18@TESModel`) — это
  признаки неверной vtable; реализовывать заглушки нельзя (howto §1E). Нужен `exe_vtables.tsv`/RTTI и
  исправление в `tools/stitch/stitch.py`.
- **Вид B, единица есть, но не собрана**: 2–7, 10, 11, 14. Для Havok (2–5, 11) достаточно пустых заглушек;
  `robertdavies_random.cpp` (6–7) лучше собрать; `~TESFile` (14) — пересшивка `tesfile.cpp`.
- **Вид D/F, нужна информация об адресе/раскладке**: 1, 8, 9, 12, 16, 20, 27, 29–31, 33, 35–36. Для 8/9
  (`0x00ec3289`, `0x00ec3a75`) — это ctors глобальных объектов O2-варианта, их классы в `units.json`
  отсутствуют; для 33 (`SetEditorID_AtRuntime`) — нужен offset `m_editorID` и работа с `ms_pEditorIDMap`.

## Пересборка

```
./build.sh /mnt/c/Users/vasya/Downloads/fnvload/fnvload
```
Файлы, которые нужно синхронизировать в рабочую копию `~/fnvemu/src/`: `crt.c`, `shims.c` (и `msvcrt.c`,
если правился guard `__RTDynamicCast`).
