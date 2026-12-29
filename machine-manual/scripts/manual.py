"""Инструкция к станку: проверка и сборка. Только стандартный Python.

    python -X utf8 manual.py ПАПКА [--names файл.txt] [--check]

ЧИТАЕТ ПАПКА/<язык>/NN_имя.md (первый язык по алфавиту — ru, если есть, — основной), картинки по относительным путям.
--names — тексты, которые есть на панели и пульте, по одному в строке: каждое название в «кавычках» жирным (**«ПУСК»**) должно в них быть.
ПИШЕТ (без --check) ПАПКА/manual.html: все языки, содержание, поиск, светлая и тёмная тема, печать в PDF из браузера.
Код 1 — есть ошибки.

Разметка: # раздел, ## подраздел, «1. » шаг, «   = » результат шага, «- » пункт, | таблица |, ![подпись](файл),
> ОПАСНО: / ВНИМАНИЕ: / ВАЖНО: (en — DANGER: / CAUTION: / NOTE:, lv — BĪSTAMI: / UZMANĪBU: / SVARĪGI:) предупреждение, <!-- src: … --> источник раздела (не печатается).
"""
import base64
import glob
import html
import json
import mimetypes
import os
import re
import sys

STEP_WORDS, TEXT_WORDS = 20, 25                          # предел слов в предложении шага и описания (как в ASD-STE100)
WARN = {'ОПАСНО': 'd', 'ВНИМАНИЕ': 'c', 'ВАЖНО': 'n', 'DANGER': 'd', 'CAUTION': 'c', 'NOTE': 'n', 'BĪSTAMI': 'd', 'UZMANĪBU': 'c', 'SVARĪGI': 'n'}
# слова, после которых читатель не знает, что делать
VAGUE = {'ru': ['при необходимости', 'по возможности', 'как правило', 'и т. д', 'и т.д', 'и т. п', 'желательно', 'соответствующ', 'надлежащ', 'в случае чего', 'некоторое время', 'убедитесь в исправности'],
         'en': ['if necessary', 'if possible', 'as appropriate', 'etc.', 'should', 'might', 'some time', 'properly', 'and so on'],
         'lv': ['ja nepieciešams', 'ja iespējams', 'pēc iespējas', 'utt.', 'kādu laiku', 'attiecīg']}
UI = {'ru': ['Содержание', 'Поиск', 'Тема', 'Печать'], 'en': ['Contents', 'Search', 'Theme', 'Print'], 'lv': ['Saturs', 'Meklēt', 'Tēma', 'Drukāt']}


def sections(folder, lang):
    """[(имя файла, строки)] одного языка."""
    return [(os.path.basename(f), open(f, encoding='utf-8').read().split('\n')) for f in sorted(glob.glob(os.path.join(folder, lang, '*.md')))]


def shape(lines):
    """Скелет раздела для сравнения языков: заголовки, шаги, результаты, предупреждения, картинки, числа."""
    k, nums = [], []
    for s in lines:
        m = re.match(r'(#+) |(\d+)\. |( +=) |> ([A-ZĀ-ŽА-Я]+):|(!)\[|(- )|(\|)', s)
        if m:
            k.append(WARN.get(m[4], '?') if m[4] else 'step' if m[2] else 'res' if m[3] else 'img' if m[5] else 'item' if m[6] else 'row' if m[7] else m[1])
        if not s.startswith('<!--'):
            nums += [x.replace(',', '.') for x in re.findall(r'\d+(?:[.,]\d+)?', re.sub(r'\]\([^)]*\)', '', s))]
    return k, nums


