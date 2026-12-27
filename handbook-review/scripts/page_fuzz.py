#!/usr/bin/env python3
"""Прогон HTML-страницы без окна браузера: обходит разделы, нажимает все кнопки, перебирает списки и крайние значения полей.

python page_fuzz.py страница.html [--width 1300] [--passes 2] [--pre "код JS"] [--foreign "регулярка"] [--skip "регулярка"] [--limit 60]

Находит: ошибки сценариев, «NaN», «undefined», «Infinity», «[object» в видимом тексте, вылет страницы за ширину окна
и — с ключом --foreign — текст, которого в этом языке быть не должно (например "[а-яё]{3,}" в английской версии).
--skip — надписи кнопок, которые не нажимать: переключатель языка при --foreign, «Удалить всё».
--pre выполняется после загрузки: переключить язык, тему, открыть нужное состояние.
ЧИТАЕТ страницу; на время прогона кладёт рядом с ней временную копию с проверяющим сценарием и удаляет её.
Код возврата: 0 — находок нет, 1 — есть, 2 — прогон не состоялся (нет браузера, страница не ответила). Нужен Edge или Chrome.
"""
import argparse, html, json, os, pathlib, re, shutil, subprocess, sys, tempfile

JS = r"""<script>(()=>{
const C=__CONF__,E=new Set(),R=new Map();let n=0,where='загрузка';
addEventListener('error',e=>E.add(where+' | '+e.message+' @'+(e.filename||'').split('/').pop()+':'+e.lineno));
addEventListener('unhandledrejection',e=>E.add(where+' | promise: '+(e.reason&&e.reason.message||e.reason)));
alert=()=>{};confirm=()=>true;prompt=()=>null;print=()=>{};open=()=>null;
const wait=t=>new Promise(r=>setTimeout(r,t)),add=(k,v)=>{if(!R.has(k))R.set(k,v)};
const seen=e=>!!e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden';
/* Осмотр видимого текста и ширины после каждого действия; одинаковая находка записывается один раз */
const scan=()=>{n++;const x=document.body.innerText;for(const m of x.matchAll(/[^\n]{0,40}(?:NaN|undefined|Infinity|\[object )[^\n]{0,40}/g))add('текст '+m[0].trim(),where);
 if(C.foreign){const m=x.match(new RegExp('[^\\n]{0,40}(?:'+C.foreign+')[^\\n]{0,40}','i'));if(m)add('чужой язык: '+m[0].trim(),where)}
 const w=document.documentElement;if(w.scrollWidth>innerWidth+1){const b=[...document.body.querySelectorAll('*')].find(e=>e.getBoundingClientRect().right>innerWidth+1&&!e.children.length);add('ширина '+w.scrollWidth+' > '+innerWidth+': '+(b?b.tagName+'.'+(b.className.baseVal??b.className):'?'),where)}};
/* Элементы каждый раз ищутся заново: после нажатия страница могла перерисоваться */
const each=async(sel,f)=>{for(let i=0;i<C.max;i++){const L=[...document.querySelectorAll(sel)].filter(e=>seen(e)&&!e.disabled&&!(C.skip&&new RegExp(C.skip,'i').test((e.innerText||e.getAttribute('aria-label')||'').trim())));if(i>=L.length)return;const e=L[i];where=C.place+' → '+(e.innerText||e.getAttribute('aria-label')||e.name||e.id||e.tagName).trim().slice(0,40);try{await f(e)}catch(x){E.add(where+' | '+x.message)}await wait(0);scan()}add('обрезано: больше '+C.max+' элементов «'+sel+'»',C.place)};
const fire=(e,v)=>{const p=Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e),'value');p.set.call(e,v);for(const t of['input','change'])e.dispatchEvent(new Event(t,{bubbles:true}))};
const work=async()=>{scan();for(let p=0;p<C.passes;p++){await each('button,[role=button],summary',e=>{e.focus&&e.focus();e.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}))});
  await each('input[type=checkbox],input[type=radio]',e=>e.click());
  await each('select',async e=>{const o=[...e.options].map(x=>x.value),s=[...document.querySelectorAll('select')].indexOf(e);for(const v of o){const q=document.querySelectorAll('select')[s];if(!q)break;fire(q,v);await wait(0);scan()}});
  await each('input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=color]),textarea',async e=>{const old=e.value,s=[...document.querySelectorAll('input,textarea')].indexOf(e);for(const v of[e.min,e.max,'','0','-1','999999999','abc',old]){if(v===undefined)continue;const q=document.querySelectorAll('input,textarea')[s];if(!q)break;fire(q,v);await wait(0);scan()}})}};
const go=async()=>{if(C.pre){try{(0,eval)(C.pre)}catch(x){E.add('--pre | '+x.message)}await wait(50)}
 const H=[...new Set(['',...[...document.querySelectorAll('a[href^="#"]')].map(a=>a.getAttribute('href')).filter(h=>h.length>1)])];
 for(const h of H){C.place=h||'начало';where=C.place;if(h){location.hash=h;await wait(30)}await work()}
 const out=JSON.stringify({n,sections:H.length,E:[...E],R:[...R]});document.body.innerHTML='';const p=document.createElement('pre');p.textContent='FUZZ<<'+out+'>>FUZZ';document.body.append(p)};
addEventListener('load',()=>setTimeout(go,300))})()</script>"""


