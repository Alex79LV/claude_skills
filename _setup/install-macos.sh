#!/usr/bin/env bash
# Установка навыков и панели «Навыки» на macOS.
# Ставит только навыки из _setup/macos-skills.txt: остальные остаются в git, но не появляются в папке
# (git sparse-checkout), поэтому Claude Code их не видит, а репозиторий остаётся целым.
# ПИШЕТ: ~/.claude/skills (клон) и плагин skills-panel@local-skills через claude plugin.
# НЕ трогает CLAUDE.md и хуки: правила и хуки из install.ps1 рассчитаны на Windows.
# Повторный запуск безопасен: обновляет клон и набор навыков по списку.
#
# Запуск на новом Mac:
#   curl -fsSL https://raw.githubusercontent.com/Alex79LV/claude_skills/macos/_setup/install-macos.sh | bash
# Повторно:
#   bash ~/.claude/skills/_setup/install-macos.sh
set -euo pipefail

REPO="https://github.com/Alex79LV/claude_skills.git"
BRANCH="macos"   # всё для Mac живёт в этой ветке; main — для Windows
DIR="${SKILLS_DIR:-$HOME/.claude/skills}"   # SKILLS_DIR — только для проверки скрипта на другой папке

[ "$(uname -s)" = "Darwin" ] || { echo "Скрипт только для macOS. Для Windows — _setup/install.ps1"; exit 1; }

# 1. Клон. Обычную непустую папку не трогаем: в ней могут быть свои навыки пользователя.
if [ -d "$DIR/.git" ]; then
  # Раньше мог стоять клон другой ветки: переходим на macos и подтягиваем её
  git -C "$DIR" fetch -q origin "$BRANCH:refs/remotes/origin/$BRANCH"
  git -C "$DIR" switch -q "$BRANCH" 2>/dev/null || git -C "$DIR" switch -q -c "$BRANCH" --track "origin/$BRANCH"
  git -C "$DIR" merge -q --ff-only "origin/$BRANCH"
elif [ -d "$DIR" ] && [ -n "$(ls -A "$DIR")" ]; then
  echo "Папка $DIR уже есть и не является клоном. Переименуйте её и запустите снова."; exit 1
else
  git clone -q --no-checkout -b "$BRANCH" "$REPO" "$DIR"
fi

# 2. Набор навыков. Список читается из git, а не с диска: при первом запуске файлов ещё нет.
names=()
while read -r name; do names+=("$name"); done < <(git -C "$DIR" show HEAD:_setup/macos-skills.txt | sed 's/#.*//' | awk 'NF {print $1}')
for name in "${names[@]}"; do
  git -C "$DIR" cat-file -e "HEAD:$name/SKILL.md" 2>/dev/null || { echo "В репозитории нет навыка $name"; exit 1; }
done
git -C "$DIR" sparse-checkout set --cone _setup "${names[@]}"
git -C "$DIR" checkout -q
echo "Навыков для macOS: ${#names[@]}"

# Пакеты Python не ставим сами, только подсказываем: какой python3 использовать, решает пользователь
python3 -c 'import sympy, pymupdf' 2>/dev/null ||
  echo "Для math-calc, verify-math и eplan-io-check: python3 -m pip install sympy 'pymupdf>=1.28,<2'"

# 3. Панель. В тестовом запуске (SKILLS_DIR задан) не ставим: она общая для пользователя.
[ -z "${SKILLS_DIR:-}" ] || exit 0
# claude бывает только внутри приложения, вне PATH: берём самый новый найденный файл
cli="$(command -v claude || true)"
if [ -z "$cli" ]; then
  while IFS= read -r f; do
    if [ -z "$cli" ] || [ "$f" -nt "$cli" ]; then cli="$f"; fi
  done < <(find "$HOME/Library/Application Support/Claude" -maxdepth 6 -type f -path '*claude.app/Contents/MacOS/claude' 2>/dev/null)
fi
if [ -z "$cli" ]; then
  echo "Claude Code CLI не найден: панель не поставлена, навыки работают и без неё."
elif "$cli" plugin list 2>/dev/null | grep -q 'skills-panel@local-skills'; then
  # Установленная копия сама не меняется: обновится, если в ветке поднята version панели
  "$cli" plugin marketplace update local-skills </dev/null
  "$cli" plugin update skills-panel@local-skills </dev/null
else
  "$cli" plugin install skills-panel --marketplace "$DIR/_setup/skills-panel" --scope user </dev/null
fi
echo "Готово. Навыки и панель появятся в новой сессии; закрытую панель открывает /skills-panel."
