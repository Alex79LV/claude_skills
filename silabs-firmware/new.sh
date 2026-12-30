#!/bin/bash
# Создаёт проект из примера SDK под чип или модуль без платы:
#   new.sh <пример или путь к .slcp> <чип> <новая папка проекта> [компонент[:экземпляр] ...]
#     new.sh blink_baremetal MGM260PD22VNA firmware/blink
#     new.sh cli_baremetal MGM260PD22VNA firmware/cli iostream_eusart:vcom simple_led:led0
#   new.sh --list [часть имени]                      список примеров SDK
# ПИШЕТ новую папку проекта; рядом с ней (на уровень выше) — .gitignore и .gitattributes, если их там нет.
# Сам добавляет bootloader_interface (программа ляжет после загрузчика, а не поверх него; кроме bootloader-*), а примерам
# Connect — power_manager: стек требует его явно только для плат, без него не проходит компоновка.
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/env.sh"
sdk=$(where simplicity-sdk) || { echo "не установлен Simplicity SDK"; exit 1; }
if [ "$1" = "--list" ]; then
  find "$sdk" -name "*.slcp" -not -path "*/workspaces/*" | sed 's|.*/||; s|\.slcp$||' | { grep -i -- "${2:-}" || true; } | sort -u
  exit
fi
[ $# -ge 3 ] || { sed -n '2,9p' "$0"; exit 1; }
example=$1 part=$2 dest=$3
shift 3
if [ -f "$example" ]; then
  slcp=$(cygpath -m "$example")
else
  # Варианты для серии 3 и копии внутри solution отбрасываем: навык — про серию 2.
  slcp=$(find "$sdk" -name "$example.slcp" -not -path "*/workspaces/*" -not -path "*/series3/*")
  [ -n "$slcp" ] || { echo "в SDK нет примера $example (список: new.sh --list)"; exit 1; }
  if [ "$(wc -l <<< "$slcp")" -gt 1 ]; then
    echo "примеров $example несколько — передайте полный путь к нужному:"; echo "$slcp"; exit 1
  fi
fi
name=$(basename "$slcp" .slcp)
[ -n "$(find "$sdk" -iname "$part.slcc" | head -1)" ] || { echo "в SDK нет чипа $part (пишется полный номер, как в каталоге студии)"; exit 1; }
[ ! -e "$dest" ] || { echo "папка $dest уже есть"; exit 1; }
mkdir -p "$(dirname "$dest")"
root=$(cygpath -m "$(cd "$(dirname "$dest")" && pwd)")
dest="$root/$(basename "$dest")"

# При создании (-np) компоненты из --with записываются в .slcp; при обычной генерации --with действует на один запуск.
with=$part
[[ "$name" == bootloader-* ]] || with+=",bootloader_interface"
if grep -q "id: connect_app_framework_common" "$slcp"; then with+=",power_manager"; fi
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
echo "не настроено (задать в config/ или в Pin Tool студии):"
grep -rnE "^ *#warning" "$dest/config" | sed "s|$dest/||" || echo "  ничего"
echo "сверить со схемой — молчаливые умолчания:"
grep -rhE "^ *#define +(SL_CLOCK_MANAGER_(HFXO_FREQ|LFXO_EN|DEFAULT_LF_CLOCK_SOURCE)|[A-Z0-9_]+_FLOW_CONTROL_TYPE) " "$dest/config" | sed 's/^ *#define */  /' || true
