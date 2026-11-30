# claude_skills

my set of skills for claude

Навыки (skills) для Claude Code. Папка репозитория — это `%USERPROFILE%\.claude\skills`: каждый подкаталог — один навык
с файлом `SKILL.md`.

## Установка на новом компьютере

```powershell
git clone https://github.com/Alex79LV/claude_skills.git "$env:USERPROFILE\.claude\skills"
```

Обновить: `git pull` в этой папке. После правки навыка — `git commit` и `git push`.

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
