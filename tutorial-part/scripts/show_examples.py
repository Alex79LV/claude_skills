"""Печатает вывод всех выполняемых примеров (не задач) уроков одной части py-tutorial.

Запуск из корня py-tutorial (корень берётся из текущей папки):
    python ~/.claude/skills/tutorial-part/scripts/show_examples.py part03          # все уроки части
    python ~/.claude/skills/tutorial-part/scripts/show_examples.py ai05 04         # уроки, в имени файла которых есть «04»

Каждый пример выполняется тем же запускателем, что и сайт (server.run_python), на Python 3.14
(версия Pyodide; find_compat_python из build.py). Печатаются stdout и конец stderr — чтобы сверить
каждое утверждение текста урока с настоящим выводом. Файлы не меняет.
"""
import sys
from pathlib import Path

ROOT = Path.cwd()                                   # корень py-tutorial — текущая папка (навык лежит вне репозитория)
assert (ROOT / "content" / "course.json").exists(), "run from the py-tutorial root"
sys.path.insert(0, str(ROOT))
import build  # noqa: E402  (тот же разбор уроков, что у сборки)
import server  # noqa: E402  (тот же запуск программ, что у сайта)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    folder = sys.argv[1]
    sub = sys.argv[2] if len(sys.argv) > 2 else ""
    python = build.find_compat_python()
    for path in sorted((build.CONTENT / folder).glob("*.md")):
        if sub not in path.name:
            continue
        lesson = build.parse_lesson(path)
        for i, block in enumerate(lesson["blocks"]):
            if block["type"] != "code" or not block["run"]:
                continue
            result = server.run_python(block["code"], block["stdin"], block["args"], lesson["files"],
                                       python=python, timeout=60)
            print(f"===== {path.name} #{i}")
            print(result.get("stdout", ""))
            if result.get("stderr"):
                print("STDERR:", result["stderr"][-800:])


if __name__ == "__main__":
    main()
