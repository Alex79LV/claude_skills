"""Вернуть ожидаемый вывод задачи в «?», чтобы `build.py --fill` заполнил его заново.

Запуск: python ~/.claude/skills/tutorial-part/scripts/reset_task.py <файл урока> <id задачи> [<id> ...]

Нужен после правки решения: --fill заполняет только «?», а старый вывод остаётся и проверка
начинает расходиться. Сбрасываются задачи с ОДНИМ тестом без stdin (блок `---tests` → `stdout:` → вывод
до `---rules` или `---hint`). Задачи с несколькими тестами или с stdin скрипт отказывается трогать —
их «?» ставят руками в нужных тестах.
"""
import sys
from pathlib import Path


def main():
    path = Path(sys.argv[1])
    s = path.read_text(encoding="utf-8")
    for task_id in sys.argv[2:]:
        start = s.index(f"id: {task_id}\n")
        t0 = s.index("---tests\n", start)
        ends = [i for i in (s.find("---rules", t0), s.find("---hint", t0), s.find("````", t0)) if i != -1]
        t1 = min(ends)
        block = s[t0:t1]
        assert block.count("stdout:") == 1 and "stdin:" not in block, \
            f"{task_id}: only a single test without stdin can be reset automatically"
        s = s[:t0] + "---tests\nstdout:\n?\n" + s[t1:]
        print("reset", task_id)
    path.write_text(s, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
