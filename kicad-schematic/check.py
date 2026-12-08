"""Полная проверка листа KiCad: ERC → нетлист → сверка с заданием → PDF → снимок PNG и надписи.

Запуск:  python check.py <задание.py> <лист.kicad_sch>
Результаты кладутся рядом с листом: erc.rpt, net.xml, <лист>.pdf, view.png.

Итог «ПРОШЛО» только если одновременно:
  * в ERC нет ошибок и нет предупреждений, кроме библиотечных (lib_symbol_issues, footprint_link_issues —
    это ненастроенные общие таблицы библиотек KiCad на ПК, а не ошибка схемы; печатается их число);
  * netcheck: разбиение выводов на цепи и имена цепей совпадают с заданием;
  * render: нет наложенных и перевёрнутых надписей.
Снимок view.png после этого всё равно рассматривается глазами: скрипт не видит, как надпись налезла на провод.

kicad-cli ищется в C:\\Program Files\\KiCad\\<версия>\\bin и %LOCALAPPDATA%\\Programs\\KiCad\\<версия>\\bin
(берётся самая новая) или в PATH.
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import netcheck  # noqa: E402
import render  # noqa: E402

LIB_WARN = ("lib_symbol_issues", "footprint_link_issues")


def kicad_cli() -> str:
    """Путь к kicad-cli: самая новая версия KiCad из известных папок установки, иначе из PATH.

    Смотрит две папки: C:\\Program Files\\KiCad (установка для всех пользователей) и
    %LOCALAPPDATA%\\Programs\\KiCad (установка «только для меня» — её делает установщик с ключом
    /currentuser, когда прав администратора нет). Версию берёт из имени папки (10.0 > 9.0).
    Ошибка SystemExit — если kicad-cli нет ни там, ни в PATH.
    """
    import os
    roots = [Path(r"C:\Program Files\KiCad")]
    if os.environ.get("LOCALAPPDATA"):
        roots.append(Path(os.environ["LOCALAPPDATA"]) / "Programs" / "KiCad")
    found = sorted((p for r in roots for p in r.glob(r"*\bin\kicad-cli.exe")),
                   key=lambda p: [int(x) for x in re.findall(r"\d+", p.parent.parent.name)] or [0])
    if found:
        return str(found[-1])
    path = shutil.which("kicad-cli")
    if not path:
        raise SystemExit("kicad-cli не найден: установите KiCad 8+ или добавьте его bin в PATH")
    return path


def run(args):
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode not in (0, 5):   # 5 — ERC нашёл нарушения при --exit-code-violations; здесь не используем
        print(r.stdout, r.stderr)
        raise SystemExit(f"ошибка: {' '.join(map(str, args[:3]))} → код {r.returncode}")
    return r


def erc(cli, sch: Path) -> bool:
    """ERC по всем уровням; печатает всё, кроме библиотечных предупреждений. True — чисто."""
    rpt = sch.parent / "erc.rpt"
    run([cli, "sch", "erc", "--severity-all", "-o", str(rpt), str(sch)])
    items, cur = [], None
    for line in rpt.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\[(\w+)\]: (.*)", line)
        if m:
            cur = {"type": m.group(1), "text": m.group(2), "sev": "", "where": []}
            items.append(cur)
        elif cur and line.strip().startswith("; "):
            cur["sev"] = line.strip()[2:]
        elif cur and line.strip().startswith("@("):
            cur["where"].append(line.strip())
    lib = [i for i in items if i["type"] in LIB_WARN]
    real = [i for i in items if i["type"] not in LIB_WARN]
    for i in real:
        print(f"ERC {i['sev']}: [{i['type']}] {i['text']} {' | '.join(i['where'])}")
    if lib:
        print(f"ERC: библиотечных предупреждений {len(lib)} (нет общих таблиц библиотек KiCad — не ошибка схемы)")
    print(f"ERC: нарушений схемы {len(real)}")
    return not real


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    spec, sch = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    cli = kicad_cli()
    ok = erc(cli, sch)

    net = sch.parent / "net.xml"
    run([cli, "sch", "export", "netlist", "--format", "kicadxml", "-o", str(net), str(sch)])
    sys.argv = ["netcheck", str(spec), str(net)]
    ok = netcheck.main() == 0 and ok

    pdf = sch.with_suffix(".pdf")
    run([cli, "sch", "export", "pdf", "-o", str(pdf), str(sch)])
    sys.argv = ["render", str(pdf), str(sch.parent / "view.png")]
    ok = render.main() == 0 and ok

    print("ПРОШЛО — теперь рассмотреть view.png" if ok else "НЕ ПРОШЛО")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
