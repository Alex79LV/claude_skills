"""Замер жизни панели: как часто ПЛК видит новый счётчик и на каком экране паузы длинные. ТОЛЬКО ЧИТАЕТ ПЛК (Modbus TCP, функция 03).

Запуск: python -X utf8 life_log.py IP_ПЛК D_СЧЁТЧИКА [--screen D_ЭКРАНА] [--sec 120] [--limit 2.0]
D_СЧЁТЧИКА — номер регистра D, куда панель пишет счётчик жизни; D_ЭКРАНА — регистр с номером экрана (блок управления панели),
без него паузы не делятся по экранам. --limit — предел ПЛК в секундах: паузы длиннее 3/4 предела печатаются сразу.
Код выхода 1 — самая длинная пауза больше 2/3 предела (запас мал) или счётчик не менялся.
"""
import argparse
import socket
import statistics
import struct
import sys
import time

p = argparse.ArgumentParser(description='Паузы счётчика жизни панели в ПЛК Delta AS (только чтение)')
p.add_argument('ip')
p.add_argument('life', type=int)
p.add_argument('--screen', type=int)
p.add_argument('--sec', type=float, default=120)
p.add_argument('--limit', type=float, default=2.0)
a = p.parse_args()


def read(s, addr):
    """Одно слово D<addr>. OSError — обрыв или исключение Modbus."""
    s.sendall(struct.pack('>HHHBBHH', 1, 0, 6, 1, 3, addr, 1))
    b = b''
    while len(b) < 11:
        x = s.recv(64)
        if not x:
            raise OSError('ПЛК закрыл соединение')
        b += x
        if len(b) > 8 and b[7] & 0x80:
            raise OSError(f'исключение Modbus {b[8]}')
    return b[9] << 8 | b[10]


gaps = {}
with socket.create_connection((a.ip, 502), timeout=2) as s:
    screen = lambda: read(s, a.screen) if a.screen is not None else '-'      # noqa: E731
    end, life, at, scr = time.monotonic() + a.sec, read(s, a.life), None, screen()
    while time.monotonic() < end:
        v, sc = read(s, a.life), screen()
        now = time.monotonic()
        if v != life:                                        # панель жива, только когда число МЕНЯЕТСЯ
            if at is not None:
                gaps.setdefault(sc, []).append(now - at)
                if now - at > 0.75 * a.limit:
                    print(f'{time.strftime("%H:%M:%S")} экран {sc}: пауза {now - at:.2f} с')
            life, at = v, now
        time.sleep(0.02)
    if at is not None and time.monotonic() - at > a.limit:    # счётчик встал в середине замера: последней смены уже не будет
        gaps.setdefault(sc, []).append(time.monotonic() - at)
for k, g in sorted(gaps.items(), key=str):
    print(f'экран {k}: смен {len(g)}, обычно {statistics.median(g):.2f} с, самая длинная {max(g):.2f} с')
worst = max((max(g) for g in gaps.values()), default=None)
if worst is None:
    sys.exit('счётчик жизни не менялся: не тот регистр или панель не пишет')
print(f'итог: {worst:.2f} с при пределе {a.limit:.1f} с')
sys.exit(worst > a.limit * 2 / 3)