def check(folder, langs, names):
    """Список ошибок."""
    e, base = [], {}
    for lang in langs:
        low = [v for v in VAGUE.get(lang, [])]
        for f, lines in sections(folder, lang):
            at, prev, body = f'{lang}/{f}', '', '\n'.join(lines)
            if '<!-- src:' not in body:
                e.append(f'{at}: нет источника раздела (<!-- src: … -->)')
            n_exp = 1
            for i, s in enumerate(lines, 1):
                t = re.sub(r'<!--.*?-->', '', s).strip()
                step = re.match(r'(\d+)\. (.*)', t)
                if t.startswith('#'):
                    n_exp = 1
                if step:
                    if int(step[1]) != n_exp:
                        e.append(f'{at}:{i}: шаг {step[1]}, ожидался {n_exp}')
                    n_exp = int(step[1]) + 1
                w = re.match(r'> ([A-ZĀ-ŽА-Я]+): (.*)', t)
                if t.startswith('>') and (not w or w[1] not in WARN):
                    e.append(f'{at}:{i}: предупреждение должно начинаться с одного из слов {", ".join(WARN)}')
                if w and re.match(r'\s*= |\d+\. ', next((x for x in lines[i:] if x.strip()), '')) is None and WARN[w[1]] == 'd' and re.match(r'\d+\. |\s+= ', prev):
                    e.append(f'{at}:{i}: «{w[1]}» стоит после шага — поставить ДО действия, о котором предупреждает')
                plain = re.sub(r'!?\[([^\]]*)\]\([^)]*\)|[*`]', r'\1', step[2] if step else w[2] if w else re.sub(r'^(= |- |#+ |\|)', '', t))
                if not t.startswith(('|', '#', '!')):
                    for q in re.split(r'(?<=[.!?:;])\s+', plain):
                        c, lim = len(re.findall(r'\w+', q)), STEP_WORDS if step or w else TEXT_WORDS
                        if c > lim:
                            e.append(f'{at}:{i}: {c} слов в предложении (предел {lim}): «{q[:60]}…»')
                e += [f'{at}:{i}: неясное указание «{v}»' for v in low if v in plain.lower()]
                if names is not None:
                    e += [f'{at}:{i}: названия «{x}» нет на панели и пульте' for x in re.findall(r'\*\*[«“"]([^»”"]+)[»”"]\*\*', t) if x not in names]
                for p in re.findall(r'!\[[^\]]*\]\(([^)]+)\)', t):
                    if not os.path.exists(os.path.join(folder, lang, p)):
                        e.append(f'{at}:{i}: нет картинки {p}')
                if '?' in re.sub(r'[«“"][^»”"]*[»”"]', '', plain) and not t.startswith('#'):
                    e.append(f'{at}:{i}: знак «?» — неизвестное, выяснить до выпуска')
                prev = t or prev
            if lang == langs[0]:
                base[f] = shape(lines)
            elif f not in base:
                e.append(f'{at}: такого раздела нет на языке {langs[0]}')
            else:
                k, n = shape(lines)
                if k != base[f][0]:
                    e.append(f'{at}: состав не совпадает с {langs[0]}: шагов {k.count("step")} / {base[f][0].count("step")}, предупреждений {sum(x in "dcn" for x in k)} / {sum(x in "dcn" for x in base[f][0])}, порядок {next((i + 1 for i, (a, b) in enumerate(zip(k, base[f][0])) if a != b), "—")}')
                elif sorted(n) != sorted(base[f][1]):
                    e.append(f'{at}: числа не совпадают с {langs[0]}: {sorted(set(n) ^ set(base[f][1]))}')
        miss = [f for f in base if lang != langs[0] and not os.path.exists(os.path.join(folder, lang, f))]
        e += [f'{lang}/{f}: раздел не переведён' for f in miss]
    return e


def inline(s):
    """Жирный, код, ссылки."""
    s = html.escape(s, quote=False)
    s = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', s)
    s = re.sub(r'`(.+?)`', r'<code>\1</code>', s)
    return re.sub(r'(?<!!)\[([^\]]+)\]\(([^)]+)\)', r'<a href="\2">\1</a>', s)


