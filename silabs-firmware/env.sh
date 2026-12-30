# Общие пути инструментов Silicon Labs; подключается из slc.sh, new.sh, build.sh (`source env.sh`). Ничего не запускает и не ставит.
# Даёт: slt — путь к slt.exe; where <пакет> — папка установленного пакета (пусто и код 1, если пакета нет).
unix_home=$(cygpath -m "$USERPROFILE")
slt="$unix_home/AppData/Local/Programs/SimplicityInstaller/resources/slt.exe"
[ -f "$slt" ] || { echo "нет slt.exe: не установлен Simplicity Installer ($slt)" >&2; exit 1; }
where() {
  local p
  p=$("$slt" where "$1" 2>/dev/null | tr -d '\r' | tail -1)
  case "$p" in [A-Za-z]:*) cygpath -m "$p" ;; *) return 1 ;; esac
}
