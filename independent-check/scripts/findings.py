# -*- coding: utf-8 -*-
"""Печатает находки проверяющих целиком: ответ Workflow в уведомлении обрезается, полный лежит в файле tasks/<id>.output.

Только ЧИТАЕТ файл. Понимает два вида: <id>.output (JSON с полем result) и journal.jsonl из папки запуска (по строке на событие,
там видны ответы уже закончивших, пока остальные работают).
Запуск: python -X utf8 findings.py <файл> [номер проверяющего] [--short]
    без номера — все проверяющие; --short — только важность, место и суть, для обзора перед чтением по частям.
"""
import json
import sys


def load(path):
    """Возвращает ответы проверяющих: из .output — в порядке запуска, из журнала — в порядке окончания. Пустой ответ (агент остановлен) пропускается."""
    text = open(path, encoding='utf-8').read()
    try:
        data = json.loads(text)
        res = data.get('result', data) if isinstance(data, dict) else data
        res = json.loads(res) if isinstance(res, str) else res
        res = res if isinstance(res, list) else [res]
    except json.JSONDecodeError:                       # несколько JSON подряд — это журнал запуска
        rows = [json.loads(x) for x in text.splitlines() if x.strip()]
        res = [r['result'] for r in rows if r.get('type') == 'result']
    return [r for r in res if isinstance(r, dict) and 'findings' in r]


def main(argv):
    """Печатает находки и сводку по важности; код 2 — неверный вызов или в файле нет ответов."""
    short = '--short' in argv
    args = [a for a in argv if a != '--short']
    if not args:
        print(__doc__)
        return 2
    answers = load(args[0])
    if not answers:
        print('ответов с находками в файле нет')
        return 2
    for k, a in enumerate(answers):
        if len(args) > 1 and k != int(args[1]):
            continue
        f = a['findings']
        print('=== проверяющий %d: %s' % (k, ', '.join('%s %d' % (s, sum(x['severity'] == s for x in f)) for s in ('high', 'medium', 'low'))))
        for i, x in enumerate(f):
            print('\n[%d.%d] %s @ %s\nСУТЬ: %s' % (k, i, x['severity'], x.get('where', ''), x['problem']))
            if not short:
                print('ДОКАЗАТЕЛЬСТВО: %s\nЗАМЕНА: %s' % (x['evidence'], x['fix']))
        if not short:
            print('\nПРОВЕРЕНО: %s\n' % a.get('checked', ''))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
