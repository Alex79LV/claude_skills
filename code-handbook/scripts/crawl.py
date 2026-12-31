# -*- coding: utf-8 -*-
"""Обход всех экранов справочника без окна браузера. ЧИТАЕТ index.html; рядом на время создаёт копию и удаляет её.

Запуск: python -I -X utf8 crawl.py index.html [--width 1300]     Код возврата 1 — есть находки.
На каждом экране (оба языка): ошибки сценариев, «undefined/NaN/null», русский текст в английской версии, ссылки в никуда,
вылет за ширину, а на схемах — текст шире узла, подпись на чужом узле или на другой подписи, линия сквозь чужой узел.
"""
import html, json, os, pathlib, re, shutil, subprocess, sys, tempfile

JS = r"""
const R=new Map(),add=(k,w)=>{if(!R.has(k))R.set(k,w)};let where='';
addEventListener('error',e=>add('ошибка: '+e.message+' @'+e.lineno,where));addEventListener('unhandledrejection',e=>add('promise: '+e.reason,where));
const wait=t=>new Promise(r=>setTimeout(r,t)),box=e=>e.getBoundingClientRect(),hit=(a,b,m)=>a.left<b.right-m&&a.right>b.left+m&&a.top<b.bottom-m&&a.bottom>b.top+m;
/* Слова null и undefined встречаются в самих текстах (память, компоновка), поэтому ошибкой считается только узел, целиком из них состоящий */
function junk(m){const w=document.createTreeWalker(m,4);while(w.nextNode()){const t=w.currentNode.data.trim();if(/^(null|undefined|NaN)+$|\bNaN\b|\[object |\{\{|undefined[/%]|[ №]undefined$/.test(t))add('текст: '+t.slice(0,80),where)}}
function look(){const m=document.getElementById('main'),x=m.innerText;
 if(m.children.length<1)add('пустой экран',where);
 junk(m);
 if(lang==='en'){const z=x.match(/[^\n]{0,30}[а-яё]{3,}[^\n]{0,30}/i);if(z)add('русский текст: '+z[0],where)}
 const w=document.documentElement;if(w.scrollWidth>innerWidth+1){const b=[...m.querySelectorAll('*')].find(e=>box(e).right>innerWidth+1&&!e.closest('.dia,.wrap,pre,table'));add('ширина '+w.scrollWidth+': '+(b?b.tagName+'.'+(b.getAttribute('class')||'')+' '+b.textContent.slice(0,40):'?'),where)}
 for(const a of m.querySelectorAll('a[href^="#/"]'))links.add(a.getAttribute('href'));
 for(const g of m.querySelectorAll('.dia svg')){const N=[...g.querySelectorAll('.node')].map(n=>[n,n.querySelector('rect.b')]).filter(n=>n[1]).map(([n,r])=>({n,r:box(r),t:[...n.querySelectorAll('text')].map(box)}));
  for(const n of N)for(const t of n.t)if(t.width&&(t.left<n.r.left-1||t.right>n.r.right+1||t.top<n.r.top-1||t.bottom>n.r.bottom+2))add('текст вылез из узла: '+n.n.textContent,where);
  const Lb=[...g.querySelectorAll('.lab')].map(l=>({l,r:box(l.querySelector('rect'))}));
  for(const a of Lb){for(const n of N)if(hit(a.r,n.r,1.5))add('подпись «'+a.l.textContent+'» на узле «'+n.n.textContent+'»',where);for(const b of Lb)if(a!==b&&hit(a.r,b.r,1))add('подписи накладываются: «'+a.l.textContent+'» и «'+b.l.textContent+'»',where)}
  if(Lb.length||g.closest('section'))for(const p of g.querySelectorAll('path.edge')){const len=p.getTotalLength(),M=p.getScreenCTM();for(const n of N){let c=0;for(let i=0;i<=60;i++){const q=p.getPointAtLength(len*(.06+.88*i/60)).matrixTransform(M);if(q.x>n.r.left+3&&q.x<n.r.right-3&&q.y>n.r.top+3&&q.y<n.r.bottom-3)c++}if(c>1)add('линия сквозь узел «'+n.n.textContent+'»',where)}}}}
const links=new Set();
addEventListener('load',()=>setTimeout(async()=>{let n=0;try{for(const lg of['ru','en']){if(lang!==lg){lang=lg;relabel()}
 const P=['#/','#/kmap','#/fn','#/structs','#/tree','#/gloss',...D.tables.map(t=>'#/ops/'+t.id),...(Object.keys(LABS).length?['#/labs']:[]),'#/quiz','#/about',...Object.keys(LABS).map(k=>'#/labs/'+k),...[...new Set(D.files.map(modOf))].map(k=>'#/kmap/'+k.replaceAll('/','~'))];
 for(const c of D.sections){P.push('#/quiz/'+c.id,...['dias','structs','files'].map(t=>`#/s/${c.id}/${t}`),...c.topics.map(t=>`#/s/${c.id}/${t.id}`),...(c.flows||[]).map(f=>`#/s/${c.id}/flows/${f.id}`))}
 for(let i=0;i<D.funcs.length;i+=137)P.push('#/fn/'+i);for(let i=0;i<D.structs.length;i+=61)P.push('#/structs/'+i);
 for(const p of P){where=lg+' '+p;location.hash=p;route();n++;look();
  if(p.includes('/dias')||p==='#/'||p.includes('/kmap')||p==='#/structs')for(const e of [...document.querySelectorAll('#main .node')].slice(0,60)){where=lg+' '+p+' → '+e.textContent.slice(0,24);const h0=location.hash;e.dispatchEvent(new MouseEvent('click',{bubbles:true}));junk(document.getElementById('main'));if(location.hash!==h0){location.hash=h0;route();break}}
  if(p.includes('/flows/')){const b=[...document.querySelectorAll('#main .sticky button')];for(let i=0;i<20;i++)b[2].click();if(!b[2].disabled)add('сценарий не дошёл до конца',where)}
  if(n%25===0)await wait(0)}}
 for(const l of links){const a=decodeURIComponent(l.slice(2)).split('/');let ok=VIEWS[a[0]]!==undefined;if(a[0]==='fn'&&a[1])ok=!!D.funcs[a[1]];if(a[0]==='structs'&&a[1])ok=!!D.structs[a[1]];if(a[0]==='tree'&&a[1])ok=!!D.tree[a.slice(1).join('/')];if(a[0]==='s'){const c=D.sections.find(c=>c.id===a[1]);ok=!!c&&(!a[2]||['topics','dias','flows','structs','files'].includes(a[2])||c.topics.some(t=>t.id===a[2]))}if(!ok)add('ссылка в никуда: '+l,'')}
 }catch(e){add('обход прерван: '+e.message,where)}
 const p=document.createElement('pre');p.textContent='CRAWL<<'+JSON.stringify({n,l:links.size,R:[...R]})+'>>CRAWL';document.body.replaceChildren(p)},200));
"""

