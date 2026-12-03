# Logisim-evolution: файл .circ и командная строка

Проверено 29.11.2026 на Logisim-evolution 5.0.0 и тестовом полусумматоре.

## Командная строка

| Задача | Команда |
|---|---|
| версия | `logisim-evolution.exe -v` |
| таблица истинности | `logisim-evolution.exe --tty table файл.circ` |
| тестовые векторы | `logisim-evolution.exe -w <схема> векторы.txt файл.circ` |
| другая главная схема | `--toplevel-circuit <имя>` |
| старый файл Logisim → текущий формат | `-n старый.circ новый.circ` |
| HDL для платы (нужна привязка) | `-f файл.circ <схема> TERASIC_DE10_LITE HDLONLY` |
| загрузить образ в ROM/RAM (с `--tty`) | `-l образ.txt [метка]` |

Полный список — `logisim-evolution.exe -h` (вывод на английском). Список плат — 31 файл
`resources/logisim/boards/*.xml` внутри `app\logisim-evolution-5.0.0-all.jar`; из ваших:
`TERASIC_DE10_LITE`, `TERASIC_DE0_NANO`, `TERASIC_DE1_SOC`.

## Тестовые векторы

```
# строки с # — комментарии
A B S C
0 0 0 0
0 1 1 0
1 0 1 0
1 1 0 1
```

Заголовок — метки выводов схемы (входы и выходы в любом порядке), значения через пробел.
Для многобитных выводов — значение нужной разрядности. `x` допустим как «не важно» на выходах;
на **входах `x` не ставить** — схема получает неопределённое значение, выходы становятся `E`, и вектор
проваливается. Результат: `Passed: N, Failed: M`, для каждого провала — `Error on test vector K:` и
`<выход> = <получено> (expected <ожидалось>)`. Код возврата программы 0 и при провалах.

## Устройство .circ (XML)

```xml
<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<project source="5.0.0" version="1.0">
  This file is intended to be loaded by Logisim-evolution v5.0.0(https://github.com/logisim-evolution/).
  <lib desc="#Wiring" name="0"/>
  <lib desc="#Gates" name="1"/>
  <main name="half_adder"/>
  <circuit name="half_adder">
    <a name="circuit" val="half_adder"/>
    <comp lib="0" loc="(100,100)" name="Pin"><a name="label" val="A"/></comp>
    <comp lib="1" loc="(300,120)" name="XOR Gate"/>
    <comp lib="0" loc="(400,120)" name="Pin">
      <a name="facing" val="west"/><a name="output" val="true"/><a name="label" val="S"/>
    </comp>
    <wire from="(100,100)" to="(240,100)"/>
  </circuit>
</project>
```

- `lib` — номер библиотеки из `<lib name=…>`: `#Wiring` (Pin, Splitter, Clock, Constant), `#Gates`
  (AND Gate, OR Gate, XOR Gate, NOT Gate …), есть ещё `#Plexers`, `#Arithmetic`, `#Memory`, `#I/O`.
  Подсхема — `comp` без `lib` с `name` = имя `circuit`.
- `loc` — точка привязки компонента. У вентиля это **выход**; вход — `Pin` с выходом справа
  (по умолчанию `facing` east), выход — `Pin` с `output=true` и `facing=west` (точка привязки слева).
- Разрядность — атрибут `width` у Pin и у компонента.
- Провод — отрезок `wire from=… to=…` только по горизонтали или вертикали, координаты кратны 10.
  Провод соединяется с компонентом в точке его вывода и с другим проводом — в концах или когда
  конец одного лежит на другом (Т-образное соединение).

Проверенная геометрия вентилей по умолчанию (2 входа, направление на восток, выход в `loc` = (x, y)):

| Вентиль | Входы |
|---|---|
| AND Gate | (x − 50, y − 20) и (x − 50, y + 20) |
| XOR Gate | (x − 60, y − 20) и (x − 60, y + 20) |

Для других вентилей и размеров проверяй сразу таблицей (шаг 2): недошедший провод даёт на выходе
`E` или `U`. Скрипт `circ_info.py` считает «одиночные концы» проводов — это места, куда смотреть,
а не обязательно ошибки (входы вентилей не совпадают с точкой привязки компонента).
