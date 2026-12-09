# -*- coding: utf-8 -*-
"""Распаковка многотомного ARJ (ARCHIV.ARJ, .A01, .A02 …) с правильной сборкой файлов, разрезанных между томами.

Что делает: распаковывает каждый том во временную папку тем же unarj.py (каждый кусок ARJ сжат
отдельно и имеет свой CRC, поэтому кусок проверяется сам по себе). Затем складывает файлы в ПАПКУ;
файл, встретившийся в нескольких томах, СКЛЕИВАЕТ из кусков в порядке томов (.ARJ, .A01, .A02 …).
Читает архивы; пишет только в ПАПКУ и во временную папку рядом с ней (временную потом удаляет).

Почему нужен: если распаковывать тома по очереди в одну папку, кусок из следующего тома затирает
предыдущий, и разрезанный файл остаётся неполным (так случилось с главным EXE оболочки на копии диска сварочной машины).

Запуск: python -X utf8 unarj_multi.py ПЕРВЫЙ_ТОМ.ARJ ПАПКА
"""
import os, sys, glob, shutil, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))


def volumes(first):
    """Список томов по порядку: X.ARJ, X.A01 … X.A99 (что есть на диске)."""
    base = first[:-4]
    vols = [first]
    for i in range(1, 100):
        cands = glob.glob(base + '.A%02d' % i) + glob.glob(base + '.a%02d' % i)
        if not cands:
            break
        vols.append(cands[0])
    return vols


def main():
    first, out = sys.argv[1], sys.argv[2]
    tmp = out.rstrip('/\\') + '._vol_tmp'
    os.makedirs(out, exist_ok=True)
    pieces = {}                      # относительный путь → [пути кусков по порядку томов]
    for n, vol in enumerate(volumes(first)):
        d = os.path.join(tmp, '%02d' % n)
        os.makedirs(d, exist_ok=True)
        r = subprocess.run([sys.executable, '-X', 'utf8', os.path.join(HERE, 'unarj.py'), vol, d],
                           capture_output=True, text=True, encoding='utf-8')
        print(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr.strip())
        for root, _, files in os.walk(d):
            for f in files:
                p = os.path.join(root, f)
                pieces.setdefault(os.path.relpath(p, d), []).append(p)
    joined = 0
    for rel, parts in pieces.items():
        dst = os.path.join(out, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, 'wb') as w:
            for p in parts:
                with open(p, 'rb') as r:
                    shutil.copyfileobj(r, w)
        shutil.copystat(parts[-1], dst)
        if len(parts) > 1:
            joined += 1
            print('склеен из %d томов: %s (%d байт)' % (len(parts), rel, os.path.getsize(dst)))
    shutil.rmtree(tmp, ignore_errors=True)
    print('файлов %d, склеено %d' % (len(pieces), joined))


if __name__ == '__main__':
    main()
