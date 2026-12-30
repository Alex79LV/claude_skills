#!/bin/bash
# Генератор проектов Silicon Labs (SLC) из командной строки Git Bash:  slc.sh --help
# Если установлен пакет slc-cli — запускает его. Иначе берёт тот же генератор, встроенный в Simplicity Studio 6: приложение
# slcdaemon без режима службы работает как обычная командная строка (в руководстве не описано, проверено на студии 6.2.4).
# Студию не меняет: своя папка настроек — %LOCALAPPDATA%\slc_cli\<версия студии>, в ней же запись о доверии к SDK.
set -e
source "$(dirname "$0")/env.sh"
sdk=$(where simplicity-sdk) || { echo "не установлен Simplicity SDK (slt install simplicity-sdk)"; exit 1; }

# SDK подставляется сам для команд, где он нужен; если задан -s или --sdk…, остаётся указанный.
args=("$@")
case "$1" in
  generate|validate|upgrade|modify|describe|graph|where)
    [[ " $* " == *" -s "* || " $* " == *" --sdk"* || " $* " == *" --help "* ]] || args+=(-s "$sdk") ;;
esac

if cli=$(where slc-cli); then
  exe=$(find "$cli" -maxdepth 3 \( -iname "slc.exe" -o -iname "slc.bat" \) | head -1)
  [ -n "$exe" ] && exec "$exe" "${args[@]}"
fi

base=$(ls -d "$unix_home"/.silabs/slt/installs/archive/v6-base-*/SimplicityStudio-6/sts_back_end 2>/dev/null | sort -V | tail -1)
[ -n "$base" ] || { echo "нет ни slc-cli, ни Simplicity Studio 6 (slt install slc-cli)"; exit 1; }
java=$(ls "$base"/plugins/org.eclipse.justj.openjdk.*/jre/bin/java.exe | tail -1)
launcher=$(ls "$base"/plugins/org.eclipse.equinox.launcher_*.jar | tail -1)
work="$(cygpath -m "$LOCALAPPDATA")/slc_cli/$(basename "$(dirname "$(dirname "$base")")")"
if [ ! -f "$work/configuration/config.ini" ]; then
  mkdir -p "$work/configuration" "$work/workspace"
  cp "$base/configuration/config.ini" "$base/configuration/sites.properties" "$work/configuration/"
  cp -r "$base/configuration/org.eclipse.equinox.simpleconfigurator" "$base/configuration/studio" "$work/configuration/"
fi

# stderr не скрывать: причины отказа генератора («Untrusted SDK», «did not succeed») он пишет туда, а не в stdout.
exec "$java" -Xmx2g -Djava.net.preferIPv4Stack=true -Dstudio.disableRepoManagement=true \
  -Dosgi.framework.extensions=com.silabs.ss.spi.classloaderhook --add-opens=java.prefs/java.util.prefs=ALL-UNNAMED \
  -jar "$launcher" -nosplash -install "file:/$base" -configuration "$work/configuration" -data "$work/workspace" \
  -application com.silabs.uc.cli.product.slcdaemon "${args[@]}"
