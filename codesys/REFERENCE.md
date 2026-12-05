# Справка: CoDeSys 2.3 / CODESYS V3

Руководства (страница = страница файла PDF) в `%USERPROFILE%\OneDrive\Desktop\TECH\Codesys manuals`:
`[CoDeSys UM]` — `codesys_eng.pdf` (CoDeSys 2.3, 2010, англ.); то же по-русски — `Cds23_Manual_v2.8.pdf`;
визуализация — `Cds23_Visu_v1.7.pdf`, `The CoDeSys Visualization.pdf`; OPC — `Cds23_OpcManual.pdf`;
первые шаги — `Cds23_FirstSteps.pdf` (скан).
`[OWEN RP]` — `Plc110_160_rp_v1.9.pdf` (ОВЕН ПЛК110/160, 2010); `Plc63_73_rp_v1.4.pdf` (ПЛК63/73 с ЖКИ);
конфигурация ПЛК: `Plc100_15x_PlcConfiguration_v25.pdf` (ПЛК100/150/154), `Plc1xx_PlcConfiguration_v2.0.pdf`.
Русский текст этих PDF извлекается только `pdftotext -enc UTF-8` без `-layout`.
Книга по CODESYS V3 (ООП, указатели, машины состояний, аварии, HMI): `TECH\PLC\Mastering PLC
Programming… 2023.pdf`; МЭК 61131-3 на CoDeSys: `TECH\PLC\Programmable Logic Controllers A Practical
Approach to IEC 61131-3 using CoDeSys.pdf`.
Поиск по всем книгам TECH и руководствам Delta со страницами: `python -I ~/.claude/tools/ask_qwen.py --lib
C:\projects\_projects_claude\.library\automation.db "вопрос"` (ответы Qwen проверять по странице).

## Переменные и сохранение

- `VAR_GLOBAL` / локальные; `VAR_INPUT`, `VAR_OUTPUT`, `VAR_IN_OUT` [OWEN RP, с. 38].
- `RETAIN` — сохраняется при выключении питания и `Online → Reset` (тёплый пуск); `PERSISTENT` —
  сохраняется при загрузке новой программы, но не при выключении питания (в ОВЕН ПЛК110/160)
  [OWEN RP, с. 38–39]. `Reset (cold)` — RETAIN к начальным значениям, PERSISTENT остаются; `Reset
  (original)` — всё к начальным; после `Download` значения сохраняют только PERSISTENT
  [CoDeSys UM, с. 123–124]. Нужно и то и другое — `VAR RETAIN PERSISTENT` [проверить для target-файла].
- `RETAIN` у локальной переменной **функции** не действует — в Retain-область она не пишется [CoDeSys UM, с. 14];
  у функционального блока одна RETAIN-переменная уносит в Retain-область весь экземпляр [с. 16].
- `FOR`: конечное значение, равное пределу типа счётчика (SINT и 127), — бесконечный цикл [CoDeSys UM, с. 27].
- Неявные проверки: функция с зарезервированным именем `CheckBounds` вызывается при каждом обращении к массиву и
  может ограничить индекс; `CheckDivByte/Word/DWord/Real` — деление на ноль [CoDeSys UM, с. 14, 334]. SFC: шаг
  дольше заданного в атрибутах — флаг `SFCError` (объявить переменную самому) [с. 31].
- Массивы до 9 измерений, индексы неотрицательные; перечисления — `TYPE … END_TYPE`, элемент — INT
  [OWEN RP, с. 53–54].

## Задачи и цикл

- Задачи: циклические, свободные, по событию (переменная), по внешнему событию, системные (старт,
  стоп, сброс); приоритет 1…15; у каждой — сторожевой таймер (по target-файлу) [OWEN RP, с. 48].
- ОВЕН: `MinCycleLength` 0…50 мс (по умолчанию 1) — период цикла ПЛК; программа должна занимать не больше
  70–80 % цикла, простой процессора — не меньше 20 %, иначе сбоят обмен и архивы; модуль Statistic
  показывает загрузку. `MaxCycleLength` — время сторожевого таймера [OWEN RP, с. 67–68].

## Выходы и безопасность (ОВЕН ПЛК110/160)

- Дискретные выходы: параметр **Safe Value** — состояние при сбое и во время загрузки [OWEN RP, с. 74, 77].
- Аналоговые выходы ПЛК160: Safe Value в единицах выхода (по умолчанию 0); безопасное состояние
  ставится при включении питания и при паузе обмена между платами больше 100 мс, бит в `Status`
  [OWEN RP, с. 81]. Аналоговые входы отдают коды ошибок 0xF1…0xFD (обрыв, перегрузка, не готово)
  [OWEN RP, с. 80] — проверять в программе, а не брать значение как есть.

## Обмен (конфигурация ПЛК ОВЕН)

- Modbus Master: `Max timeout` — время ответа; `Amount Repeat` — повторы; `Polling time` — период опроса;
  режимы записи «по времени / по изменению / по команде»; `Byte Sequence` — Native или Trace_mode
  [OWEN RP, с. 85–87]. Слишком малый период опроса в режимах «по изменению» и «по команде» перегружает
  обмен [OWEN RP, с. 87].
- Также модули Modbus Slave, DCON Master, Owen Master/Slave/Spy, Архиватор, Statistic
  [OWEN RP, с. 82–137; для ПЛК100/150/154 — `Plc100_15x_PlcConfiguration_v25.pdf`].

## Стандартная библиотека (Standard.lib)

- `R_TRIG` / `F_TRIG` — фронт: `rtStart(CLK := xStart); IF rtStart.Q THEN … END_IF;` [CoDeSys UM, с. 344].
- `TON` / `TOF` / `TP` — таймеры (`PT := T#5s`, выход `Q`, прошедшее время `ET`); `TON` сбрасывается сам,
  когда `IN = FALSE` [CoDeSys UM, с. 348].
- Счётчики `CTU`, `CTD`, `CTUD`; триггеры `SR`, `RS`; в Util.lib — PID, генераторы, гистерезис
  [CoDeSys UM, раздел 10.17–10.18].

## Имена (рекомендации 3S) [CoDeSys UM, с. 403–404]

Префикс типа маленькими буквами + имя с заглавных: `x` BOOL, `by` BYTE, `w` WORD, `dw` DWORD, `si/usi`,
`i/ui` INT/UINT, `di/udi` DINT/UDINT, `r` REAL, `lr` LREAL, `s` STRING, `tim` TIME, `e` ENUM, `p` POINTER,
`a` ARRAY; экземпляр FB — сокращение типа (`rtStart: R_TRIG`); локальные константы — `c_…`, глобальные
переменные — `<библ>_g_…`, глобальные константы — `<библ>_gc_…`.

## Эмуляция и отладка

Режим эмуляции выполняет программу на компьютере, доступны все онлайн-функции; **функции внешних
библиотек не выполняются** [CoDeSys UM, с. 37; OWEN RP, с. 53]. Отладка: точки останова, шаг, цикл,
Sampling Trace, Log [OWEN RP, с. 51–53].

## CODESYS V3 (отличия, кратко)

V3.5 — другая среда: проект в одном файле, объектно-ориентированные FB (методы, свойства, `THIS`,
интерфейсы), ссылки `REFERENCE TO`, библиотечный менеджер с версиями, визуализация и аварии встроены
(`Mastering PLC Programming`, гл. 2, 14). Delta AX (DIADesigner-AX) — V3.5, см. `delta-motion`, раздел 9.
