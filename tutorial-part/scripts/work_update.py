"""Доска WORK.md учебника: закончить строку «Сейчас в работе» и (по желанию) занять следующую работу.

Запуск из корня py-tutorial или c-tutorial (WORK.md берётся из текущей папки):
    python ~/.claude/skills/tutorial-part/scripts/work_update.py "<что сделано>" "<коммит>" "<новая строка или ->" [--session имя]

  * «что сделано» уходит первой строкой таблицы «Сделано» с сегодняшней датой и коммитом; "-" — не записывать;
  * новая строка — целиком строка таблицы «| дата | сессия | задача | файлы и id |»; "-" — «в работе» пусто;
  * --session — имя сессии в строке «Сделано» (по умолчанию «первая», как в доске).
Скрипт печатает заменённую строку «в работе» — проверьте, что закрыта своя работа, а не чужая.
Концы строк файла сохраняются. В доске должна быть ровно одна строка «в работе».
"""
import datetime
import sys
from pathlib import Path


def main():
    args = sys.argv[1:]
    session = "первая"
    if "--session" in args:
        i = args.index("--session")
        session = args[i + 1]
        del args[i:i + 2]
    done_text, commit, new_row = args
    p = Path.cwd() / "WORK.md"
    raw = p.read_bytes().decode("utf-8")
    crlf = "\r\n" in raw
    s = raw.replace("\r\n", "\n")

    head = "| Начато | Сессия | Задача | Занятые файлы и id |\n|---|---|---|---|\n"
    assert s.count(head) == 1, "WORK.md: table «Сейчас в работе» not found"
    start = s.index(head) + len(head)
    end = s.index("\n", start) + 1
    current = s[start:end]                           # строка «в работе», которую закрываем
    assert s[end:end + 1] != "|", "WORK.md: more than one row in progress — close rows by hand"
    row = new_row + "\n" if new_row != "-" else "| — | — | — | — |\n"
    s = s[:start] + row + s[end:]

    done_head = "| Дата | Сессия | Что | Коммит |\n|---|---|---|---|\n"
    assert s.count(done_head) == 1, "WORK.md: table «Сделано» not found"
    if done_text != "-":
        today = datetime.date.today().strftime("%d.%m.%Y")
        s = s.replace(done_head, done_head + f"| {today} | {session} | {done_text} | `{commit}` |\n")
    if crlf:
        s = s.replace("\n", "\r\n")
    p.write_bytes(s.encode("utf-8"))
    print("was:", current.strip())


if __name__ == "__main__":
    main()
