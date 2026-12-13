"""Один самодостаточный exe для Windows из HTML-страницы со скриптами (папка с index.html, css, js, картинками).

Что делает: зашивает все файлы папки (с подпапками) ресурсами в маленькую программу на C# и собирает её
встроенным в Windows компилятором .NET Framework 4 (csc.exe) — ставить ничего не нужно. Запущенный exe выкладывает
файлы во временную папку пользователя %TEMP%\\<имя>\\ (каждый раз заново) и открывает стартовую страницу браузером по
умолчанию. Окна у exe нет; при ошибке — сообщение (русский и английский).

Запуск:
  python make_html_exe.py ПАПКА ВЫХОД.exe [--start index.html] [--temp ИМЯ_ПАПКИ] [--title "Название"]
                          [--skip .md,.py] [--icon значок.ico]
ЧИТАЕТ файлы папки; ПИШЕТ exe и временный .cs (во временной папке, удаляется). Сеть не нужна.
Ошибки: нет компилятора, нет стартовой страницы, ошибка компиляции — выход с причиной.
"""
import argparse
import datetime
import os
import subprocess
import sys
import tempfile

# Компилятор .NET Framework 4 есть в каждой Windows 10/11; 64-битный, иначе 32-битный.
CSC_CANDIDATES = [r'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe',
                  r'C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe']

# Программа exe (синтаксис C# 5). Ресурс «f:путь/в/папке» — один файл страницы.
CS = r'''
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("{title}")]
[assembly: AssemblyDescription("{title}, files of {stamp}")]

static class Program
{
    // Выкладывает зашитые файлы во %TEMP%\{dir} и открывает стартовую страницу браузером по умолчанию.
    [STAThread]
    static void Main()
    {
        try
        {
            Assembly asm = Assembly.GetExecutingAssembly();
            string dir = Path.Combine(Path.GetTempPath(), "{dir}");
            foreach (string name in asm.GetManifestResourceNames())
            {
                if (!name.StartsWith("f:")) continue;
                string path = Path.Combine(dir, name.Substring(2).Replace('/', Path.DirectorySeparatorChar));
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                using (Stream src = asm.GetManifestResourceStream(name))
                using (FileStream dst = File.Create(path))
                {
                    src.CopyTo(dst);
                }
            }
            ProcessStartInfo psi = new ProcessStartInfo(Path.Combine(dir, "{start}"));
            psi.UseShellExecute = true;
            Process.Start(psi);
        }
        catch (Exception e)
        {
            MessageBox.Show("Не удалось открыть страницу / Cannot open the page:\n" + e.Message,
                            "{title}", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
'''


def collect(folder, skip):
    """Список (полный путь, путь в папке через '/') всех файлов папки, кроме расширений из skip."""
    out = []
    for root, _dirs, files in os.walk(folder):
        for f in sorted(files):
            if os.path.splitext(f)[1].lower() in skip:
                continue
            full = os.path.join(root, f)
            out.append((full, os.path.relpath(full, folder).replace(os.sep, '/')))
    return out


def build(folder, out, start, tmpdir, title, skip, icon):
    """Собирает exe; печатает размер и число файлов. Ошибка — SystemExit с причиной."""
    csc = next((c for c in CSC_CANDIDATES if os.path.isfile(c)), None)
    if not csc:
        raise SystemExit('нет компилятора .NET Framework 4 (csc.exe) в C:\\Windows\\Microsoft.NET')
    files = collect(folder, skip)
    names = [n for _, n in files]
    if start not in names:
        raise SystemExit(f'нет стартовой страницы {start} в {folder}')
    for bad in ('"', '\\'):                          # подставляются в строки C# без экранирования
        if bad in title + tmpdir + start:
            raise SystemExit('в --title, --temp и --start не должно быть кавычек и обратных слешей')
    stamp = datetime.datetime.fromtimestamp(max(os.path.getmtime(p) for p, _ in files)).strftime('%d.%m.%Y %H:%M')
    with tempfile.TemporaryDirectory() as tmp:
        cs = os.path.join(tmp, 'Page.cs')
        with open(cs, 'w', encoding='utf-8-sig') as f:    # BOM: csc читает кириллицу в строках как UTF-8
            f.write(CS.replace('{dir}', tmpdir).replace('{title}', title)
                    .replace('{start}', start).replace('{stamp}', stamp))
        cmd = [csc, '/nologo', '/target:winexe', '/optimize+', f'/out:{out}',
               '/reference:System.Windows.Forms.dll']
        if icon:
            cmd.append(f'/win32icon:{icon}')
        cmd += [f'/resource:{p},f:{n}' for p, n in files] + [cs]
        r = subprocess.run(cmd, capture_output=True, text=True, encoding='cp866', errors='replace')
        if r.returncode:
            raise SystemExit('csc: ' + r.stdout + r.stderr)
    print('->', out, os.path.getsize(out), 'байт; файлов', len(files), '; от', stamp)


def main():
    ap = argparse.ArgumentParser(description='HTML-страница в один exe для Windows')
    ap.add_argument('folder')
    ap.add_argument('out')
    ap.add_argument('--start', default='index.html', help='стартовая страница в папке')
    ap.add_argument('--temp', help='имя папки во %%TEMP%% (по умолчанию — имя exe)')
    ap.add_argument('--title', help='название в свойствах exe и в окне ошибки')
    ap.add_argument('--skip', default='', help='расширения, которые не зашивать, через запятую: .md,.py')
    ap.add_argument('--icon', help='значок .ico')
    a = ap.parse_args()
    base = os.path.splitext(os.path.basename(a.out))[0]
    skip = {s.strip().lower() for s in a.skip.split(',') if s.strip()}
    build(os.path.abspath(a.folder), os.path.abspath(a.out), a.start, a.temp or base, a.title or base, skip, a.icon)


if __name__ == '__main__':
    sys.exit(main())
