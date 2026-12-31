"""Проверка тестов порчей кода: портит по одной строке и смотрит, упадёт ли набор тестов.

Запуск из корня проекта:  python -X utf8 mutate.py список.json [номер, с какой порчи начать]

Исходники проекта только ЧИТАЕТ: всё происходит в копии во временной папке, которая потом удаляется.
Команды сборки и тестов выполняются в этой копии, поэтому пути в них — относительные.
Код возврата: 0 — все порчи пойманы, 1 — есть прошедшие или не собравшиеся, 2 — ошибка в списке
или исходный код сам не проходит тесты.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile


def run(cmd, cwd, timeout):
    """Выполнить команду (список слов) в папке cwd, не дольше timeout секунд.

    Возвращает код выхода или None, если время вышло. Зависшую команду снимает вместе с дочерними
    процессами: ctest и ninja запускают тест отдельно, и без этого он остался бы работать.
    """
    # Без записи .pyc: порча той же длины в ту же секунду иначе подхватила бы старый байт-код
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=os.name != "nt")
    try:
        return p.wait(timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
        else:
            os.killpg(p.pid, 9)
        p.wait()
        return None


def main():
    """Прочитать список, проверить его и исходный код, затем пройти порчи по одной."""
    cfg = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    first = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    limit = cfg.get("timeout", 120)

    # Сначала весь список: устаревшая строка видна сразу, а не через десять минут прогона
    bad = 0
    for n, (name, old, new) in enumerate(cfg["mutations"]):
        count = pathlib.Path(name).read_text(encoding="utf-8").count(old)
        if count != 1 or old == new:
            print(f"{n}: {name}: строка встречается {count} раз, нужен ровно 1: {old!r}")
            bad += 1
    if bad:
        return 2

    root = pathlib.Path(tempfile.mkdtemp(prefix="mutate_"))
    missed = 0
    try:
        for item in cfg["copy"]:
            src, dst = pathlib.Path(item), root / item
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, dst) if src.is_dir() else shutil.copy2(src, dst)

        # Исходный код обязан проходить: иначе «поймана» будет у каждой порчи
        for cmd in cfg.get("build", []) + [cfg["test"]]:
            code = run(cmd, root, limit)
            if code != 0:
                print(f"исходный код не прошёл, код {code}: {' '.join(cmd)}")
                return 2

        for n, (name, old, new) in enumerate(cfg["mutations"]):
            if n < first:
                continue
            path = root / name
            good = path.read_text(encoding="utf-8")
            path.write_text(good.replace(old, new), encoding="utf-8")
            if any(run(cmd, root, limit) != 0 for cmd in cfg.get("build", [])):
                verdict = "НЕ СОБРАЛАСЬ"       # тесты не запускались: порча ничего не доказала
            else:
                code = run(cfg["test"], root, limit)
                verdict = "ПРОШЛА" if code == 0 else "поймана (зависание)" if code is None else "поймана"
            missed += not verdict.startswith("поймана")
            print(f"{n}: {verdict}: {name}: {old[:70]!r} -> {new[:40]!r}", flush=True)
            path.write_text(good, encoding="utf-8")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print(f"не поймано: {missed}")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
