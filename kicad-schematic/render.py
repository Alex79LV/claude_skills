"""PDF схемы → PNG нарисованной части листа и поиск надписей, которые читаются плохо.

Запуск:  python render.py схема.pdf снимок.png [dpi]
Нужен pymupdf (выгрузка PDF — `kicad-cli sch export pdf`).

Что делает:
  1. обрезает лист по всем линиям и надписям внутри рамки (без рамки и штампа KiCad) и сохраняет PNG —
     его агент обязательно рассматривает глазами;
  2. печатает надписи не слева направо (вертикальные, вверх ногами);
  3. печатает пары надписей, чьи рамки пересекаются (налезают друг на друга).
Код выхода 0 — замечаний нет, 1 — есть (снимок сохраняется в любом случае).
"""
import sys

import pymupdf


def main():
    src, dst = sys.argv[1], sys.argv[2]
    dpi = int(sys.argv[3]) if len(sys.argv) > 3 else 150
    page = pymupdf.open(src)[0]
    w, h = page.rect.width, page.rect.height
    # Рамка листа KiCad — у краёв (6 %), штамп — в правом нижнем углу: их в обрезку и проверку не берём.
    inner = pymupdf.Rect(w * 0.06, h * 0.06, w * 0.94, h * 0.94)
    stamp = pymupdf.Rect(w * 0.5, h * 0.75, w, h)

    def on_sheet(r):
        return inner.contains(r) and not stamp.intersects(r)

    box = None
    for d in page.get_drawings():
        r = d["rect"]
        if r.width > w * 0.5 or r.height > h * 0.5:      # линии рамки
            continue
        if on_sheet(r):
            box = r if box is None else box | r

    spans = []
    for b in page.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            for s in line["spans"]:
                r = pymupdf.Rect(s["bbox"])
                if s["text"].strip() and on_sheet(r):
                    # KiCad кладёт каждую надпись в PDF дважды (рисунок и слой для поиска) — копию пропускаем.
                    key = (s["text"].strip(), round(r.x0), round(r.y0))
                    if any((t, round(q.x0), round(q.y0)) == key for t, q, _ in spans):
                        continue
                    spans.append((s["text"].strip(), r, line["dir"]))
                    box = r if box is None else box | r
    if box is None:
        raise SystemExit("на листе ничего не нарисовано")

    pix = page.get_pixmap(dpi=dpi, clip=(box + (-12, -12, 12, 12)) & page.rect)
    pix.save(dst)
    print(f"снимок {dst}: {pix.width}×{pix.height}")

    notes = []
    for text, _, d in spans:
        # Номера выводов (1–3 цифры) у вертикальных выводов KiCad всегда пишет вдоль вывода — это не ошибка.
        if text.isdigit() and len(text) <= 3:
            continue
        if (round(d[0], 3), round(d[1], 3)) != (1.0, 0.0):
            notes.append(f"НАПРАВЛЕНИЕ: «{text}» не слева направо (dir={d})")
    for i, (t1, r1, _) in enumerate(spans):
        for t2, r2, _ in spans[i + 1:]:
            ov = r1 & r2
            # Пересечение меньше 0,3 pt — касание соседних строк, не наложение.
            if not ov.is_empty and ov.width > 0.3 and ov.height > 0.3:
                notes.append(f"НАЛОЖЕНИЕ: «{t1}» и «{t2}»")
    print("\n".join(notes) if notes else "надписи: наложений и перевёрнутых нет")
    return 1 if notes else 0


if __name__ == "__main__":
    sys.exit(main())
