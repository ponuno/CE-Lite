# Asset converter for the 3DS port

Первый шаг подготовки ассетов Fallout: New Vegas для New 3DS. Инструмент
работает **только на ПК**, читает оригинальные BSA/DDS и пишет производный
набор в отдельный каталог. Игровые файлы не изменяются.

Пока поддерживаются только **текстуры**. NIF-меши, анимации, звук и упаковка
обратно в BSA — следующие этапы.

## Модели (первый рендер)

`convert_model.py` читает статический NIF из `Data`/BSA и пишет простой
бинарный меш `scene.f3m` (позиции, UV, нормали, индексы) плюс `.t3x` для
диффузной текстуры:

```bash
python tools/assets/convert_model.py \
    --game "D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru" \
    --nif "meshes/clutter/snowglobes/snowglobedisplay.nif" \
    --out D:/fnv-viewer --max-texture 512
```

Поддерживаются `BSFadeNode`/`NiNode`, `NiTriShape`/`NiTriStrips`,
`NiTriShapeData`/`NiTriStripsData`, `BSShaderPPLightingProperty`,
`BSShaderTextureSet`, `NiMaterialProperty`. Коллизии, скины, анимации и
частицы пропускаются по размеру блока. NIF-версия — только Bethesda
20.2.0.7 (BSVER 34, Fallout 3/NV).

Результат проверяется приложением `platform/3dsviewer`: оно грузит
`sdmc:/3ds/fnvviewer/scene.f3m`, текстуры через `Tex3DS_TextureImportStdio`
и рисует модель с освещением citro3d.


## Что делает

```
BSA (или loose-файл) -> DDS -> уменьшение с сохранением пропорций
                     -> TGA -> tex3ds -> .t3x (+ manifest.json)
```

- Читает архивы Bethesda BSA v104/v105 (Fallout 3 / New Vegas / Skyrim).
- Декодирует DXT1, DXT2, DXT3, DXT4, DXT5 и несжатые RGB/RGBA.
- Уменьшает текстуру до `--max-size` по длинной стороне, пропорции сохраняются.
- Отдаёт TGA в `tex3ds`, который делает ETC1/ETC1A4, mipmaps, swizzling и
  дополнение до power-of-two. Рантайм читает результат через
  `Tex3DS_TextureImportFD` (`<tex3ds.h>` из libctru).
- Пишет `manifest.json`: исходный путь, формат, размеры, размер `.t3x`,
  ошибки и дубликаты между архивами.

Нормали (`*_n.dds`) по умолчанию пропускаются: блочное сжатие ETC портит
векторные данные. Для них позже нужен отдельный путь (BC5/распаковка в
кастомный формат). Флаг `--include-normals` заставляет конвертировать их
как обычные текстуры — для экспериментов.

## Использование

```bash
# одна папка текстур, максимум 256 px
python tools/assets/convert_textures.py \
    --game "D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru" \
    --out  D:/fnv-assets-test \
    --filter "*clutter/snowglobes/*_d.dds" \
    --max-size 256

# все диффузные текстуры до 512 px (долго: архивы ~1.2 ГБ, tex3ds на каждую)
python tools/assets/convert_textures.py --game ... --out ... --max-size 512

# только посмотреть, что попадёт под фильтр
python tools/assets/convert_textures.py --game ... --out ... --dry-run
```

Полезные параметры:

| Параметр | Значение |
|---|---|
| `--filter` | fnmatch-шаблон по пути в нижнем регистре, по умолчанию `textures/*.dds` (`*` также покрывает `/`) |
| `--max-size` | максимальная сторона результата, по умолчанию 512 |
| `--format` | значение `tex3ds -f`, по умолчанию `auto-etc1` |
| `--no-mipmaps` | не генерировать mipmaps |
| `--keep-tga` | оставить промежуточный TGA рядом с `.t3x` |
| `--tex3ds-args` | дополнительные аргументы `tex3ds` |
| `--limit N` | обработать только N первых текстур |

`tex3ds` ищется в `PATH`, в `C:/devkitPro/tools/bin/tex3ds.exe` и в
`/opt/devkitpro/tools/bin`. Переопределить путь: переменная `TEX3DS`.

## BSA

Отдельный просмотрщик/экстрактор:

```bash
python tools/assets/bsa.py list "Data/Fallout - Textures.bsa" --filter "*snowglobe*"
python tools/assets/bsa.py extract "Data/Fallout - Textures.bsa" \
    "textures/clutter/snowglobes/snowglobe_glass_d.dds" out.dds
```

Особенности формата, которые учтены в `bsa.py`:

- offset папки в таблице хранится как `смещение_имени + суммарная_длина_имён`;
- таблица имён файлов лежит отдельным блоком после блока папок;
- у Fallout 3/NV (флаг `0x100`) каждый блок данных начинается с bzstring
  полного пути, затем идёт `uint32` исходного размера и zlib-поток;
- в некоторых архивах таблица имён заканчивается пустыми строками — они
  отбрасываются.

## Ограничения

- Только base level DDS: mipmaps пересоздаются `tex3ds`.
- Cube maps, volume textures, BC4/BC5 не поддерживаются (попадают в
  `manifest.json` как ошибки).
- DXT2/DXT4 трактуются как DXT3/DXT5 (это одно и то же сжатие, отличается
  только трактовка alpha).
- Пропорции сохраняются; power-of-two и UV-подрезание — на стороне tex3ds.
- Loose-файлы в `Data/Textures` имеют приоритет над архивами; при дубликатах
  между BSA побеждает архив, идущий раньше по алфавиту (для ванильных
  архивов это ожидаемый порядок; при необходимости можно добавить учёт
  load order).

## Следующий шаг

Взять одну статическую модель (`NIF`), выгрузить её текстуры этим
конвертером и загрузить `.t3x` в тестовом приложении citro3d. Так проверим
весь путь «BSA -> экран консоли» до того, как расширять конвертер на меши.
