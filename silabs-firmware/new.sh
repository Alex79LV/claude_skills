#!/bin/bash
# Создаёт проект из примера SDK под чип или модуль без платы:
#   new.sh <пример> <чип> <новая папка проекта> [компонент[:экземпляр] ...]
#     new.sh blink_baremetal MGM260PD22VNA firmware/blink
#     new.sh cli_baremetal MGM260PD22VNA firmware/cli iostream_eusart:vcom
#   new.sh --list [часть имени]                      список примеров SDK
# ПИШЕТ новую папку проекта; рядом с ней (на уровень выше) — .gitignore и .gitattributes, если их там нет.
# Сам добавляет компонент bootloader_interface: программа ляжет после загрузчика, а не поверх него (кроме bootloader-*).
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/env.sh"
sdk=$(where simplicity-sdk) || { echo "не установлен Simplicity SDK"; exit 1; }
if [ "$1" = "--list" ]; then
  find "$sdk" -name "*.slcp" -not -path "*/workspaces/*" | sed 's|.*/||; s|\.slcp$||' | { grep -i -- "${2:-}" || true; } | sort -u
  exit
fi
[ $# -ge 3 ] || { sed -n '2,8p' "$0"; exit 1; }
example=$1 part=$2 dest=$3
shift 3
slcp=$(find "$sdk" -name "$example.slcp" -not -path "*/workspaces/*" | head -1)
[ -n "$slcp" ] || { echo "в SDK нет примера $example (список: new.sh --list)"; exit 1; }
[ -n "$(find "$sdk" -iname "$part.slcc" | head -1)" ] || { echo "в SDK нет чипа $part (пишется полный номер, как в каталоге студии)"; exit 1; }
[ ! -e "$dest" ] || { echo "папка $dest уже есть"; exit 1; }
mkdir -p "$(dirname "$dest")"
root=$(cygpath -m "$(cd "$(dirname "$dest")" && pwd)")
dest="$root/$(basename "$dest")"

# При создании (-np) компоненты из --with записываются в .slcp; при обычной генерации --with действует на один запуск.
with=$part
[[ "$example" == bootloader-* ]] || with+=",bootloader_interface"
for c in "$@"; do with+=",$c"; done
log=$(mktemp)
if ! bash "$here/slc.sh" generate "$slcp" -np -d "$dest" -tlcn gcc -o vscode,cmake -cpproj --with "$with" > "$log" 2>&1 || [ ! -d "$dest/config" ]; then
  # Длинный список уже подобранных компонентов не нужен — печатаем, чего не хватает.
  if grep -q "^Components acceptable" "$log"; then sed -n '/^Components acceptable/,$p' "$log"; else grep -vE "^Found valid|^WARNING: Version|WebSocket" "$log" || true; fi
  echo "проект НЕ создан"
  exit 1
fi
for f in gitignore gitattributes; do [ -e "$root/.$f" ] || cp "$here/templates/$f" "$root/.$f"; done
echo "создан проект: $dest"
echo "не настроено (выводы и периферия — в config/ или в Pin Tool студии):"
grep -rnE "^ *#warning" "$dest/config" | sed "s|$dest/||" || echo "  ничего"
