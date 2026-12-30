# Радио Connect под модуль без платы

Проверено сборкой и дизассемблером (SDK 2026.6.2, MGM260PD22VNA, `connect_soc_empty`); **в эфире не проверялось**. Примеры RAIL не пробовались.

## По умолчанию: встроенный PHY

Модуль 2,4 ГГц в Connect работает на PHY IEEE 802.15.4, встроенном в RAIL: 250 кбит/с, каналы 11…26 = 2405…2480 МГц, шаг 5 МГц. Его включает сам каркас (`connect_standard_phy_2_4g()` при `device_is_module`), поэтому файла `config/rail/radio_settings.radioconf` в проекте нет — и **так и должно быть**. Для обычного обмена больше ничего не нужно.

Порядок: `new.sh connect_soc_empty <модуль> <папка> iostream_eusart:vcom` → выводы консоли и `FLOW_CONTROL_TYPE` → `build.sh`.

- **Мощность** при старте — `EMBER_DEFAULT_TX_POWER_DECI_DBM` в `config/stack-common-config.h`, по умолчанию **0 дБм**; `SL_RAIL_UTIL_PA_POWER_DECI_DBM` (10 дБм) стек перекрывает. Поле `radioTxPower` в параметрах сети задаётся ещё раз при создании сети и входе в неё — впишите ту же величину. Фактическую мощность читает `emberGetRadioPower`.
- **PA** для модуля SDK настраивает сам. **PTI** выключен; для Network Analyzer задайте режим UART и выводы DOUT и DFRAME по схеме.
- Сертификат модуля не покрывает любой PHY, канал и мощность: пределы для своего региона смотрите в отчётах испытаний модуля.

## Свой PHY — только ради другой скорости или сетки каналов

1. Файл `.radioconf` — из SDK: `proprietary_default_radio_confs/Connect/simple_connect_singlephy/<семейство>/rf_band_2400/rf40mhz/` — в `config/rail/radio_settings.radioconf`. Вариант по частоте кварца обязателен: файл уровнем выше собирается без ошибок, но на 39 МГц. Последний канал — `<channel_number_end>` 15 вместо 20: дальше 2480 МГц полоса кончается.
2. **Одного файла мало:** `rail_config.c` соберётся и скомпонуется, но стек его не возьмёт. Переключите PHY до запуска стека. В `.slcp`:

   ```yaml
   template_contribution:
   - name: event_handler
     value:
       event: stack_init
       include: app_init.h
       handler: app_use_custom_phy
     priority: -9000
   ```

   В `app_init.c` (объявление — в `app_init.h`):

   ```c
   // Выбирает PHY из Radio Configurator вместо встроенного 802.15.4. Обязана выполниться до connect_stack_init().
   void app_use_custom_phy(void)
   {
     (void)emberPhyConfigInit(EMBER_RADIO_CONFIGURATOR);
   }
   ```

3. Проверки после **каждой** генерации:
   - в `autogen/sl_event_handler.c` порядок `connect_standard_phy_2_4g` → `app_use_custom_phy` → `connect_stack_init`. Приоритет −9000 совпадает с каркасом, порядок при равенстве SDK не обещает; −8999 — уже поздно;
   - `RADIO_CONFIG_XTAL_FREQUENCY` в `autogen/rail_config.h` равна `SL_CLOCK_MANAGER_HFXO_FREQ`;
   - `arm-none-eabi-nm` показывает `D channelConfigs`. Буква `V` — PHY в прошивку не попал: символ слабый, и ошибки компоновки не будет.

На обоих узлах PHY одинаковый.
