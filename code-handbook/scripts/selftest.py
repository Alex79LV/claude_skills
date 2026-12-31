# -*- coding: utf-8 -*-
"""Самопроверка скриптов навыка на example/: сборка во временной папке, известные ответы и пробы на красное.

Запуск: python -I -X utf8 selftest.py      Код возврата 1 — что-то сломано. В папку навыка ничего не ПИШЕТ. Нужен Edge.
"""
import json, os, pathlib, shutil, subprocess, sys, tempfile

K = pathlib.Path(__file__).resolve().parent.parent
tmp = pathlib.Path(tempfile.mkdtemp(prefix='code_handbook_'))


def run(script, *a, ok=True):
    """Запускает скрипт навыка; ok — ожидаемый исход: проба на красное обязана упасть."""
    r = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(K / 'scripts' / script), *map(str, a)], capture_output=True)
    t = (r.stdout + r.stderr).decode('utf-8', 'replace')
    assert (r.returncode == 0) == ok, '%s: код %d\n%s' % (script, r.returncode, t)
    return t


try:
    book, src = tmp / 'book', K / 'example' / 'src'
    shutil.copytree(K / 'example' / 'book', book)
    shutil.copytree(K / 'assets' / 'page', book / 'page')
    (book / 'data').mkdir()
    auto, sec = book / 'data' / 'auto.json', book / 'content' / 'core.json'
    print(run('extract.py', src, book / 'site.json', auto).strip())
    d = json.loads(auto.read_text(encoding='utf-8'))
    F = d['funcs']
    calls = lambda n, p: sorted(F[j][1] + '#' + F[j][0] for j in d['calls'][next(i for i, f in enumerate(F) if f[0] == n and f[1] == p)])
    assert len(F) == 10, [f[0] for f in F]
    # одноимённые static check() привязаны каждая к своему файлу; скобка и вызов в комментарии не в счёт
    assert calls('stream_read', 'core/stream.c') == ['core/stream.c#check'] and calls('mem_read', 'dev/mem.c') == ['dev/mem.c#check']
    assert calls('reader_count', 'core/stream.c') == ['core/stream.c#stream_read']
    S = {s['n']: [f[0] for f in s['f']] for s in d['structs']}
    assert S == {'dev_ops': ['open', 'read', 'close'], 'stream': ['ops', 'opened', 'eof', 'pos'], 'reader_t': ['s', 'lines']}, S
    t = d['tables'][0]
    assert [x['v'] for x in t['t']] == [['mem_open', 'mem_read', '—'], ['port_unsupported', 'port_read', 'port_close']], t['t']
    assert sum(map(len, d['ind'])) == 2, d['ind']
    run('check.py', sec, src, auto)
    print(run('build.py', src, book).strip())
    print(run('crawl.py', book / 'index.html').strip())
    # пробы на красное: битая ссылка, пропавший перевод, узел на пути стрелки, ошибка в сценарии страницы
    good = sec.read_text(encoding='utf-8')
    for a, b in (('stream.c#stream_read}}', 'stream.c#stream_raed}}'), ('"en": "Counts lines."', '"en": ""'), ('"a": "r", "b": "s"', '"a": "r", "b": "m"')):
        assert a in good
        sec.write_text(good.replace(a, b, 1), encoding='utf-8')
        run('check.py', sec, src, auto, ok=False)
    sec.write_text(good.replace('stream.c#stream_read}}', 'stream.c#stream_raed}}', 1), encoding='utf-8')
    run('build.py', src, book, ok=False)
    sec.write_text(good, encoding='utf-8')
    (book / 'page' / '60-bad.js').write_text("VIEWS.quiz = m => { m.append(String(undefined)); };", encoding='utf-8')
    run('build.py', src, book)
    run('crawl.py', book / 'index.html', ok=False)
    print('самопроверка пройдена')
finally:
    shutil.rmtree(tmp, ignore_errors=True)
