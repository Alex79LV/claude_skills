#!/bin/bash
# Собирает проект Simplicity Studio 6 из командной строки:  build.sh <папка проекта>
# Заново создаёт служебные файлы (slc.sh), собирает GCC, печатает размер и адрес начала программы, делает .gbl.
# Итог — <папка>/cmake_gcc/build/base/<имя>.hex, .s37, .bin, .gbl. Микросхему НЕ прошивает.
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/env.sh"
[ -d "$1" ] || { echo "укажите папку проекта"; exit 1; }
dir=$(cygpath -m "$(cd "$1" && pwd)")
slcp=$(ls "$dir"/*.slcp 2>/dev/null | head -1)
[ -n "$slcp" ] || { echo "в $dir нет файла .slcp"; exit 1; }
name=$(sed -n 's/^project_name: *//p' "$slcp" | tr -d '\r"' | head -1)

log=$(mktemp)
bash "$here/slc.sh" generate "$slcp" -tlcn gcc -o vscode,cmake -cpproj > "$log" 2>&1 || { cat "$log"; exit 1; }
cd "$dir/cmake_gcc"
"$(where cmake)/bin/cmake.exe" --workflow --preset project > "$log" 2>&1 || { { grep -iE "error|warning:" "$log" || tail -20 "$log"; } | sed "s|$dir/||g"; exit 1; }
grep "warning:" "$log" | sed "s|$dir/||g" || true

out="build/base/$name"
gcc="$(where gcc-arm-none-eabi)/bin/arm-none-eabi-"
"${gcc}size" "$out.out"
start=$("${gcc}objdump" -h "$out.out" | awk '$2 == ".vectors" { print $4 }')
echo "начало программы: 0x$start"
# У чипов серии 2 загрузчик лежит в начале основной флеш (btl_interface.h), а база флеш выровнена на 16 МБ.
if [[ "$name" != bootloader-* && "$start" == *000000 ]]; then
  echo "ВНИМАНИЕ: программа ляжет на место загрузчика и сотрёт его. Нужен компонент bootloader_interface в .slcp"
fi
if [[ "$name" != bootloader-* ]]; then
  "$(where commander)/commander.exe" gbl create "$out.gbl" --app "$out.s37" > "$log" 2>&1 || { cat "$log"; exit 1; }
fi
echo "готово: $dir/cmake_gcc/$out.*"
