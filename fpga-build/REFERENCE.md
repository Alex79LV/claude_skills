# Справка к сборке и прошивке

## Пути на этом компьютере

| Что | Где |
|---|---|
| Quartus Prime Lite 25.1 | `C:\altera_lite\25.1std\quartus\bin64\` (`quartus_sh`, `quartus_map`, `quartus_sta`, `quartus_pgm`, `quartus_cpf`, `jtagconfig`) |
| Platform Designer | `C:\altera_lite\25.1std\quartus\sopc_builder\bin\` (`qsys-generate`, `qsys-script`) |
| Старый Quartus 13.1 (для старых проектов и ModelSim ASE) | `C:\altera\13.1\` |

Quartus 25.1 Lite поддерживает MAX 10, Cyclone IV, Cyclone V, Cyclone 10 LP. Cyclone II и старше —
только Quartus 13.0sp1 и раньше (такие проекты из примеров перед сборкой переносят на поддерживаемую
микросхему).

## Прошивка по платам

| Плата | В ПЛИС (до выключения) | Во флеш (сохраняется) |
|---|---|---|
| DE10-Lite (MAX 10) | `quartus_pgm -m jtag -c "USB-Blaster [USB-0]" -o "p;output_files/top.sof"` | `quartus_pgm -m jtag -c "USB-Blaster [USB-0]" -o "pv;output_files/top.pof"` — внутренняя флеш |
| DE1-SoC (Cyclone V SoC) | `quartus_pgm -m jtag -c 1 -o "p;output_files/top.sof@2"` — ПЛИС второй в цепочке после HPS | EPCS128 через `.jic`: `quartus_cpf -c -d epcs128 -s 5csema5 top.sof top.jic`, затем загрузчик флеш `sfl_enhanced_01_02d120dd.sof@2` и `-o "p;top.jic@2"` (команды из `demo_batch` Terasic). Флеш используется только при MSEL = AS (10010) |

`-c` — имя кабеля из `jtagconfig` или его номер (`-c 1`). У DE1-SoC перед прошивкой ПЛИС из Quartus
переключатель MSEL (SW10) должен стоять в режиме, допускающем JTAG; конфигурация из Linux — отдельная
история (MSEL 01010/00000).

## JTAG

- `jtagconfig` → «No JTAG hardware available»: плата не подключена, не включена, нет драйвера
  USB-Blaster (в `C:\altera_lite\25.1std\quartus\drivers\`: `usb-blaster` — DE10-Lite, DE0-Nano и
  внешние USB-Blaster; `usb-blaster-ii` — встроенный в DE1-SoC; есть и `usb-blaster-iii`), или кабель
  только для зарядки.
- «JTAG chain broken» — повторить `jtagconfig --enum`; переподключить USB.
- Пока открыт Control Panel Terasic или Programmer в GUI, `quartus_pgm` может не получить кабель.
- Микросхема в цепочке не та, что в `.sof` — пересобрать под нужную `DEVICE` или выбрать позицию `@N`.

## Шаблон `.sdc`

```tcl
create_clock -name CLK50 -period 20.000 [get_ports MAX10_CLK1_50]   ;# каждый внешний такт
derive_pll_clocks                                                    ;# такты с выходов PLL
derive_clock_uncertainty

# асинхронные между собой домены (если есть)
# set_clock_groups -asynchronous -group {CLK50} -group {ADC_CLK_10}

# медленные интерфейсы из логики: кнопки, светодиоды, SPI/I2C на единицах МГц
set_false_path -from [get_ports {KEY[*] SW[*]}]
set_false_path -to   [get_ports {LEDR[*] HEX*}]

# быстрые синхронные интерфейсы (SDRAM, внешние АЦП) — задержки по даташиту:
# set_output_delay -clock ... -max <tSU> [get_ports ...]
# set_input_delay  -clock ... -max <tCO> [get_ports ...]
```

## Худший путь

```
quartus_sta top -c top --do_report_timing
```

печатает худший путь Setup (`From Node`, `To Node`, запас) — проверено на `de10lite/01_stopwatch`;
подробнее — в `quartus_sta -t` скрипт с `report_timing -setup -npaths 5 -detail full_path`. Смотреть: откуда и
куда путь, сколько уровней логики, есть ли умножение, деление, длинные сумматоры. Лечение — регистр
посередине (конвейер), упрощение логики, понижение частоты или правильные ограничения (`set_false_path`
или `set_multicycle_path` только там, где путь действительно не однотактный).

## Предупреждения сборки, ожидаемые для шаблона со всеми портами платы

13024/13410 (выходы постоянно 0/1), 21074 (входы не используются), 169064 (выводы без управления
выходом), 15714 (неполные назначения ввода-вывода), 169177 (требования к интерфейсам 3,3 В по AN 447).
Сами по себе не ошибки; смысл имеют только если в списке оказался сигнал, который должен работать.
Значения остальных кодов — в навыке `verilog-review` (`RULES.md`).

## Подвохи

- `.qsf` без перевода строки в конце: дописанная `echo ... >> top.qsf` строка склеивается
  с последней — Error 125048. Сначала перевод строки.
- Инициализация памяти на MAX 10 требует режима конфигурации «Single Uncompressed Image with Memory
  Initialization», иначе Error 14703.
- Прошивка из Platform Designer: после изменения `.qsys` — `qsys-generate`, затем полная сборка;
  старый `.sof` в `output_files` не обновится сам.
- Сборка оставляет `db/`, `incremental_db/` и отчёты — в git их не кладут (`.gitignore` проекта).
