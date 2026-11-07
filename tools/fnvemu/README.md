# fnvemu — запуск fnvload на ПК (WSL2 + qemu-arm), с твоими данными

Тот же код, что идёт на 3DS (сшитые объекты + platform + твой fnv_data.o), собирается как ARM-Linux программа и
запускается в qemu-arm под gdb. При падении скрипт сам пишет report.txt: докуда дошли, регистры, функция падения,
цепочка вызовов (адреса уже переведены в имена __fnv_F_...). Ничего из exe/ESM никуда не уходит — всё локально.

## Один раз
В WSL (Ubuntu):
    sudo apt-get install -y unzip
    cp /mnt/c/Users/<ты>/Downloads/fnvemu.zip ~ && cd ~ && unzip -o fnvemu.zip -d fnvemu && cd fnvemu
    ./setup.sh

## Каждый раз, когда обновилась папка fnvload (новые obj/ или make data)
    ./build.sh /mnt/c/msys64/home/vasya/Downloads/fnvload/fnvload     # ~10-30 с

## Запуск
    ./run.sh /mnt/d/путь/к/копии/3ds/fnv        # папка как sdmc:/3ds/fnv: Data/FalloutNV.esm, Fallout.ini, ...
Можно указать саму SD-карту, или прямо папку игры в Steam
("/mnt/d/SteamLibrary/steamapps/common/Fallout New Vegas enplczru" — в кавычках из-за пробелов). Можно указать саму SD-карту (например /mnt/e/3ds/fnv). Держи папку на диске Windows (/mnt/c, /mnt/d ...):
там имена файлов без учёта регистра, как ждёт игра.

Результат: report.txt (его и присылай) и run.log (полный лог, если попрошу).
`./run.sh <папка> 2` — остановиться после этапа 2. `FNVEMU_TIMEOUT=1800 ./run.sh ...` — если зависает дольше 15 мин.

Отличия от 3DS: здесь glibc вместо newlib и нет проверки выравнивания ARM11, поэтому редкие падения,
зависящие от libc или выравнивания, видно только на железе. Всё остальное воспроизводится 1:1.
