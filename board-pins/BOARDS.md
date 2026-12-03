# Платы: эталоны выводов и особенности

Пути — на этом компьютере. Распакованные примеры — `C:\projects\_projects_claude\FPGA\examples\`,
архивы и руководства — `...\FPGA\_altera\`, руководства Terasic — `...\FPGA\.library\docs\`.

## Terasic (эталон — golden top с System CD; скрипт находит сам по DEVICE)

| Плата | DEVICE | Эталон | Руководство |
|---|---|---|---|
| DE10-Lite | 10M50DAF484C7G | `examples\DE10-Lite\Golden_Top\DE10_LITE_Golden_Top.qsf` (185 выводов) | `.library\docs\DE10-Lite\Manual\DE10-Lite_User_Manual.pdf` |
| DE1-SoC rev H | 5CSEMA5F31C6 | `examples\DE1-SoC\FPGA\DE1_SOC_golden_top\DE1_SOC_golden_top.qsf` (255 выводов) | `.library\docs\DE1-SoC_revH\UserManual\DE1-SoC_User_manual.pdf` |
| DE0-Nano | EP4CE22F17C6 | `examples\DE0-Nano\DE0_Nano_GOLDEN_TOP\DE0_Nano.qsf` | `_altera\Terasic\DE0-Nano\DE0_Nano_User_Manual-876807.pdf` |

Полярность и уровни (из руководств; подробно — справочник `FPGA\verilog-spravochnik.html`,
разделы 14 и 16):

- **DE10-Lite:** `KEY[1:0]` — 0 = нажата, стандарт «3.3 V SCHMITT TRIGGER» (дребезг подавлен);
  `SW` — 1 = вверх; `LEDR` — 1 = горит; `HEX0…5[7:0]` — 0 = горит, бит 7 — точка; все выводы 3,3 В,
  абсолютный максимум 4,12 В; Arduino A0–A5 — аналоговые через делитель на 2.
- **DE1-SoC:** `KEY[3:0]` — 0 = нажата (Шмитт на плате); `HEX0…5[6:0]` — 7 сегментов без точки,
  0 = горит; GPIO с диодами и резисторами защиты; все выводы ПЛИС 3,3 В, максимум 4 В.
  Порты `HPS_*` в `.qsf` не назначаются: их ставит IP HPS (у Terasic они под `` `ifdef ENABLE_HPS ``).

Найденные расхождения в примерах (прогон скрипта по всем 87 проектам `examples`, 29.11.2026):

- `DE10-Lite\VGA_Pattern` и `DE10-Lite\SDRAM_RTL_Test` — выводы `HEX3[3..6]` и `HEX4[0..7]` не совпадают
  с эталоном и с таблицей руководства DE10-Lite (PDF-стр. 30). Брать выводы из этих проектов нельзя.
- `LCD1602\LCD\*` — выводы заданы атрибутами `chip_pin = "00"` (заглушки) прямо в `LCD.v`, в `.qsf`
  назначений нет: перед сборкой назначить выводы под свою плату.
- Waveshare `PS2` — часть портов (`keyvalue_o`, `rst_n` …) без выводов; у примеров Waveshare нет `IO_STANDARD`.
- Проекты SoC DE1-SoC (`de1_soc_GHRD`, `DE1_SOC_Linux_FB`, `HPS_LED_HEX`, `my_first_hps-fpga`) —
  порты `HPS_*` без строк в `.qsf` ожидаемо (назначает IP HPS), остальные сходятся с эталоном.

## Остальные платы (эталона-qsf нет — указывать `--golden` вручную)

| Плата | Микросхема | Где взять выводы |
|---|---|---|
| QMTECH Cyclone 10 Starter Kit (V1/V2/V3) | 10CL016YU484C8G / 10CL080YU484C8G | `examples\QMTECH_Cyclone10_StarterKit\<версия>\Test13_project_HDMI\*.qsf` (проект производителя) и руководство в архиве `_altera\qmtech\QMTECH\CYCLONE_10_STARTER_KIT-master.zip`; версии плат различаются выводами |
| QMTECH Cyclone IV EP4CE15 | EP4CE15F23C8 | `examples\QMTECH_CycloneIV_EP4CE15\Project*\*.qsf`, архив `CYCLONE_IV_EP4CE15-master.zip` |
| QMTECH Cyclone V SoC | 5CSEMA6U23A7 | `examples\QMTECH_CycloneV_SoC\HDMI_TX_QMTECH\*.qsf` |
| QMTECH Cyclone V 5CEFA2F23 | 5CEFA2F23 | руководства `_altera\qmtech\QMTECH\5CEFA2F23\*.pdf` |
| Waveshare CoreEP4CE6 | EP4CE6E22C8 | `examples\Waveshare_EP4CE6\verilog\verilog\<пример>\*.qsf`; у примеров не задан `IO_STANDARD` — Quartus берёт стандарт по умолчанию семейства, проверь питание банков по схеме |
| Waveshare CoreEP4CE10 | EP4CE10F17C8 | `examples\Waveshare_EP4CE10\NIOS\Quartus II Project\*\*.qsf` |
| PIRFCE | EP4CE15F23C8 | схема `_altera\PIRFCE\SCH.pdf`, проекты `_altera\PIRFCE\0*_*` |

Проект производителя как эталон проверяй хотя бы по одной таблице руководства или схеме:
примеры бывают с ошибками (см. VGA_Pattern выше).
