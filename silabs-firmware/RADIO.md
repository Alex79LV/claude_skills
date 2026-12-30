# Радио: Connect и RAIL под модуль без платы

Компонент `radio_config_simple_connect_singlephy`, которого требуют примеры Connect, для модулей файла PHY не кладёт: все его варианты исключены условием `device_is_module`. Признак — в проекте нет `config/rail/radio_settings.radioconf`.
