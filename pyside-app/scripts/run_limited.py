"""Запуск программы с пределом выделенной памяти: повторить падение от нехватки памяти, не трогая остальной ПК.

    python -X utf8 run_limited.py [--timeout С] МБ программа.exe [её аргументы…]

Предел действует на каждый процесс программы отдельно (у exe PyInstaller --onefile их два: загрузчик и сама программа).
Печатает код выхода и пик выделенной памяти. Свой код выхода: 0 — программа вернула 0, 1 — другой код, 2 — вышло время.
Только Windows, без сторонних пакетов.
"""
import argparse
import ctypes
import subprocess
import sys
import time
from ctypes import wintypes as W

LIMIT_PROCESS_MEMORY = 0x100      # JOB_OBJECT_LIMIT_PROCESS_MEMORY
KILL_ON_JOB_CLOSE = 0x2000        # закрылся этот скрипт — закрываются и запущенные им процессы
EXTENDED_LIMIT_INFO = 9           # JobObjectExtendedLimitInformation
CREATE_SUSPENDED = 0x4


class Basic(ctypes.Structure):
    """JOBOBJECT_BASIC_LIMIT_INFORMATION из winnt.h; здесь нужно только поле flags."""
    _fields_ = [("proc_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", W.DWORD),
                ("min_ws", ctypes.c_size_t), ("max_ws", ctypes.c_size_t), ("active", W.DWORD),
                ("affinity", ctypes.c_size_t), ("priority", W.DWORD), ("scheduling", W.DWORD)]


class Extended(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION: предел и пик памяти, байты."""
    _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("proc_limit", ctypes.c_size_t),
                ("job_limit", ctypes.c_size_t), ("proc_peak", ctypes.c_size_t), ("job_peak", ctypes.c_size_t)]


def run(mb, cmd, timeout):
    """Запускает cmd (список) с пределом mb мегабайт на процесс и ждёт не дольше timeout секунд.

    Возвращает (код выхода или None, если вышло время; пик памяти одного процесса, МБ; время, с).
    По истечении времени закрывает программу вместе с дочерними процессами. OSError — отказ Windows.
    """
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = W.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, W.LPCWSTR]
    k.SetInformationJobObject.argtypes = [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD]
    k.QueryInformationJobObject.argtypes = [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD, ctypes.c_void_p]
    k.AssignProcessToJobObject.argtypes = [W.HANDLE, W.HANDLE]
    k.TerminateJobObject.argtypes = [W.HANDLE, W.UINT]
    resume = ctypes.WinDLL("ntdll").NtResumeProcess
    resume.argtypes = [W.HANDLE]

    def check(ok):
        """Ноль от функции Windows — ошибка: поднимает OSError с её кодом."""
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())

    job = k.CreateJobObjectW(None, None)
    check(job)
    info = Extended()
    info.basic.flags = LIMIT_PROCESS_MEMORY | KILL_ON_JOB_CLOSE
    info.proc_limit = mb << 20
    check(k.SetInformationJobObject(job, EXTENDED_LIMIT_INFO, ctypes.byref(info), ctypes.sizeof(info)))

    # Запуск приостановленным: иначе программа успеет создать дочерний процесс до того, как попадёт под предел.
    p = subprocess.Popen(cmd, creationflags=CREATE_SUSPENDED)
    handle = W.HANDLE(int(p._handle))
    try:
        check(k.AssignProcessToJobObject(job, handle))
    except OSError:
        p.kill()
        raise
    start = time.monotonic()
    resume(handle)
    try:
        code = p.wait(timeout) & 0xFFFFFFFF
    except subprocess.TimeoutExpired:
        k.TerminateJobObject(job, 1)
        p.wait()
        code = None
    spent = time.monotonic() - start
    check(k.QueryInformationJobObject(job, EXTENDED_LIMIT_INFO, ctypes.byref(info), ctypes.sizeof(info), None))
    return code, info.proc_peak >> 20, spent


def main():
    """Разбирает командную строку, печатает итог, возвращает код выхода скрипта."""
    ap = argparse.ArgumentParser(description="Запуск программы с пределом выделенной памяти на процесс")
    ap.add_argument("mb", type=int, help="предел, МБ")
    ap.add_argument("--timeout", type=float, default=3000, help="сколько ждать, с")
    ap.add_argument("cmd", nargs=argparse.REMAINDER, help="программа и её аргументы")
    a = ap.parse_args()
    if not a.cmd:
        ap.error("не указана программа")
    code, peak, spent = run(a.mb, a.cmd, a.timeout)
    shown = "вышло время" if code is None else f"код {code} (0x{code:08X})"
    print(f"предел {a.mb} МБ: {shown}, пик {peak} МБ, {spent:.0f} с")
    return 2 if code is None else int(code != 0)


if __name__ == "__main__":
    sys.exit(main())
