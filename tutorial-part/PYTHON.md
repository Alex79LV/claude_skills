# py-tutorial — особенности

Учебник Python: основной курс (`content/partNN`, задачи `pyN-*`), «Алгоритмы» (`content/algNN`, `alg-ex-N-*`), ветка AI (`content/aiNN`, `ai-ex-N-*`). Уроки пишутся под Python 3.14 (Pyodide); эталон основного курса — 3.15 и 3.14, ветки AI — 3.14 с пакетами Pyodide.

## Источники

- Основной курс: главы пяти книг `library/method/` по темам части — ради типичных ошибок новичков и идей задач; итог — таблица «что взято — где в книгах — где в части» в SOURCES.md.
- Факты — `library/docs/python-3.14/` (HTML; искать по тексту с удалёнными тегами).

## Уроки

- Задача без ввода — тест без строки `stdin:`; многострочный ввод — `\n` внутри одной строки `stdin:`.
- Пример с ошибкой — `error="ИмяОшибки"`; фрагмент — `norun`; PyTorch и torchvision — `local`, задачи `local: yes`.
- Пример с `input()` получает осмысленный `stdin` (пустой даёт `EOFError`).

## Команды

- Регистрация: `python ~/.claude/skills/tutorial-part/scripts/register_part.py "Часть 4. Строки" part04 "Описание."` из корня py-tutorial.
- Заполнение: `python build.py --fill --only part04`.
- Сверка с текстом: `python ~/.claude/skills/tutorial-part/scripts/show_examples.py part04` — вывод всех примеров части.
- Полная проверка: `python build.py --check`.
- Сервер `py-tutorial` (порт 8770); `/tests/index.html` (или `?only=…`). Итог ждать порциями по 40 с: `window.TEST_DONE` и текст `#summary`.

## Карты

`web/js/maps-data.js`: id уроков в `lessons` блок-схем `#/flow` и понятий `#/deps`.

## Память

`project-py-tutorial.md` в памяти `C--projects--projects-claude-CLANG`.