def to_html(folder, lang, f, lines):
    """Раздел в HTML. Возвращает (html, [(id, заголовок)])."""
    out, heads, lst = [], [], ''
    sid = lang + '_' + re.sub(r'\W', '_', f[:-3])

    def close(to=''):
        """Закрыть список, если вид сменился."""
        nonlocal lst
        if lst and lst != to:
            out.append(f'</{lst}>')
            lst = ''

    for s in lines:
        t = re.sub(r'<!--.*?-->', '', s).rstrip()
        if not t.strip():
            continue
        if m := re.match(r'(#+) (.*)', t):
            close()
            lv = len(m[1])
            i = f'{sid}_{len(out)}' if lv > 1 else sid
            if lv == 1:
                heads.append((i, m[2]))
            out.append(f'<h{lv} id="{i}">{inline(m[2])}</h{lv}>')
        elif m := re.match(r'(\d+)\. (.*)', t):
            if lst != 'ol':
                close(); out.append(f'<ol start="{m[1]}">'); lst = 'ol'
            out.append(f'<li>{inline(m[2])}</li>')
        elif m := re.match(r'\s+= (.*)', t):
            out.append(f'<div class="res">{inline(m[1])}</div>')
        elif t.startswith('- '):
            if lst != 'ul':
                close(); out.append('<ul>'); lst = 'ul'
            out.append(f'<li>{inline(t[2:])}</li>')
        elif m := re.match(r'> ([A-ZĀ-ŽА-Я]+): (.*)', t):
            out.append(f'<div class="w {WARN.get(m[1], "n")}"><b>{m[1]}</b> {inline(m[2])}</div>')
        elif m := re.match(r'!\[([^\]]*)\]\(([^)]+)\)', t):
            p = os.path.join(folder, lang, m[2])
            if os.path.exists(p):
                b = base64.b64encode(open(p, 'rb').read()).decode()
                out.append(f'<figure><img alt="{html.escape(m[1])}" src="data:{mimetypes.guess_type(p)[0]};base64,{b}"><figcaption>{inline(m[1])}</figcaption></figure>')
        elif t.startswith('|'):
            c = [x.strip() for x in t.strip('|').split('|')]
            if all(re.fullmatch(r':?-+:?', x) for x in c):
                continue
            if lst != 'table':
                close(); out.append('<table>'); lst = 'table'
                out.append('<tr>' + ''.join(f'<th>{inline(x)}</th>' for x in c) + '</tr>')
            else:
                out.append('<tr>' + ''.join(f'<td>{inline(x)}</td>' for x in c) + '</tr>')
        else:
            close(); out.append(f'<p>{inline(t)}</p>')
    close()
    return f'<section>{"".join(out)}</section>', heads


