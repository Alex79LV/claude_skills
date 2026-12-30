#!/bin/bash
# Собирает проект Simplicity Studio 6 из командной строки:  build.sh <папка проекта>
# Заново создаёт служебные файлы (slc.sh), собирает GCC, печатает размер и адрес начала программы, делает .gbl.
# Итог — <папка>/cmake_gcc/build/base/<имя>.hex, .s37, .bin, .gbl. Микросхему НЕ прошивает.
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/env.sh"
[ -d "$1" ] || { echo "укажите папку проекта: build.sh <папка>"; exit 1; }
dir=$(cygpath -m "$(cd "$1" && pwd)")
slcp=$(find "$dir" -maxdepth 1 -name "*.slcp")
[ -n "$slcp" ] || { echo "в $dir нет файла .slcp"; exit 1; }
[ "$(wc -l <<< "$slcp")" -eq 1 ] || { echo "в $dir несколько файлов .slcp:"; echo "$slcp"; exit 1; }
name=$(sed -n 's/^project_name: *//p' "$slcp" | tr -d '\r"' | head -1)
cmake=$(where cmake) || { echo "не установлен cmake (slt install cmake)"; exit 1; }
gcc=$(where gcc-arm-none-eabi) || { echo "не установлен gcc-arm-none-eabi"; exit 1; }
commander=$(where commander) || { echo "не установлен commander"; exit 1; }
gcc+="/bin/arm-none-eabi-"

log=$(mktemp)
bash "$here/slc.sh" generate "$slcp" -tlcn gcc -o vscode,cmake -cpproj > "$log" 2>&1 || { cat "$log"; exit 1; }
# Непонятый вывод генератор выбрасывает из config/ с кодом возврата 0. CTS/RTS и PTI без проводов — обычный шум.
lost=$(grep "Location mismatch" "$log" | grep -vE "for (CTS|RTS|DCLK|DFRAME|DOUT)" | sort -u || true)
[ -z "$lost" ] || { echo "ВНИМАНИЕ: генератор не понял выводы — порт пишется только SL_GPIO_PORT_x:"; echo "$lost"; }

cd "$dir/cmake_gcc"
if ! "$cmake/bin/cmake.exe" --workflow --preset project > "$log" 2>&1; then
  { grep -iE "error|warning:|undefined reference|multiple definition|overflowed|will not fit" "$log" || tail -20 "$log"; } | sed "s|$dir/||g"
  exit 1
fi
grep "warning:" "$log" | sed "s|$dir/||g" || true
# Повторная сборка не компилирует неизменённые файлы и предупреждений не повторяет — ненастроенное ищем в самих файлах.
if left=$(grep -rnE "^ *#warning" "$dir/config"); then echo "не настроено:"; sed "s|$dir/||" <<< "$left"; fi

out="build/base/$name"
"${gcc}size" "$out.out"
start=$("${gcc}objdump" -h "$out.out" | awk '$2 == ".vectors" { print $4 }')
echo "начало программы: 0x$start"
if [[ "$name" != bootloader-* ]]; then
  # У серии 2 загрузчик лежит в начале основной флеш (btl_interface.h), а база флеш — 0 или 0x08000000.
  if [[ "$start" == *000000 ]]; then
    echo "ВНИМАНИЕ: программа ляжет на место загрузчика и сотрёт его. Нужен компонент bootloader_interface в .slcp"
  fi
  "$commander/commander.exe" gbl create "$out.gbl" --app "$out.s37" > "$log" 2>&1 || { cat "$log"; exit 1; }
fi
echo "готово: $dir/cmake_gcc/$out.*"
