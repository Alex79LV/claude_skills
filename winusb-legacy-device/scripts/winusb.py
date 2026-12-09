"""Доступ к USB-устройству через встроенный драйвер Windows WinUSB (winusb.dll + setupapi.dll, ctypes).

Зачем: старые драйверы производителей часто не загружаются при включённой «Целостности памяти»
(HVCI, код ошибки 39). WinUSB подписан Microsoft и совместим с HVCI; ставится на устройство через
Диспетчер устройств или install_winusb.ps1 (см. SKILL.md). Сторонних пакетов (pyusb, libusb) не нужно.
Пример: dev = WinUsbDevice(list_paths(0x0403, 0xECA8)[0]); dev.control(0x80, 6, 0x0303, 0, 0x24).

Поиск устройства: перечисляем интерфейсы с GUID, который регистрирует WinUSB для устройств, поставленных
через «WinUsb Device» (GUID_DEVINTERFACE_WINUSB_DEFAULT), и, на всякий случай, общий интерфейс
USB-устройств; оставляем пути с нужными VID/PID. Только Windows.
"""

import ctypes
import ctypes.wintypes as wt
import uuid

# Интерфейсы, через которые можно открыть устройство с драйвером WinUSB.
GUID_WINUSB_DEFAULT = "{dee824ef-729b-4a0e-9c14-b7117d33a817}"
GUID_USB_DEVICE = "{a5dcbf10-6530-11d2-901f-00c04fb951ed}"

DIGCF_PRESENT = 0x02
DIGCF_DEVICEINTERFACE = 0x10
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_RW = 0x03
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80
FILE_FLAG_OVERLAPPED = 0x40000000   # WinUSB требует открытия с этим флагом
INVALID_HANDLE = ctypes.c_void_p(-1).value
PIPE_TRANSFER_TIMEOUT = 0x03        # политика канала: таймаут передачи, мс
ERROR_SEM_TIMEOUT = 121             # WinUSB так сообщает об истечении таймаута


class WinUsbError(OSError):
    """Ошибка вызова Windows API; winerror — код GetLastError()."""


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def from_str(cls, s: str) -> "GUID":
        """GUID из строки вида {xxxxxxxx-...} (порядок байтов как в Windows)."""
        return cls.from_buffer_copy(uuid.UUID(s).bytes_le)


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("InterfaceClassGuid", GUID), ("Flags", wt.DWORD),
                ("Reserved", ctypes.c_size_t)]


class WINUSB_SETUP_PACKET(ctypes.Structure):
    """Пакет SETUP управляющего запроса (8 байт, без выравнивания) — передаётся по значению."""
    _pack_ = 1
    _fields_ = [("RequestType", ctypes.c_ubyte), ("Request", ctypes.c_ubyte), ("Value", wt.WORD),
                ("Index", wt.WORD), ("Length", wt.WORD)]


_setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_winusb = ctypes.WinDLL("winusb", use_last_error=True)

_setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
_setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), wt.LPCWSTR, wt.HWND, wt.DWORD]
_setupapi.SetupDiEnumDeviceInterfaces.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(GUID),
                                                  wt.DWORD, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
_setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [ctypes.c_void_p, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
                                                       ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD),
                                                       ctypes.c_void_p]
_setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
_kernel32.CreateFileW.restype = ctypes.c_void_p
_kernel32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD,
                                  ctypes.c_void_p]
_kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
_winusb.WinUsb_Initialize.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
_winusb.WinUsb_Free.argtypes = [ctypes.c_void_p]
_winusb.WinUsb_ControlTransfer.argtypes = [ctypes.c_void_p, WINUSB_SETUP_PACKET, ctypes.c_void_p, wt.ULONG,
                                           ctypes.POINTER(wt.ULONG), ctypes.c_void_p]
_winusb.WinUsb_ReadPipe.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_void_p, wt.ULONG,
                                    ctypes.POINTER(wt.ULONG), ctypes.c_void_p]
_winusb.WinUsb_WritePipe.argtypes = _winusb.WinUsb_ReadPipe.argtypes
_winusb.WinUsb_SetPipePolicy.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, wt.ULONG, wt.ULONG, ctypes.c_void_p]
_winusb.WinUsb_ResetPipe.argtypes = [ctypes.c_void_p, ctypes.c_ubyte]
_winusb.WinUsb_FlushPipe.argtypes = [ctypes.c_void_p, ctypes.c_ubyte]


def _err(what: str) -> WinUsbError:
    code = ctypes.get_last_error()
    return WinUsbError(code, f"{what}: {ctypes.FormatError(code).strip()} (код {code})", None, code)


