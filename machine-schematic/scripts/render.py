"""PDF и снимки комплекта: python render.py ПАПКА [dpi]. Печатает scheme.html из ПАПКИ в scheme.pdf браузером Edge без окна (Windows),
затем, если есть PyMuPDF, рисует страницы в page_NN.png — их нужно просмотреть глазами. Ничего, кроме этих файлов, не пишет."""
import os
import subprocess
import sys


def main():
    """Код 1 — нет Edge или PDF не получился."""
    d = os.path.abspath(sys.argv[1])
    dpi = int(sys.argv[2]) if len(sys.argv) > 2 else 100
    edge = [p for p in (os.path.expandvars(v + r'\Microsoft\Edge\Application\msedge.exe') for v in ('%ProgramFiles(x86)%', '%ProgramFiles%')) if os.path.exists(p)]
    pdf = os.path.join(d, 'scheme.pdf')
    if not edge:
        sys.exit('Edge не найден: откройте scheme.html и напечатайте в PDF (A3, альбомная, без полей)')
    if os.path.exists(pdf):
        os.remove(pdf)
    subprocess.run([edge[0], '--headless=new', '--disable-gpu', '--no-pdf-header-footer', '--print-to-pdf=' + pdf, 'file:///' + os.path.join(d, 'scheme.html').replace('\\', '/')], timeout=120, capture_output=True)
    if not os.path.exists(pdf):
        sys.exit('PDF не создан')
    try:
        import pymupdf
    except ImportError:
        return print('->', pdf, '(PyMuPDF нет — снимков не будет)')
    with pymupdf.open(pdf) as f:
        for i, p in enumerate(f, 1):
            p.get_pixmap(dpi=dpi).save(os.path.join(d, f'page_{i:02}.png'))
        print('->', pdf, 'листов:', len(f))


if __name__ == '__main__':
    main()
