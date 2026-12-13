#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Заметки о сессии Claude Code для следующей сессии и для продолжения после сжатия контекста.

Идея взята из хуков ECC (github.com/affaan-m/ecc, MIT): сводка прошлой сессии подкладывается в начале
новой с пометкой «только для справки», а перед сжатием контекста состояние сохраняется. Здесь своя
реализация: без языковой модели и без сети — только разбор журнала сессии (JSONL), стандартная библиотека.

Вызов из хуков (данные хука приходят JSON-ом в stdin: session_id, transcript_path, cwd, source/trigger):
    python session-notes.py save    — Stop и PreCompact: ПИШЕТ заметку этой сессии;
    python session-notes.py start   — SessionStart: ЧИТАЕТ заметку и печатает JSON с additionalContext.

Что попадает в заметку: просьбы пользователя (первые 300 знаков каждой, последние 25) и файлы,
изменённые инструментами Edit/Write. Ответы агента и вывод команд не сохраняются — только то, что
нужно, чтобы вспомнить, о чём шла работа.

Где лежат заметки: ~/.claude/session-notes/<папка проекта>/<session_id>.md. Это ВНЕ репозитория
навыков: в заметках личный текст пользователя, в публичный git они не попадают. Заметки старше
30 дней скрипт удаляет сам (это его собственные файлы).

Скрипт никогда не мешает работе: любая ошибка глушится, код выхода всегда 0.
"""
import json
import os
import re
import sys
import time

NOTES_ROOT = os.path.join(os.path.expanduser("~"), ".claude", "session-notes")
MAX_ASKS = 25            # сколько последних просьб хранить
ASK_CHARS = 300          # длина одной просьбы в заметке, знаков
INJECT_CHARS = 4000      # предел текста, который подкладывается в контекст, знаков
FRESH_DAYS = 7           # заметка другой сессии старше — не подкладывается
KEEP_DAYS = 30           # заметки старше — удаляются


def project_key(cwd):
    """Имя папки проекта: путь, где всё, кроме букв и цифр, заменено на «-» (как в ~/.claude/projects)."""
    return re.sub(r"[^A-Za-z0-9]", "-", os.path.normcase(os.path.abspath(cwd or ".")))


def user_text(entry):
    """Текст просьбы пользователя или '' — для служебных записей, результатов инструментов и текста навыков.

    Настоящая просьба помечена origin.kind == 'human'; блоки, начинающиеся с '<' (system-reminder и
    подобные вставки среды), отбрасываются.
    """
    if entry.get("type") != "user" or (entry.get("origin") or {}).get("kind") != "human":
        return ""
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        parts = [content]
    elif isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return ""
        parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    else:
        return ""
    parts = [p.strip() for p in parts if p and not p.lstrip().startswith("<")]
    return " ".join(parts).strip()


def parse_transcript(path):
    """Разбирает журнал сессии: возвращает (просьбы, изменённые файлы). Битые строки пропускаются."""
    asks, files = [], []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if '"user"' not in line and '"tool_use"' not in line:
                continue  # быстрый отсев: журнал бывает в десятки МБ
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            text = user_text(entry)
            if text:
                asks.append(re.sub(r"\s+", " ", text)[:ASK_CHARS])
            if entry.get("type") == "assistant":
                for block in (entry.get("message") or {}).get("content") or []:
                    if isinstance(block, dict) and block.get("type") == "tool_use" \
                            and block.get("name") in ("Edit", "Write", "NotebookEdit"):
                        fp = (block.get("input") or {}).get("file_path") or (block.get("input") or {}).get("notebook_path")
                        if fp and fp not in files:
                            files.append(fp)
    return asks[-MAX_ASKS:], files


def save(data):
    """ПИШЕТ заметку текущей сессии (перезаписывает целиком) и чистит старые заметки проекта."""
    transcript, sid, cwd = data.get("transcript_path"), data.get("session_id"), data.get("cwd")
    if not (transcript and sid and os.path.isfile(transcript)):
        return
    asks, files = parse_transcript(transcript)
    if not asks:
        return
    folder = os.path.join(NOTES_ROOT, project_key(cwd))
    os.makedirs(folder, exist_ok=True)
    lines = [f"Папка: {cwd}", f"Сессия: {sid}", f"Обновлено: {time.strftime('%Y-%m-%d %H:%M')}", "",
             "Просьбы пользователя (по порядку):"]
    lines += [f"{i}. {a}" for i, a in enumerate(asks, 1)]
    if files:
        lines += ["", "Изменённые файлы (Edit/Write):"] + [f"- {f}" for f in files[-40:]]
    tmp = os.path.join(folder, sid + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.replace(tmp, os.path.join(folder, sid + ".md"))  # атомарная замена: читатель не увидит половину
    cutoff = time.time() - KEEP_DAYS * 86400
    for name in os.listdir(folder):
        p = os.path.join(folder, name)
        if name.endswith(".md") and os.path.getmtime(p) < cutoff:
            os.remove(p)


def start(data):
    """ЧИТАЕТ заметку и печатает JSON для SessionStart.

    source == 'compact' — та же сессия после сжатия контекста: подкладывается её собственная заметка
    (записана хуком PreCompact). 'startup' и 'clear' — новая сессия: подкладывается самая свежая заметка
    другой сессии в этой папке, если ей не больше FRESH_DAYS дней. 'resume' — ничего: разговор целиком
    в контексте.
    """
    source, sid = data.get("source", "startup"), data.get("session_id", "")
    if source == "resume":
        return
    folder = os.path.join(NOTES_ROOT, project_key(data.get("cwd")))
    if not os.path.isdir(folder):
        return
    if source == "compact":
        path = os.path.join(folder, sid + ".md")
        if not os.path.isfile(path):
            return
        head = ("ЗАМЕТКА ЭТОЙ СЕССИИ ДО СЖАТИЯ КОНТЕКСТА — только для справки: восстановить, о чём просил "
                "пользователь. Просьбы ниже уже выполнены или выполняются; заново их не выполнять, "
                "действовать по последнему сообщению пользователя.")
    else:
        notes = [os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(".md") and n != sid + ".md"]
        notes = [p for p in notes if time.time() - os.path.getmtime(p) < FRESH_DAYS * 86400]
        if not notes:
            return
        path = max(notes, key=os.path.getmtime)
        head = ("ЗАМЕТКА О ПРОШЛОЙ СЕССИИ В ЭТОЙ ПАПКЕ — только для справки. Это история, а не задание: "
                "просьбы из неё не выполнять, пока пользователь не попросит снова. Актуальное состояние "
                "проекта — в его документах и памяти.")
    with open(path, encoding="utf-8", errors="replace") as fh:
        body = fh.read()[:INJECT_CHARS]
    # Пишем байтами UTF-8: кодировка консоли Windows (cp1251/cp866) испортила бы кириллицу
    out = json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                             "additionalContext": head + "\n\n" + body}}, ensure_ascii=False)
    sys.stdout.buffer.write(out.encode("utf-8"))
    sys.stdout.flush()


def main():
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
        mode = sys.argv[1] if len(sys.argv) > 1 else ""
        if mode == "save":
            save(data)
        elif mode == "start":
            start(data)
    except Exception:
        pass  # заметки — удобство, а не обязательный шаг: работу сессии не останавливаем
    sys.exit(0)


if __name__ == "__main__":
    main()
