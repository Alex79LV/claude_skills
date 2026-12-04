"""Запись выполнения Python-программы по строкам (sys.settrace) — когда отладчик недоступен или неудобен.

Запуск:
    python pytrace.py [параметры] программа.py [аргументы программы...]

Параметры (до имени программы):
    --watch a,b      печатать шаг, только если изменилась одна из этих переменных (иначе — каждый шаг);
    --lines 10-40    только строки в этом диапазоне файла программы;
    --func name      только кадры функции name (и её вложенные вызовы не печатаются);
    --max 20000      не больше стольких записанных шагов, дальше программа останавливается;
    --out trace.txt  писать журнал в файл (по умолчанию — stderr, чтобы не смешиваться с выводом программы).

Журнал — по строке на шаг: `#шаг  файл:строка  функция  глубина  изменения`, где изменения —
`имя=значение` только тех переменных кадра, что изменились с прошлого шага в этом же вызове
(короткие repr через reprlib). Исключение, прошедшее через кадр, — строка `!! Тип: сообщение`,
возврат из функции — `<- значение`.

Зачем: плавающая ошибка в длинном цикле, программа на удалённой машине, Pyodide, запуск из планировщика —
где нельзя поставить точку останова. Журнал + `--watch` показывают, на каком шаге значение стало
неверным; дальше — обычная петля из навыка diagnosing-bugs.
Трассируются только кадры файла самой программы (библиотеки — нет). Трассировка замедляет
программу в десятки раз: сужайте --lines/--func.
Программа выполняется как __main__ (её `if __name__ == "__main__":` срабатывает), sys.argv — её.
"""
import os
import reprlib
import runpy
import sys
import types


def parse_args(argv):
    opts = {"watch": None, "lines": None, "func": None, "max": 20000, "out": None}
    i = 0
    while i < len(argv) and argv[i].startswith("--"):
        key, val = argv[i][2:], argv[i + 1]
        if key == "watch":
            opts["watch"] = set(val.split(","))
        elif key == "lines":
            a, b = val.split("-")
            opts["lines"] = (int(a), int(b))
        elif key in ("func", "out"):
            opts[key] = val
        elif key == "max":
            opts["max"] = int(val)
        else:
            raise SystemExit(f"unknown option --{key}")
        i += 2
    if i >= len(argv):
        raise SystemExit(__doc__)
    return opts, argv[i], argv[i + 1:]


class _TraceStop(BaseException):
    """Прерывание после --max шагов (BaseException: `except Exception` программы его не поймает)."""


def main():
    opts, script, script_args = parse_args(sys.argv[1:])
    target = os.path.abspath(script)
    log = open(opts["out"], "w", encoding="utf-8") if opts["out"] else sys.stderr
    short = reprlib.Repr()
    short.maxstring = short.maxother = 60
    short.maxlist = short.maxdict = short.maxtuple = short.maxset = 8

    def show(v):
        try:
            return short.repr(v)
        except Exception:                      # noqa: BLE001 — сломанный __repr__ программы
            return f"<{type(v).__name__}>"

    last_vars = {}                              # id кадра -> {имя: repr} на прошлом шаге
    count = [0]

    def depth(frame):
        d = 0
        while frame is not None:
            if frame.f_code.co_filename == target:
                d += 1
            frame = frame.f_back
        return d

    def wanted(frame):
        if opts["func"] and frame.f_code.co_name != opts["func"]:
            return False
        if opts["lines"]:
            lo, hi = opts["lines"]
            return lo <= frame.f_lineno <= hi
        return True

    def emit(frame, text):
        count[0] += 1
        if count[0] > opts["max"]:
            raise _TraceStop
        log.write(f"#{count[0]:<6} {os.path.basename(target)}:{frame.f_lineno:<5} "
                  f"{frame.f_code.co_name:<16} d{depth(frame)}  {text}\n")

    def tracer(frame, event, arg):
        if frame.f_code.co_filename != target:
            return None
        if event == "line" and wanted(frame):
            now = {n: show(v) for n, v in frame.f_locals.items()
                   if not n.startswith("__") and not isinstance(v, (types.ModuleType, types.FunctionType, type))}
            before = last_vars.get(id(frame), {})
            changed = {n: v for n, v in now.items() if before.get(n) != v}
            last_vars[id(frame)] = now
            if opts["watch"] is None or opts["watch"] & changed.keys():
                emit(frame, " ".join(f"{n}={v}" for n, v in changed.items()))
        elif event == "return" and wanted(frame):
            last_vars.pop(id(frame), None)
            if frame.f_code.co_name != "<module>":
                emit(frame, "<- " + show(arg))
        elif event == "exception" and wanted(frame):
            emit(frame, f"!! {arg[0].__name__}: {arg[1]}")
        return tracer

    sys.argv = [script] + script_args
    sys.path.insert(0, os.path.dirname(target))
    sys.settrace(tracer)
    try:
        runpy.run_path(target, run_name="__main__")
    except _TraceStop:
        log.write(f"-- stopped after {opts['max']} steps (--max)\n")
    finally:
        sys.settrace(None)
        log.write(f"-- {min(count[0], opts['max'])} steps recorded\n")
        if log is not sys.stderr:
            log.close()


if __name__ == "__main__":
    main()
