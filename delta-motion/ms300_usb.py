# -*- coding: utf-8 -*-
"""Частотник Delta MS300 по USB без VFDSoft: найти порт, прочитать все параметры, сравнить, записать один параметр.

Связь (проверено на трёх MS300, 2026-12-15): USB привода — виртуальный COM, VID 0483 PID 5740; Modbus ASCII, станция 1,
скорость порта не важна. Адрес параметра GG-NN = GG * 256 + NN. У каждого привода свой серийный номер USB и свой COM.

Команды:
  python ms300_usb.py ports                              порты приводов и их серийные номера
  python ms300_usb.py dump COM8 X.csv                    ЧИТАЕТ все параметры в CSV «параметр;значение» (Modbus 03)
  python ms300_usb.py watch COM8 5                       ЧИТАЕТ 5 с задание частоты: «дрожит» — задаёт ручка или аналог
  python ms300_usb.py write COM8 01-10 59900 1060 500 1600
        ПИШЕТ В ПРИВОД (Modbus 06) один параметр: прежнее значение, новое, нижний и верхний предел нового.
        Только после согласия пользователя. Отказ, если привод не стоит или прежнее значение другое (не тот привод).
Значения целые, без десятичной точки: 10,60 Гц = 1060. Параметры 00-07 и 00-08 (пароль защиты) не читаются и не пишутся.
Нужен pyserial. Ошибка или отказ — код выхода 1.
"""
import sys
import time

SECRET = ('00-07', '00-08')


def addr(par):
    """'01-10' → адрес Modbus."""
    return int(par[:2]) << 8 | int(par[3:])


def frame(*b):
    """Кадр Modbus ASCII станции 1: байты + LRC (дополнение суммы до нуля)."""
    b = bytes((1,) + b)
    return b':' + (b + bytes((-sum(b) & 255,))).hex().upper().encode() + b'\r\n'


def ask(s, *b):
    """Запрос с тремя попытками → байты ответа без LRC. IOError — верного ответа нет."""
    for _ in range(3):
        s.reset_input_buffer()
        s.write(frame(*b))
        r = s.read_until(b'\r\n').strip()
        try:
            d = bytes.fromhex(r[1:].decode())
        except ValueError:
            continue
        if r[:1] == b':' and len(d) >= 4 and sum(d) & 255 == 0 and d[1] & 0x7F == b[0]:
            return d[:-1]
    raise IOError('нет верного ответа')


def read(s, a):
    """Слово по адресу a; None — привод ответил исключением (такого параметра нет)."""
    d = ask(s, 3, a >> 8, a & 255, 0, 1)
    return None if d[1] & 0x80 else d[3] << 8 | d[4]


def dump(s, path):
    rows = []
    for g in range(15):
        for n in range(100):
            par = f'{g:02d}-{n:02d}'
            v = None if par in SECRET else read(s, addr(par))
            if v is not None:
                rows.append(f'{par};{v}\n')
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        f.write('параметр;значение\n' + ''.join(rows))
    print('прочитано', len(rows), '->', path)


def write(s, par, old, new, lo, hi):
    """ПИШЕТ один параметр стоящего привода и перечитывает его."""
    if par in SECRET or not lo <= new <= hi:
        sys.exit(f'{par} = {new} запрещено (пределы {lo}…{hi})')
    a = addr(par)
    st, out, cur = read(s, 0x2101), read(s, 0x2103), read(s, a)
    print(f'состояние {st:04X}, выход {out / 100} Гц, {par} = {cur}')
    if st & 3 or out:
        sys.exit('привод не стоит — запись отменена')
    if cur != old:
        sys.exit(f'ожидалось {old} — другой привод или уже изменено, запись отменена')
    if ask(s, 6, a >> 8, a & 255, new >> 8, new & 255)[1] & 0x80:
        sys.exit('привод отказал в записи')
    now = read(s, a)
    print(f'{par} после записи {now}')
    if now != new:
        sys.exit('НЕ ПОДТВЕРДИЛОСЬ')


def main():
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == 'ports':
        import serial.tools.list_ports
        for p in serial.tools.list_ports.comports():
            if (p.vid, p.pid) == (0x0483, 0x5740):      # общий номер STM32: другой прибор с ним возможен
                print(p.device, p.serial_number)
        return
    import serial
    with serial.Serial(a[1], 9600, timeout=1, write_timeout=1) as s:
        if a[0] == 'dump':
            dump(s, a[2])
        elif a[0] == 'watch':
            seen, t = set(), time.time()
            while time.time() - t < float(a[2]):
                seen.add(read(s, 0x2102))
            print('задание, 0,01 Гц:', sorted(seen))
        elif a[0] == 'write':
            write(s, a[2], *map(int, a[3:7]))
        else:
            sys.exit(__doc__)


if __name__ == '__main__':
    main()
