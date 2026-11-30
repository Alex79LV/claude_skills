#!/usr/bin/env bash
# Автоотправка личных навыков Claude на GitHub.
# Запускается хуками Stop (конец каждого ответа) и SessionEnd из ~/.claude/settings.json.
# Что делает: если в ~/.claude/skills есть новые или изменённые файлы — проверяет их на секреты,
# делает коммит и push в https://github.com/Alex79LV/claude_skills (ветка main).
# ПИШЕТ: git-коммит в ~/.claude/skills и ветку main на GitHub. Больше ничего не трогает.
# Ошибки: при найденном секрете, неудачном pull или push ничего не удаляет и выводит JSON
# {"systemMessage": ...} — его показывает Claude Code; изменения остаются в папке до следующего запуска.

# SKILLS_DIR — только для проверки скрипта на тестовой копии; обычно не задаётся
DIR="${SKILLS_DIR:-$HOME/.claude/skills}"
msg() { printf '{"systemMessage":"%s"}\n' "$1"; }

# Не git-копия — нечего синхронизировать
git -C "$DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 || exit 0

# Нет ни изменений, ни неотправленных коммитов (после прошлого неудачного push) — быстрый выход,
# так хук почти ничего не стоит в конце каждого ответа
DIRTY=$(git -C "$DIR" status --porcelain)
AHEAD=$(git -C "$DIR" rev-list --count '@{u}..HEAD' 2>/dev/null || echo 0)
[ -z "$DIRTY" ] && [ "$AHEAD" = "0" ] && exit 0

# Одновременный запуск из двух сессий: второй выходит, первый отправит всё
LOCK="$DIR/.git/skills-sync.lock"
mkdir "$LOCK" 2>/dev/null || exit 0
trap 'rmdir "$LOCK" 2>/dev/null' EXIT

if [ -n "$DIRTY" ]; then
git -C "$DIR" add -A 2>/dev/null

# Репозиторий публичный: грубая проверка добавленных строк на токены, ключи и пароли.
# Найдено — коммит не делаем, файлы оставляем в индексе, просим человека посмотреть.
if git -C "$DIR" diff --cached -U0 2>/dev/null | grep '^+' | grep -v '^+++' |
   grep -Eiq 'gh[pousr]_[A-Za-z0-9]{20,}|github_pat_|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|(password|passwd|пароль)[[:space:]]*[:=][[:space:]]*[^[:space:]]{4,}|@gmail\.com'; then
  msg "Навыки НЕ отправлены на GitHub: в изменениях похоже на пароль, токен или email. Проверьте ~/.claude/skills (git diff --cached)."
  exit 0
fi

# Какие навыки менялись — для сообщения коммита
CHANGED=$(git -C "$DIR" diff --cached --name-only 2>/dev/null | cut -d/ -f1 | sort -u | paste -sd ', ' -)
git -C "$DIR" -c core.autocrlf=false commit -q -m "Автосохранение навыков: $CHANGED" || exit 0
fi

# Сначала забрать чужие правки (с другого компьютера), потом отправить свои.
# fetch не прошёл — нет сети или входа; rebase не прошёл — настоящий конфликт правок.
if ! git -C "$DIR" fetch -q 2>/dev/null; then
  msg "Навыки: коммит сделан, но GitHub недоступен (нет сети или входа). Отправлю при следующем запуске."
  exit 0
fi
if ! git -C "$DIR" rebase -q '@{u}' >/dev/null 2>&1; then
  git -C "$DIR" rebase --abort 2>/dev/null
  msg "Навыки: коммит сделан локально, но на GitHub есть несовместимые правки того же навыка. Нужно объединить вручную."
  exit 0
fi
git -C "$DIR" push -q 2>/dev/null || msg "Навыки: коммит сделан, но push не удался (нет сети или входа в GitHub). Отправлю при следующем запуске."
exit 0