def browser():
    """Путь к Edge или Chrome; None — не найден."""
    roots = [os.environ.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for tail in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
        for r in filter(None, roots):
            if (pathlib.Path(r) / tail).exists():
                return str(pathlib.Path(r) / tail)
    return next(filter(None, map(shutil.which, ("microsoft-edge", "google-chrome", "chromium"))), None)


def main():
    a = argparse.ArgumentParser(description="Прогон HTML-страницы без окна браузера")
    a.add_argument("page"); a.add_argument("--width", type=int, default=1300); a.add_argument("--passes", type=int, default=2)
    a.add_argument("--pre", default=""); a.add_argument("--foreign", default=""); a.add_argument("--skip", default="", help="регулярка: кнопки с такой надписью не нажимать"); a.add_argument("--limit", type=int, default=60, help="сколько находок печатать")
    a.add_argument("--max", type=int, default=400, help="сколько элементов одного вида нажимать в разделе"); a.add_argument("--timeout", type=int, default=600)
    o = a.parse_args(); page = pathlib.Path(o.page).resolve(); exe = browser()
    if not exe: print("нет Edge или Chrome"); return 2
    conf = json.dumps(dict(passes=o.passes, pre=o.pre, foreign=o.foreign, skip=o.skip, max=o.max), ensure_ascii=False).replace("</", "<\\/")
    src = page.read_text(encoding="utf-8"); js = JS.replace("__CONF__", conf)
    m = re.search(r"<head[^>]*>", src, re.I); src = src[:m.end()] + js + src[m.end():] if m else js + src
    tmp = page.with_name(f"_fuzz_{os.getpid()}.html"); prof = tempfile.mkdtemp(prefix="page_fuzz_")
    try:
        tmp.write_text(src, encoding="utf-8")
        r = subprocess.run([exe, "--headless=new", "--disable-gpu", "--user-data-dir=" + prof, f"--window-size={o.width},900", "--virtual-time-budget=100000000", "--dump-dom", tmp.as_uri()], capture_output=True, timeout=o.timeout)
    except subprocess.TimeoutExpired:
        print(f"страница не ответила за {o.timeout} с: уменьшите --passes или увеличьте --timeout"); return 2
    finally:
        tmp.unlink(missing_ok=True); shutil.rmtree(prof, ignore_errors=True)
    m = re.search(r"FUZZ&lt;&lt;(.*?)&gt;&gt;FUZZ", r.stdout.decode("utf-8", "replace"), re.S)
    if not m: print("прогон не дошёл до конца: страница ушла на другой адрес или зависла"); return 2
    d = json.loads(html.unescape(m.group(1))); L = [("ОШИБКА", x) for x in d["E"]] + [("НАХОДКА", f"{k} — {w}") for k, w in d["R"]]
    print(f"ширина {o.width}: разделов {d['sections']}, осмотров {d['n']}, ошибок {len(d['E'])}, находок {len(d['R'])}")
    for t, x in L[:o.limit]: print(t, x)
    if len(L) > o.limit: print(f"…и ещё {len(L) - o.limit} (--limit)")
    return 1 if L else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8"); sys.exit(main())
