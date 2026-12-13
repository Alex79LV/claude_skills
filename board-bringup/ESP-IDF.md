# ESP32 и ESP-IDF из командной строки (Windows)

## Окружение и сборка

Установщик Espressif кладёт профиль PowerShell на каждую версию:

```powershell
try { . C:\Espressif\tools\Microsoft.v<версия>.PowerShell_profile.ps1 *> $null } catch {}
```

Активация действует в пределах одного вызова PowerShell: держи её в той же команде, что и `idf.py`.
Цель проекта записывай в `sdkconfig.defaults` (`CONFIG_IDF_TARGET`), тогда новой копии проекта не нужен `set-target`.

## Порт

Встроенный USB ESP32-S3/C3 — устройство с `VID_303A`; номер COM меняется между подключениями, поэтому ищи каждый раз:

```powershell
Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match "VID_303A" -and $_.FriendlyName -match "COM\d+" }
```

## Прошивка

- **Успех — только по строкам `Hash of data verified`.** `idf.py -p $port flash` с пустым `$port` (плата отключена) завершается с кодом 0 и ничего не прошивает.
- Первая заливка после паузы может упасть («device which does not exist») — повтори.
- Перед первой прошивкой найди способ вернуть заводскую: образ производителя или чтение flash через `esptool` (имя команды чтения зависит от версии — проверь `--help`).

## Вывод платы

`idf.py monitor` интерактивный и из вызова агента не работает. Читай порт через `pyserial` из окружения IDF, сбросив плату линией RTS:

```python
import sys, time, serial
port = serial.Serial(sys.argv[1], 115200, timeout=0.2)
port.dtr = False
port.rts = True
time.sleep(0.2)
port.rts = False
data, end = b'', time.time() + 6
while time.time() < end:
    data += port.read(4096)
print(data.decode('utf-8', 'replace')[-3000:])
```

Для вывода по встроенному USB в проекте нужно `CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y`.

Готово, когда есть `Hash of data verified`, а в выводе после сброса — `Calling app_main()` и строка самой прошивки о готовности, без паники и повторной загрузки.
