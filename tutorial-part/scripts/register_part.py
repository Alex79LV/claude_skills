"""Вписывает уроки части в content/course.json py-tutorial — по ПОЛНОМУ названию части.

Запуск из корня py-tutorial (корень берётся из текущей папки):
    python ~/.claude/skills/tutorial-part/scripts/register_part.py "Часть 4. Строки" part04 "Описание части."

Уроки берутся из content/<папка>/*.md по алфавиту. Часть ищется по строке
'"title": "<название>' (начало названия до кавычки), поэтому «Часть 11» основного курса и ветки AI
не путаются, если передать название целиком. Если у части уже есть уроки — скрипт останавливается.
"""
import json
import sys
from pathlib import Path

ROOT = Path.cwd()                                   # корень py-tutorial — текущая папка (навык лежит вне репозитория)
assert (ROOT / "content" / "course.json").exists(), "run from the py-tutorial root"


def main():
    title, folder, description = sys.argv[1], sys.argv[2], sys.argv[3]
    path = ROOT / "content" / "course.json"
    s = path.read_text(encoding="utf-8")
    key = f'{{ "title": "{title}'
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
