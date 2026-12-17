# -*- coding: utf-8 -*-
"""Проверка HTML-макета в Edge или Chrome без окна: нажатия по сценарию и снимки состояний.

ЧИТАЕТ страницу макета и файл проверки, ПИШЕТ снимки PNG в папку --out; саму страницу не меняет, в сеть не выходит.
Проверка (--test файл.js) выполняется в копии страницы, видит её переменные и может пользоваться await. Готовые функции:
  ok(условие, 'что проверено')   cl('селектор') — нажать (нет элемента — ошибка)   sl(мс) — подождать
  txt('селектор') — видимый текст   cyr() — видимые тексты с кириллицей (для проверки языка)
Снимки: --shot имя=#адрес, сколько угодно раз; --crop ШИРИНАxВЫСОТА обрезает левый верхний угол (нужен Pillow).
Запуск:
  python -X utf8 check_maket.py макет.html --test проверка.js
  python -X utf8 check_maket.py макет.html --shot список=#list --shot en=#list,en --out снимки --crop 1056x800
Код выхода: 0 — всё прошло; 1 — есть FAIL или проверка не выполнилась; 2 — браузер не найден.
"""
import argparse
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile

# Обёртка проверки: своя область имён — иначе совпавший const страницы отбросит весь <script>. Итог — в заголовке страницы.
WRAP = r'''<script>(async()=>{const __o=[];
const ok=(c,n)=>__o.push((c?'PASS ':'FAIL ')+n),sl=ms=>new Promise(r=>setTimeout(r,ms));
const cl=s=>{const e=document.querySelector(s);if(!e)throw Error('нет элемента '+s);e.click()};
const __vis=e=>e&&e.getClientRects().length&&getComputedStyle(e).visibility!='hidden';
const txt=s=>[...document.querySelectorAll(s)].filter(__vis).map(e=>e.textContent).join(' ');
const cyr=()=>{const w=document.createTreeWalker(document.body,4),r=[];let n;while(n=w.nextNode()){const p=n.parentElement;if(/[А-Яа-яЁё]/.test(n.data)&&!/^(SCRIPT|STYLE)$/.test(p.tagName)&&__vis(p))r.push(n.data.trim())}return [...new Set(r)]};
try{
%s
}catch(e){__o.push('FAIL ошибка: '+(e&&e.stack||e))}
document.title='@@'+__o.join(' ;; ')+'@@'})()</script>'''


def browser():
    """Путь к Edge или Chrome; None — не найден."""
    for name in ('msedge', 'google-chrome', 'chromium', 'chrome'):
        if shutil.which(name):
            return shutil.which(name)
    for root in (os.environ.get('ProgramFiles(x86)'), os.environ.get('ProgramFiles'), os.environ.get('LOCALAPPDATA')):
        for tail in (r'Microsoft\Edge\Application\msedge.exe', r'Google\Chrome\Application\chrome.exe'):
            if root and os.path.exists(os.path.join(root, tail)):
                return os.path.join(root, tail)
    return None


def run(exe, profile, args, url):
    """Один запуск браузера без окна; возвращает stdout текстом."""
    r = subprocess.run([exe, '--headless=new', '--disable-gpu', f'--user-data-dir={profile}', *args, url], capture_output=True, timeout=180)
    return r.stdout.decode('utf-8', 'replace')


def url_of(path):
    return 'file:///' + os.path.abspath(path).replace('\\', '/').lstrip('/').replace(' ', '%20').replace('#', '%23')


def main():
    a = argparse.ArgumentParser(description='Проверка HTML-макета без окна браузера')
    a.add_argument('page')
    a.add_argument('--test', help='файл .js со сценарием нажатий')
    a.add_argument('--time', type=int, default=60000, help='сколько мс страничного времени дать проверке')
    a.add_argument('--shot', action='append', default=[], metavar='ИМЯ=#АДРЕС')
    a.add_argument('--shot-time', type=int, default=300, help='мс страничного времени до снимка')
    a.add_argument('--out', default='.')
    a.add_argument('--size', default='1100x900', help='размер окна для снимка')
    a.add_argument('--crop', help='обрезать снимок до ШИРИНАxВЫСОТА')
    o = a.parse_args()
    exe = browser()
    if not exe:
        print('Edge или Chrome не найден')
        return 2
    bad = 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        prof = os.path.join(tmp, 'profile')
        if o.test:
            src = open(o.page, encoding='utf-8').read()
            code = WRAP.replace('%s', open(o.test, encoding='utf-8').read())
            i = src.rfind('</body>')
            copy = os.path.join(tmp, 'test.html')
            with open(copy, 'w', encoding='utf-8') as f:
                f.write(src + code if i < 0 else src[:i] + code + src[i:])
            m = re.search(r'<title>@@(.*?)@@</title>', run(exe, prof, [f'--virtual-time-budget={o.time}', '--dump-dom'], url_of(copy)), re.S)
            if not m:
                print('FAIL проверка не закончилась: ошибка синтаксиса в ней или не хватило --time')
                return 1
            lines = html.unescape(m.group(1)).split(' ;; ')
            print('\n'.join(lines))
            bad = sum(not x.startswith('PASS') for x in lines)
            print(f'{len(lines) - bad} из {len(lines)} прошли')
        os.makedirs(o.out, exist_ok=True)
        for s in o.shot:
            name, _, tail = s.partition('=')
            png = os.path.abspath(os.path.join(o.out, name + '.png'))
            run(exe, prof, [f'--screenshot={png}', '--window-size=' + o.size.replace('x', ','), f'--virtual-time-budget={o.shot_time}'], url_of(o.page) + tail)
            if not os.path.exists(png):
                print('FAIL снимок не сделан:', name)
                bad += 1
                continue
            if o.crop:
                from PIL import Image
                w, h = map(int, o.crop.split('x'))
                im = Image.open(png)
                im.load()
                im.crop((0, 0, min(w, im.width), min(h, im.height))).save(png)
            print('->', png)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
