# Окружение для листингов трека Tools учебника Си (подключать: source tools_env.sh).
#
# Добавляет в PATH настоящие инструменты учебника:
#   gcc 6.3, mingw32-make 3.82, gdb 7.6, ar, nm, objcopy — из CLANG\C\MinGW\bin;
#   cmake, ctest, cpack 4.4 — из pip Python 3.15 (site-packages\cmake\data\bin).
# Определяет:
#   WORK  — папка опытов (scratchpad текущей сессии, переменная окружения CLAUDE_SCRATCH или первый аргумент);
#   short — фильтр: заменяет путь папки опытов на C:/work в выводе (в уроке сказать, что пути сокращены).
# Пример:
#   source tools_env.sh "$SCRATCH/c_cmake"; cd "$WORK/stack"; cmake --build build 2>&1 | short

export PATH="/c/projects/_projects_claude/CLANG/C/MinGW/bin:$PATH"
CMAKE_BIN="$(py -3.15 -c 'import cmake, os; print(os.path.join(os.path.dirname(cmake.__file__), "data", "bin"))' 2>/dev/null)"
if [ -n "$CMAKE_BIN" ]; then
    export PATH="$PATH:$(cygpath -u "$CMAKE_BIN" 2>/dev/null || echo "$CMAKE_BIN")"
fi

WORK="${1:-${CLAUDE_SCRATCH:-$PWD}}"
WORK_WIN="$(cygpath -m "$WORK" 2>/dev/null || echo "$WORK")"     # C:/… — так пути печатают cmake и gcc
WORK_BACK="$(cygpath -w "$WORK" 2>/dev/null || echo "$WORK")"    # C:\… — так их печатает cmd

short() {
    sed -e "s#${WORK_WIN}#C:/work#g" -e "s#$(printf '%s' "$WORK_BACK" | sed 's#\\#\\\\#g')#C:\\\\work#g"
}
