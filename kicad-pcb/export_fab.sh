#!/bin/sh
# Выгрузка для производства из разведённой платы (Git Bash). ПИШЕТ <папка платы>/fab/, старую fab удаляет.
#   sh export_fab.sh <плата_routed.kicad_pcb>
# Gerber всех слоёв, сверловка (отдельно металлизированные и нет) с картой, координаты для монтажа, zip для заказа,
# картинки слоёв и 3D-рендер (рендер может не выйти без 3D-моделей — тогда пропускается).
set -e
B=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
K=""
for d in "/c/Program Files/KiCad" "$LOCALAPPDATA/Programs/KiCad"; do
  for c in "$d"/*/bin/kicad-cli.exe; do [ -x "$c" ] && K="$c"; done
done
[ -n "$K" ] || { echo "kicad-cli не найден"; exit 1; }
cd "$(dirname "$B")"
rm -rf fab && mkdir -p fab/gerber
"$K" pcb export gerbers -o fab/gerber --layers F.Cu,B.Cu,F.SilkS,B.SilkS,F.Mask,B.Mask,F.Paste,B.Paste,Edge.Cuts "$B"
"$K" pcb export drill -o fab/gerber/ --format excellon --excellon-separate-th --generate-map --map-format gerberx2 "$B"
"$K" pcb export pos -o fab/positions.csv --format csv --units mm --side both "$B"
(cd fab/gerber && python -c "import shutil; shutil.make_archive('../gerber', 'zip', '.')")
"$K" pcb export svg -o fab/top.svg --layers F.Cu,F.SilkS,Edge.Cuts --mode-single --fit-page-to-board --exclude-drawing-sheet "$B"
"$K" pcb export svg -o fab/bottom.svg --layers B.Cu,Edge.Cuts --mode-single --fit-page-to-board --exclude-drawing-sheet "$B"
"$K" pcb render -o fab/render_top.png --side top --width 2400 --height 1800 --quality high "$B" || echo "3D-рендер пропущен"
ls -l fab
