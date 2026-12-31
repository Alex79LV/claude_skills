#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Хуки-сторожа Claude Code: правила, которые раньше держались только на тексте CLAUDE.md, выполняет код.

Вызов из ~/.claude/settings.json (данные хука приходят JSON-ом в stdin):
    python guard-hooks.py after      — PostToolUse, инструменты Write и Edit:
        .ps1 с кириллицей без BOM — ПИШЕТ: добавляет в начало файла BOM UTF-8 (иначе Windows PowerShell 5.1
        читает файл в кодировке ANSI и падает с «Unexpected token»); остальные байты не меняет;
        .py — только ЧИТАЕТ: проверяет синтаксис без запуска и сообщает агенту строку ошибки.
    python guard-hooks.py before D   — PreToolUse, инструменты Bash и PowerShell:
        команда удаления, в которой назван диск D: (или текущая папка на нём), — запрос подтверждения у
        пользователя. Ничего не удаляет и не меняет. Дисков можно назвать несколько: before D E.

Чего сторож диска НЕ видит: удаление внутри запускаемого скрипта, путь в переменной, перезапись и перенос
файлов. Это страховка от прямой команды, правило в CLAUDE.md остаётся в силе.

Сбой самого сторожа работу не останавливает (код выхода 0), но виден: пользователю выводится systemMessage.
"""
import json
import os
import re
import sys

BOM = b"\xef\xbb\xbf"

# Начало команды: начало строки, разделитель, скобка, кавычка (powershell -c "...") или обёртка (xargs, sudo, -exec).
# Без этого условия сторож срабатывал бы на само слово rm в поиске: grep rm D:/file.
COMMAND_START = r"(?:^|[;&|({\n\"'`]|\bxargs\s(?:-\S+\s+)*|\bsudo\s|-exec(?:dir)?\s)\s*"
DELETE = re.compile(
    COMMAND_START + r"(?:rm|rmdir|unlink|del|erase|rd|ri|remove-item)(?:\.exe)?(?=[\s;|)}\"']|$)"
    r"|\bfind\b[^\n;|]*\s-delete\b"
    r"|\bgit\b[^\n;|]*\sclean\b"
    r"|\brobocopy\b[^\n;|]*\s/(?:mir|purge|mov|move)\b"
    r"|\brsync\b[^\n;|]*\s--delete"
    r"|\bshutil\.rmtree\b|\bos\.(?:remove|unlink|rmdir|removedirs)\b|\.unlink\(|\.rmdir\("
    r"|\[(?:system\.)?io\.(?:file|directory)\]::delete",
    re.IGNORECASE,
)


def context(event, text):
    """Ответ хука с текстом для агента. event — имя события хука. ПИШЕТ JSON в stdout."""
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}},
                     ensure_ascii=False))


def add_bom(path):
    """Добавляет BOM в .ps1 с не-ASCII текстом. ЧИТАЕТ и ПИШЕТ файл path. Возвращает True, если файл изменён.

    Файл с любым BOM (UTF-8, UTF-16) и чистая латиница не трогаются. Файл не в UTF-8 (например, cp1251)
    тоже: с BOM он стал бы нечитаемым.
    """
    with open(path, "rb") as f:
        data = f.read()
    if data.startswith((BOM, b"\xff\xfe", b"\xfe\xff")) or data.isascii():
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    with open(path, "wb") as f:
        f.write(BOM + data)
    return True


def python_error(path):
    """Синтаксис .py без запуска кода. ЧИТАЕТ файл. Возвращает «строка N: причина» или None, если ошибок нет.

    Проверяет тот Python, которым запущен хук: код для более старой версии может дать ложную тревогу.
    """
    import warnings
    with open(path, "rb") as f:
        data = f.read()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(data, path, "exec", dont_inherit=True)
    except SyntaxError as e:
        return f"строка {e.lineno}: {e.msg}"
    except ValueError as e:      # нулевые байты и подобное
        return str(e)
    return None


def after(event):
    """PostToolUse: проверить только что записанный файл. event — данные хука."""
    path = (event.get("tool_input") or {}).get("file_path") or ""
    if not os.path.isfile(path):
        return
    ext = os.path.splitext(path)[1].lower()
    if ext == ".ps1" and add_bom(path):
        context("PostToolUse", f"Хук добавил BOM UTF-8 в {path}: в файле кириллица, PowerShell 5.1 без BOM её не читает. "
                               "Перед следующей правкой прочитай файл заново.")
    elif ext == ".py":
        err = python_error(path)
        if err:
            context("PostToolUse", f"Хук: синтаксическая ошибка в {path}, {err} "
                                   f"(Python {sys.version_info.major}.{sys.version_info.minor}). Исправь до запуска.")


def deletes_on(command, cwd, drives):
    """Буква диска из drives, на котором команда может что-то удалить, или None. Только разбор текста.

    Диск ищется во всей команде, а не рядом с rm: в «cd /d/x && rm -rf y» они стоят в разных частях.
    """
    if not DELETE.search(command):
        return None
    for d in drives:
        named = re.search(rf"(?<![A-Za-z0-9]){d}:|(?<![\w./:-])/(?:mnt/)?{d}(?:/|(?=[\s\"';&|)]|$))",
                          command, re.IGNORECASE)
        here = re.match(rf"{d}:|/{d}(?:/|$)", cwd or "", re.IGNORECASE)
        if named or here:
            return d.upper()
    return None


def before(event, drives):
    """PreToolUse: удаление на диске без Корзины — спросить пользователя. ПИШЕТ решение ask в stdout."""
    command = (event.get("tool_input") or {}).get("command") or ""
    d = deletes_on(command, event.get("cwd"), drives)
    if d:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": f"Похоже на удаление на диске {d}: — там нет Корзины, вернуть файлы нельзя. "
                                        "Сделана ли копия на C:?",
        }}, ensure_ascii=False))


def main():
    """Точка входа: режим — первый аргумент, диски для before — остальные."""
    try:
        event = json.load(sys.stdin)
        if sys.argv[1] == "after":
            after(event)
        else:
            before(event, sys.argv[2:])
    except Exception as e:       # сторож не должен ломать работу, но молчать о своём сбое тоже не должен
        print(json.dumps({"systemMessage": f"Хук-сторож guard-hooks.py не сработал: {e!r}"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
