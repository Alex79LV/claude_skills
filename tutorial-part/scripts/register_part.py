"""Вписывает уроки части в content/course.json py-tutorial — по ПОЛНОМУ названию части.

Запуск из корня py-tutorial (корень берётся из текущей папки):
    python ~/.claude/skills/tutorial-part/scripts/register_part.py "Часть 4. Строки" part04 "Описание части."
    python ~/.claude/skills/tutorial-part/scripts/register_part.py "Часть 17. …" ai17 "Описание." --track ai

Уроки берутся из content/<папка>/*.md по алфавиту. Часть ищется по строке
'"title": "<название>' (начало названия до кавычки), поэтому «Часть 11» основного курса и ветки AI
не путаются, если передать название целиком. Если у части уже есть уроки — скрипт останавливается.

--track <id> — если части с таким названием ещё нет, она сначала добавляется последней в раздел
с этим "id" (одной строкой с пустым списком уроков, как заготовки частей в плане), потом заполняется.
Без --track отсутствующая часть — ошибка: название, скорее всего, написано с опечаткой.
"""
import json
import sys
from pathlib import Path

ROOT = Path.cwd()                                   # корень py-tutorial — текущая папка (навык лежит вне репозитория)
assert (ROOT / "content" / "course.json").exists(), "run from the py-tutorial root"


def closing_bracket(s, open_pos):
    """Индекс «]», закрывающей «[» в позиции open_pos; скобки внутри строк JSON пропускаются."""
    depth, i, in_str = 0, open_pos, False
    while i < len(s):
        ch = s[i]
        if in_str:
            if ch == "\\":
                i += 1                              # экранированный символ внутри строки
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("unbalanced brackets in course.json")


def add_part(s, track, title, description):
    """Добавляет пустую часть последней в раздел track; возвращает новый текст файла."""
    key = f'"id": "{track}"'
    assert s.count(key) == 1, f"track id must occur exactly once: {track}"
    parts_open = s.index('"parts": [', s.index(key)) + len('"parts": ')
    close = closing_bracket(s, parts_open)
    body_end = len(s[:close].rstrip())              # конец последней части раздела (без пробелов перед «]»)
    line = (f',\n        {{ "title": "{title}", "description": {json.dumps(description, ensure_ascii=False)}, '
            f'"lessons": [] }}')
    return s[:body_end] + line + s[body_end:]


def main():
    args = sys.argv[1:]
    track = None
    if "--track" in args:
        i = args.index("--track")
        track = args[i + 1]
        del args[i:i + 2]
    title, folder, description = args
    path = ROOT / "content" / "course.json"
    s = path.read_text(encoding="utf-8")
    key = f'{{ "title": "{title}'
    if s.count(key) == 0 and track:
        s = add_part(s, track, title, description)
        json.loads(s)
        print("added an empty part to track", track)
    assert s.count(key) == 1, f"part title must occur exactly once, found {s.count(key)}: {title}"
    start = s.index(key)
    # Часть записана одной строкой «{ "title": …, "lessons": [] }». Конец объекта — первая «}» после
    # пустого списка уроков; запятую после неё (её нет у последней части раздела) не трогаем.
    empty = s.find('"lessons": []', start)
    line_end = s.find("\n", start)
    assert empty != -1 and (line_end == -1 or empty < line_end), \
        "the part must be one line with an empty lesson list: " + s[start:line_end]
    end = s.index("}", empty) + 1
    old = s[start:end]
    full_title = old.split('"title": "')[1].split('"')[0]
    names = sorted(p.name for p in (ROOT / "content" / folder).glob("*.md"))
    lessons = ",\n".join(f'            "{folder}/{n}"' for n in names)
    new = (f'{{\n          "title": "{full_title}",\n'
           f'          "description": {json.dumps(description, ensure_ascii=False)},\n'
           f'          "lessons": [\n{lessons}\n          ]\n        }}')
    s = s[:start] + new + s[end:]
    json.loads(s)                                   # файл остаётся корректным JSON
    path.write_text(s, encoding="utf-8", newline="\n")
    print("registered", len(names), "lessons in", full_title)


if __name__ == "__main__":
    main()
