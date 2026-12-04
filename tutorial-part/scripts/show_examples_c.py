"""Печатает вывод всех выполняемых примеров (не задач) уроков одной папки c-tutorial.

Запуск из корня c-tutorial (корень берётся из текущей папки):
    python ~/.claude/skills/tutorial-part/scripts/show_examples_c.py bits            # все уроки папки content/bits
    python ~/.claude/skills/tutorial-part/scripts/show_examples_c.py bits 09         # уроки, в имени файла которых есть «09»

Каждый пример собирается и запускается тем же путём, что и на сайте: server.compile_and_run —
gcc 6.3 учебника с флагами сервера (-D__USE_MINGW_ANSI_STDIO=1, -msse2 -mfpmath=sse) и
PRINTF_EXPONENT_DIGITS=2 при запуске. Ручная сборка gcc без этих флагов печатает порядок
тремя цифрами (1e-007) и даёт ложные расхождения с машиной. Номер «#N» — номер блока в уроке.
Блоки asm и c23 пропускаются (gcc их не выполняет или не знает C23). Файлы не меняет.
"""
import sys
from pathlib import Path

ROOT = Path.cwd()                                   # корень c-tutorial — текущая папка (навык лежит вне репозитория)
assert (ROOT / "content" / "course.json").exists(), "run from the c-tutorial root"
sys.path.insert(0, str(ROOT))
import build  # noqa: E402  (тот же разбор уроков, что у сборки)
import server  # noqa: E402  (тот же gcc и флаги, что у сайта)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    folder = sys.argv[1]
    sub = sys.argv[2] if len(sys.argv) > 2 else ""
    for path in sorted((build.CONTENT / folder).glob("*.md")):
        if sub not in path.name:
            continue
        lesson = build.parse_lesson(path)
        for i, block in enumerate(lesson["blocks"]):
            if block["type"] != "code" or not block["run"] or block.get("lang") or block.get("std"):
                continue
            result = server.compile_and_run(block["code"], block["stdin"], args=block["args"],
                                            files=lesson["files"])
            print(f"===== {path.name} #{i}" + ("  (expected compile error)" if block["expectError"] else ""))
            if result.get("compiler"):
                print("GCC:", result["compiler"][-800:])
            print(result.get("stdout", result.get("error", "")))
            if result.get("stderr"):
                print("STDERR:", result["stderr"][-800:])


if __name__ == "__main__":
    main()
