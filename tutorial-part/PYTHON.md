# py-tutorial — особенности

Учебник Python: основной курс (`content/partNN`, задачи `pyN-*`), «Алгоритмы» (`content/algNN`, `alg-ex-N-*`), ветка AI (`content/aiNN`, `ai-ex-N-*`). Уроки пишутся под Python 3.14 (Pyodide); эталон основного курса — 3.15 и 3.14, ветки AI — 3.14 с пакетами Pyodide.

## Источники

- Основной курс: главы пяти книг `library/method/` по темам части — ради типичных ошибок новичков и идей задач; итог — таблица «что взято — где в книгах — где в части» в SOURCES.md.
- Факты — `library/docs/python-3.14/` (HTML; искать по тексту с удалёнными тегами).

## Уроки

- Задача без ввода — тест без строки `stdin:`; многострочный ввод — `\n` внутри одной строки `stdin:`.
- Пример с ошибкой — `error="ИмяОшибки"`; фрагмент — `norun`; PyTorch и torchvision — `local`, задачи `local: yes`.
- Пример с `input()` получает осмысленный `stdin` (пустой даёт `EOFError`).
- Олимпиадный ввод — `sys.stdin.read().split()`: у `sys.stdin` учебника нет `.buffer` (ввод — текстовый поток).
- Сортировка по сходству или вероятности с возможными ничьими — по ключу `(-round(x, 6), имя)`: порядок `argsort` при равных числах в Pyodide и CPython разный.
- Файлы данных — в `web/data` (любой тип; программа получает файл, если упоминает его имя), строка с автором и лицензией — в `web/data/README.md`.
- Новая часть, которой ещё нет в плане `course.json`, — `register_part.py … --track <id раздела>`: сначала добавит пустую часть в конец раздела.

## Команды

- Регистрация: `python ~/.claude/skills/tutorial-part/scripts/register_part.py "Часть 4. Строки" part04 "Описание."` из корня py-tutorial.
- Заполнение: `python build.py --fill --only part04`.
- Сверка с текстом: `python ~/.claude/skills/tutorial-part/scripts/show_examples.py part04` — вывод всех примеров части.
- Полная проверка: `python build.py --check`.
- **До полной проверки** прогнать примеры нового урока в браузере: на странице урока `await Engine.run({code: b.code}, 'pyodide')` для `COURSE_DATA.lessons['id'].blocks` с `type === 'code' && run` → `{stdout, stderr}` и время. Расхождение, найденное после `--check`, стоит второй полной проверки. Неустойчивые расчёты (калибровка по одному снимку, `argmax` при ничьей) — `approx` или другие данные.
- Сервер `py-tutorial` (порт 8770); `/tests/index.html` (или `?only=…`; `?only=ai-rnn` берёт и `ai-rnn-bptt` — совпадение по началу id). Итог ждать порциями по 40 с: `window.TEST_DONE` и текст `#summary`. Несколько уроков сразу — скрытые рамки на странице сайта (`javascript_tool`):

```js
window.__R = {};
for (const id of ['id-1', 'id-2']) {
  const f = document.createElement('iframe'); f.style.display = 'none';
  f.src = '/tests/index.html?only=' + id; document.body.appendChild(f); window.__R[id] = f;
}
// через 40 с:
Object.entries(window.__R).map(([id, f]) => id + ': ' + (f.contentWindow.TEST_DONE ? 'done ' : 'running ') +
  f.contentWindow.document.querySelector('#summary').textContent.trim().slice(0, 45)).join('\n')
```

## Справочник (`#/ref`)

- Статьи — `content/ref/NN-*.md`, формат — в начале `build.py`; вывод примеров — `python build.py --check --only ref/`, в браузере — `/tests/index.html?only=ref-`.
- Ветка Linux: команды в блоках `console`, вывод записывает `python tools/linux_check.py --fill` (WSL, Ubuntu, без root) и сверяет запуск без ключа.
- Утверждения «функция молчит / падает / считает так» — проверить запуском до записи: книга описывает другую версию.

## Карты

`web/js/maps-data.js`: id уроков в `lessons` блок-схем `#/flow` и понятий `#/deps`.

## Память

`project-py-tutorial.md` в памяти `C--projects--projects-claude-CLANG`.