page = pathlib.Path(sys.argv[1]).resolve()
width = sys.argv[sys.argv.index('--width') + 1] if '--width' in sys.argv else '1300'
exe = next((p for r in ('ProgramFiles(x86)', 'ProgramFiles') for p in [os.path.join(os.environ.get(r, ''), 'Microsoft/Edge/Application/msedge.exe')] if os.path.isfile(p)), None) or sys.exit('нет Edge')
src = page.read_text(encoding='utf-8')
i = src.rindex('</body>')
tmp = page.with_name('_crawl_%d.html' % os.getpid())
prof = tempfile.mkdtemp(prefix='crawl_')
try:
    tmp.write_text(src[:i] + '<script>{' + JS + '}</script>' + src[i:]     # свой блок: имена не столкнутся со страницей
                   , encoding='utf-8')
    r = subprocess.run([exe, '--headless=new', '--disable-gpu', '--disable-ipc-flooding-protection',
                        '--user-data-dir=' + prof, '--window-size=%s,900' % width,
                        '--virtual-time-budget=90000000', '--dump-dom', tmp.as_uri()], capture_output=True, timeout=570)
finally:
    tmp.unlink(missing_ok=True)
    shutil.rmtree(prof, ignore_errors=True)
m = re.search(r'CRAWL&lt;&lt;(.*?)&gt;&gt;CRAWL', r.stdout.decode('utf-8', 'replace'), re.S)
if not m:
    sys.exit('обход не дошёл до конца')
d = json.loads(html.unescape(m.group(1)))
print('ширина %s: экранов %d, ссылок %d, находок %d' % (width, d['n'], d['l'], len(d['R'])))
for k, w in d['R'][:80]:
    print(' ', k, '—', w)
sys.exit(bool(d['R']))