def list_paths(vid: int, pid: int) -> list[str]:
    """Пути интерфейсов устройств с данными VID/PID (без повторов). ЧИТАЕТ реестр PnP, устройство не трогает."""
    needle = f"vid_{vid:04x}&pid_{pid:04x}"
    found: list[str] = []
    for gs in (GUID_WINUSB_DEFAULT, GUID_USB_DEVICE):
        guid = GUID.from_str(gs)
        hdev = _setupapi.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
        if hdev in (None, INVALID_HANDLE):
            continue
        try:
            i = 0
            while True:
                ifd = SP_DEVICE_INTERFACE_DATA(cbSize=ctypes.sizeof(SP_DEVICE_INTERFACE_DATA))
                if not _setupapi.SetupDiEnumDeviceInterfaces(hdev, None, ctypes.byref(guid), i, ctypes.byref(ifd)):
                    break
                i += 1
                need = wt.DWORD()
                _setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(ifd), None, 0, ctypes.byref(need), None)
                buf = ctypes.create_string_buffer(need.value)
                # cbSize структуры SP_DEVICE_INTERFACE_DETAIL_DATA_W: 8 в 64-битном процессе, 6 — в 32-битном.
                ctypes.cast(buf, ctypes.POINTER(wt.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
                if not _setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(ifd), buf, need, None, None):
                    continue
                path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
                if needle in path.lower() and path.lower() not in (p.lower() for p in found):
                    found.append(path)
        finally:
            _setupapi.SetupDiDestroyDeviceInfoList(hdev)
    return found


class WinUsbDevice:
    """Открытое через WinUSB устройство: управляющие запросы и bulk-каналы.

    Вызовы синхронные (OVERLAPPED = NULL) и блокируют поток до конца передачи или таймаута канала.
    Использовать из одного потока; закрывать через close() или менеджер контекста.
    """

    def __init__(self, path: str):
        self.path = path
        self._file = _kernel32.CreateFileW(path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_RW, None, OPEN_EXISTING,
                                           FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OVERLAPPED, None)
        if self._file in (None, INVALID_HANDLE):
            raise _err("Не удалось открыть устройство")
        self._h = ctypes.c_void_p()
        if not _winusb.WinUsb_Initialize(self._file, ctypes.byref(self._h)):
            e = _err("WinUsb_Initialize (на устройстве не драйвер WinUSB?)")
            _kernel32.CloseHandle(self._file)
            raise e

    def close(self) -> None:
        """Освободить WinUSB и закрыть дескриптор файла. Повторный вызов безопасен."""
        if self._h:
            _winusb.WinUsb_Free(self._h)
            self._h = ctypes.c_void_p()
        if self._file not in (None, INVALID_HANDLE):
            _kernel32.CloseHandle(self._file)
            self._file = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def control(self, request_type: int, request: int, value: int, index: int, data_or_len) -> bytes:
        """Управляющий запрос по EP0.

        request_type с битом 0x80 — чтение: data_or_len = сколько байт ждать, возвращаются принятые байты.
        Иначе — запись: data_or_len = bytes для отправки, возвращается b"".
        """
        is_in = bool(request_type & 0x80)
        n = int(data_or_len) if is_in else len(data_or_len)
        buf = ctypes.create_string_buffer(n if is_in else bytes(data_or_len), max(n, 1))
        pkt = WINUSB_SETUP_PACKET(request_type, request, value & 0xFFFF, index & 0xFFFF, n)
        done = wt.ULONG()
        if not _winusb.WinUsb_ControlTransfer(self._h, pkt, buf, n, ctypes.byref(done), None):
            raise _err(f"Управляющий запрос {request:02X}h")
        return buf.raw[:done.value] if is_in else b""

    def set_timeout(self, pipe: int, ms: int) -> None:
        """Таймаут передачи по каналу pipe, мс (0 — бесконечно)."""
        v = wt.ULONG(ms)
        if not _winusb.WinUsb_SetPipePolicy(self._h, pipe, PIPE_TRANSFER_TIMEOUT, 4, ctypes.byref(v)):
            raise _err("WinUsb_SetPipePolicy")

    def read(self, pipe: int, size: int) -> bytes:
        """Прочитать до size байт из bulk-канала pipe. По таймауту возвращает b"" (это не ошибка)."""
        buf = ctypes.create_string_buffer(size)
        done = wt.ULONG()
        if not _winusb.WinUsb_ReadPipe(self._h, pipe, buf, size, ctypes.byref(done), None):
            if ctypes.get_last_error() == ERROR_SEM_TIMEOUT:
                return b""
            raise _err(f"Чтение канала {pipe:02X}h")
        return buf.raw[:done.value]

    def write(self, pipe: int, data: bytes) -> int:
        """Записать data в bulk-канал pipe; возвращает число переданных байт."""
        buf = ctypes.create_string_buffer(bytes(data), max(len(data), 1))
        done = wt.ULONG()
        if not _winusb.WinUsb_WritePipe(self._h, pipe, buf, len(data), ctypes.byref(done), None):
            raise _err(f"Запись канала {pipe:02X}h")
        return done.value

    def reset_pipe(self, pipe: int) -> None:
        """Сбросить канал (снять STALL, очистить переключатель DATA0/1) — аналог RESET_PIPE драйвера piusb."""
        if not _winusb.WinUsb_ResetPipe(self._h, pipe):
            raise _err("WinUsb_ResetPipe")

    def flush_pipe(self, pipe: int) -> None:
        """Выбросить данные, уже принятые драйвером в канал pipe (только IN)."""
        _winusb.WinUsb_FlushPipe(self._h, pipe)