CSS = '''*{box-sizing:border-box}:root{--b:#f4f5f7;--c:#fff;--f:#1d232b;--m:#5d6773;--l:#d5dae0;--a:#1f6fd1}.dark{--b:#1b1c1f;--c:#24262a;--f:#e9e6dc;--m:#a49d8a;--l:#3b3e45;--a:#e8a95b;color-scheme:dark}
body{margin:0;background:var(--b);color:var(--f);font:18px/1.5 'Segoe UI',Arial,sans-serif}header{position:sticky;top:0;display:flex;gap:8px;flex-wrap:wrap;padding:10px 16px;background:var(--c);border-bottom:1px solid var(--l);z-index:2}header b{margin-right:auto;font-size:20px}
button,input{font:inherit;font-size:16px;padding:6px 14px;border-radius:9px;border:1px solid var(--l);background:var(--b);color:var(--f)}main{display:grid;grid-template-columns:270px minmax(0,860px);gap:20px;padding:16px;max-width:1200px;margin:auto}nav a{display:block;padding:7px 10px;border-radius:8px;color:var(--f);text-decoration:none}nav a:hover{background:var(--c)}
section{background:var(--c);border:1px solid var(--l);border-radius:14px;padding:8px 24px 20px;margin-bottom:16px}li{margin:8px 0}.res{margin:-4px 0 10px;color:var(--m)}.res:before{content:"→ "}.w{border-radius:10px;padding:10px 14px;margin:12px 0;border:2px solid}.w>b:first-child{margin-right:6px}.w.d{border-color:#c62828;background:#c6282822}.w.c{border-color:#d08a00;background:#d08a0022}.w.n{border-color:var(--a);background:transparent}
table{border-collapse:collapse;width:100%}th,td{border:1px solid var(--l);padding:7px 10px;text-align:left;vertical-align:top}img{max-width:100%;border-radius:8px}a{color:var(--a)}[hidden]{display:none!important}@media(max-width:800px){main{grid-template-columns:1fr}}@media print{header,nav{display:none}main{display:block}section{border:0;break-after:page}.w{break-inside:avoid}li{break-inside:avoid}}'''
JS = '''const g=k=>{try{return localStorage.getItem('man.'+k)}catch(e){}},p=(k,v)=>{try{localStorage.setItem('man.'+k,v)}catch(e){}};let ln=location.hash.slice(1,3);if(!U[ln])ln=U[g('ln')]?g('ln'):Object.keys(U)[0];
function show(){document.documentElement.lang=ln;document.querySelectorAll('[data-l]').forEach(x=>x.hidden=x.dataset.l!=ln);q.placeholder=U[ln][1];th.textContent=U[ln][2];pr.textContent=U[ln][3];document.querySelectorAll('[data-s]').forEach(b=>b.disabled=b.dataset.s==ln);find()}
function find(){const v=q.value.toLowerCase();document.querySelectorAll('div[data-l="'+ln+'"] section').forEach(s=>s.hidden=v&&!s.textContent.toLowerCase().includes(v))}
document.querySelectorAll('[data-s]').forEach(b=>b.onclick=()=>{ln=b.dataset.s;p('ln',ln);show()});th.onclick=()=>p('d',document.documentElement.classList.toggle('dark')?1:0);if(g('d')=='1')document.documentElement.classList.add('dark');pr.onclick=()=>print();q.oninput=find;show()'''


def build(folder, langs):
    """Одна страница со всеми языками."""
    nav, body, title = '', '', ''
    for lang in langs:
        hs, bs = [], []
        for f, lines in sections(folder, lang):
            b, h = to_html(folder, lang, f, lines)
            bs.append(b); hs += h
        nav += f'<nav data-l="{lang}"><b>{UI.get(lang, UI["en"])[0]}</b>' + ''.join(f'<a href="#{i}">{html.escape(t)}</a>' for i, t in hs) + '</nav>'
        body += f'<div data-l="{lang}">{"".join(bs)}</div>'
    tf = os.path.join(folder, 'title.txt')
    title = open(tf, encoding='utf-8').read().strip() if os.path.exists(tf) else os.path.basename(os.path.abspath(folder))
    page = f'<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{html.escape(title)}</title><style>{CSS}</style></head><body><header><b>{html.escape(title)}</b><input id="q">' + \
        ''.join(f'<button data-s="{x}">{x.upper()}</button>' for x in langs) + f'<button id="th"></button><button id="pr"></button></header><main>{nav}<div>{body}</div></main><script>const U={json.dumps({x: UI.get(x, UI["en"]) for x in langs}, ensure_ascii=False)};{JS}</script></body></html>'
    out = os.path.join(folder, 'manual.html')
    open(out, 'w', encoding='utf-8').write(page)
    print('->', out, len(page) // 1024, 'КБ')


def main():
    """Проверить и собрать."""
    a = sys.argv[1:]
    names = None
    if '--names' in a:
        i = a.index('--names')
        names = {x.strip() for x in open(a[i + 1], encoding='utf-8') if x.strip()}
        del a[i:i + 2]
    folder = [x for x in a if not x.startswith('--')][0]
    langs = sorted((d for d in os.listdir(folder) if re.fullmatch('[a-z]{2}', d) and glob.glob(os.path.join(folder, d, '*.md'))), key=lambda x: (x != 'ru', x))
    err = check(folder, langs, names)
    print('\n'.join(err) or 'ошибок нет', f'\nязыки: {", ".join(langs)}, разделов: {len(sections(folder, langs[0]))}')
    if '--check' not in a:
        build(folder, langs)
    return 1 if err else 0


if __name__ == '__main__':
    sys.exit(main())
