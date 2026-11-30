# claude_skills

my set of skills for claude

Навыки (skills) для Claude Code. Папка репозитория — это `%USERPROFILE%\.claude\skills`: каждый подкаталог — один навык
с файлом `SKILL.md`.

## Установка на новом компьютере

Нужен [Git for Windows](https://git-scm.com). Одна команда в PowerShell клонирует навыки в `%USERPROFILE%\.claude\skills`,
включает синхронизацию с GitHub и дописывает правило в `%USERPROFILE%\.claude\CLAUDE.md`:

```powershell
git clone https://github.com/Alex79LV/claude_skills.git "$env:USERPROFILE\.claude\skills"; powershell -ExecutionPolicy Bypass -File "$env:USERPROFILE\.claude\skills\_setup\install.ps1"
```

Повторный запуск ничего не дублирует. Чтобы только пользоваться навыками без синхронизации, хватит `git clone`.

### Синхронизация (папка `_setup`)

| Файл | Что делает |
|---|---|
| `install.ps1` | клон (если его нет), три хука в `settings.json` (с резервной копией), правило в `CLAUDE.md` |
| `skills-sync.sh` | вызывается хуками Stop и SessionEnd: проверяет изменения на токены и пароли, коммитит, делает push |
| `claude-md-rule.md` | текст правила для `CLAUDE.md` |

При старте сессии хук SessionStart делает `git pull`. После каждого ответа и при закрытии сессии новые и изменённые навыки
сами уходят на GitHub. Отправлять может только владелец репозитория. У остальных push не пройдёт, и хук об этом сообщит.

## Как пользоваться

Claude Code сам подхватывает навыки из `~/.claude/skills` и вызывает подходящий, когда задача совпадает с его описанием
(поле `description` в `SKILL.md`). Можно вызвать и явно: `/firmware-review`, `/datasheet-extract` и т. д.
Нужен только один навык — скопируйте его папку целиком в `~/.claude/skills` (для одного проекта — в `.claude/skills`
внутри проекта). Навыки написаны на русском и рассчитаны на работу со встраиваемыми системами, приводами и станками.

## Как предложить правку

Нашли ошибку или есть идея — откройте [issue](https://github.com/Alex79LV/claude_skills/issues) или пришлите pull request.
В правке опишите, на какой задаче навык ошибся и что должно было получиться. Правило для текста навыков — в `writing-for-agents`.

## Навыки

| Навык | Для чего |
|---|---|
| `datasheet-extract` | данные из даташита (PDF) в проверяемый конспект со ссылкой на страницу у каждого числа |
| `firmware-review` | ревью прошивки микроконтроллера: прерывания, volatile, таймеры, память, периферия, watchdog |
| `safety-review` | поведение станка или привода при сбоях: питание, сброс, обрыв связи, аварийный останов |
| `schematic-review` | ревью схемы и платы KiCad: ERC/DRC, питание, обвязка, номиналы против даташитов |
| `diagnosing-bugs` | порядок поиска сложных ошибок и регрессий производительности |
| `domain-modeling` | словарь терминов GLOSSARY.md и записи архитектурных решений (ADR) |
| `grilling` | подробный допрос о плане или решении до полного общего понимания |
| `retro` | ретроспектива рабочей сессии: что улучшить в окружении агента |
| `tdd` | разработка через тесты, «красный — зелёный — рефакторинг» |
| `wait-what` | объяснить последнее сообщение заново, проще и с примером |
| `wizard` | пошаговый мастер на PowerShell для действий, которые может сделать только человек |
| `writing-for-agents` | как писать SKILL.md, CLAUDE.md и AGENTS.md |

## Лицензии

Репозиторий — GPL-3.0 (файл `LICENSE`). Навыки `diagnosing-bugs`, `domain-modeling`, `grilling`, `retro`, `tdd`,
`wait-what`, `wizard`, `writing-for-agents` основаны на навыках Matt Pocock и распространяются по лицензии MIT —
её текст лежит в `LICENSE` внутри каждой из этих папок.
