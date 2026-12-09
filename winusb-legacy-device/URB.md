# Раскладка URB в псевдокоде драйвера (x64)

Для чтения обработчиков IOCTL старого драйвера в Ghidra: драйвер заполняет буфер URB и отдаёт его вниз
(`IoBuildDeviceIoControlRequest(0x220003 = IOCTL_INTERNAL_USB_SUBMIT_URB)`). Смещения — в байтах от начала URB,
в псевдокоде часто как `puVar[n]` с шагом 2 (тогда байт = 2·n).

## Заголовок

| Смещение | Поле | Значения |
|---|---|---|
| +0x00 u16 | Length | 0x88 — `_URB_CONTROL_VENDOR_OR_CLASS_REQUEST` и `_URB_CONTROL_DESCRIPTOR_REQUEST` |
| +0x02 u16 | Function | 0x0B GET_DESCRIPTOR_FROM_DEVICE, 0x17 VENDOR_DEVICE, 0x18 VENDOR_INTERFACE, 0x1A CLASS_DEVICE, 0x09 BULK_OR_INTERRUPT_TRANSFER, 0x1E SYNC_RESET_PIPE_AND_CLEAR_STALL |

## Управляющий запрос (vendor/class, Function 0x17…)

| Смещение | Поле | Как читать |
|---|---|---|
| +0x20 u32 | TransferFlags | бит 0 = IN, бит 1 = SHORT_TRANSFER_OK; 3 → IN, 0 → OUT |
| +0x24 u32 | TransferBufferLength | wLength |
| +0x28 ptr | TransferBuffer | буфер данных |
| +0x80 u8 | RequestTypeReservedBits | обычно 0 (тип задаёт Function) |
| +0x81 u8 | Request | bRequest |
| +0x82 u16 | Value | wValue |
| +0x84 u16 | Index | wIndex |

`bmRequestType` для WinUSB собрать самому: vendor+device = 0x40 (OUT) / 0xC0 (IN); class+device = 0x20 / 0xA0;
получатель interface — +1.

## Запрос дескриптора (Function 0x0B)

| Смещение | Поле |
|---|---|
| +0x24 u32 | длина |
| +0x82 u8 | Index |
| +0x83 u8 | DescriptorType (1 устройство, 2 конфигурация, 3 строка) |
| +0x84 u16 | LanguageId |

Через WinUSB: `control(0x80, 0x06, (тип << 8) | индекс, язык, длина)`.

Пример: `puVar[1] = 0xb; puVar[0x12] = 0x24; (byte)+0x83 = 3; (byte)+0x82 = 3` → строка №3, 0x24 байта
→ `control(0x80, 6, 0x0303, 0, 0x24)`.
