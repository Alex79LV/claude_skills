"""Самопроверка freertos_tasks.gdb и утверждений FREERTOS.md на настоящем ядре FreeRTOS, без платы.

Что делает:
  1) собирает ядро под Windows (порт MSVC-MingW) с программой freertos_host.c;
  2) прогоняет опыты с поведением ядра (host claims), в том числе с переполнением счётчика тиков;
  3) под gdb сверяет таблицу freertos_tasks.gdb с uxTaskGetSystemState() самого ядра и даёт скрипту испорченные данные;
  4) повторяет сверку на копии ядра, где pxCurrentTCB заменена массивом pxCurrentTCBs (как в ESP-IDF и SMP);
  5) при --arm-gcc и --arm-gdb - разбор структур порта ARM_CM4F и кадров rtos_where (ARM_CM3, CM4F, CM33_NTZ) настоящим
     arm-none-eabi-gdb; память подставная, код ARM не исполняется.

Запуск:
  python -X utf8 freertos_selftest.py --kernel <папка FreeRTOS-Kernel> --mingw <папка bin с gcc.exe и gdb.exe>
         [--arm-gcc arm-none-eabi-gcc.exe --arm-gdb arm-none-eabi-gdb.exe]

Код выхода: 0 - всё сошлось, 1 - есть расхождение, 2 - проверено не всё (нет компилятора, не собралось, не заданы --arm-*).
Пишет только во временную папку и удаляет её; открывает один порт на 127.0.0.1; к устройствам не обращается.
"""
import argparse
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
GDB_SCRIPT = (HERE / "freertos_tasks.gdb").as_posix()
STATES = {0: "RUNNING0", 1: "READY", 2: "BLOCKED", 3: "SUSPEND", 4: "DELETED"}  # порядок eTaskState

CONFIG = """
#ifndef FREERTOS_CONFIG_H
#define FREERTOS_CONFIG_H
#define configUSE_PREEMPTION 1
#define configUSE_PORT_OPTIMISED_TASK_SELECTION 0
#define configUSE_IDLE_HOOK 0
#define configUSE_TICK_HOOK 0
#define configTICK_RATE_HZ 1000
#define configMINIMAL_STACK_SIZE 128
#define configTOTAL_HEAP_SIZE ( 256 * 1024 )
#define configMAX_TASK_NAME_LEN 12
#define configUSE_16_BIT_TICKS 0
#define configIDLE_SHOULD_YIELD 1
#define configUSE_MUTEXES 1
#define configUSE_RECURSIVE_MUTEXES 1
#define configUSE_COUNTING_SEMAPHORES 1
#define configCHECK_FOR_STACK_OVERFLOW 2
#define configMAX_PRIORITIES 8
#define configUSE_TIMERS 1
#define configTIMER_TASK_PRIORITY 6
#define configTIMER_QUEUE_LENGTH 10
#define configTIMER_TASK_STACK_DEPTH 256
#define configUSE_TRACE_FACILITY 1
#define configSUPPORT_STATIC_ALLOCATION 0
#define configTASK_NOTIFICATION_ARRAY_ENTRIES 3
#ifndef configINITIAL_TICK_COUNT
#define configINITIAL_TICK_COUNT 0
#endif
#define configCPU_CLOCK_HZ 168000000
#define configKERNEL_INTERRUPT_PRIORITY 240
#define configMAX_SYSCALL_INTERRUPT_PRIORITY 80
#define INCLUDE_vTaskPrioritySet 1
#define INCLUDE_uxTaskPriorityGet 1
#define INCLUDE_vTaskDelete 1
#define INCLUDE_vTaskSuspend 1
#define INCLUDE_xTaskDelayUntil 1
#define INCLUDE_vTaskDelay 1
#define INCLUDE_eTaskGetState 1
#define INCLUDE_uxTaskGetStackHighWaterMark 1
#define INCLUDE_xTaskGetSchedulerState 1
void vAssert( const char * f, int l );
#define configASSERT( x ) if( ( x ) == 0 ) vAssert( __FILE__, __LINE__ )
#endif
"""

# В MinGW.org нет timeapi.h, который подключает порт V11; его содержимое там лежит в mmsystem.h.
TIMEAPI = "#include <windows.h>\n#include <mmsystem.h>\n"

ARM_MAIN = """
#include "FreeRTOS.h"
#include "task.h"
#include "semphr.h"
void vAssert( const char * f, int l ) { ( void ) f; ( void ) l; for( ; ; ) { } }
void vApplicationStackOverflowHook( TaskHandle_t t, char * n ) { ( void ) t; ( void ) n; for( ; ; ) { } }
unsigned char arena[ 8192 ] __attribute__( ( aligned( 8 ) ) );
static void t( void * p ) { SemaphoreHandle_t m = xSemaphoreCreateMutex(); ( void ) p; for( ; ; ) { xSemaphoreTake( m, 10 ); xSemaphoreGive( m ); ulTaskNotifyTake( 1, 1 ); vTaskDelay( arena[ 5 ] ); } }
int main( void ) { xTaskCreate( t, "t", 128, 0, 1, 0 ); vTaskStartScheduler(); for( ; ; ) { } }
"""

# Команды gdb, которые раскладывают в подставной памяти две задачи: A выполняется и держит мьютекс, B ждёт его вечно.
ARM_SETUP = """
define linit
  set var ($arg0)->uxNumberOfItems = 0
  set var ($arg0)->xListEnd.xItemValue = 0xffffffff
  set var ($arg0)->xListEnd.pxNext = (ListItem_t *)&($arg0)->xListEnd
end
define lput
  set var ($arg0)->uxNumberOfItems = 1
  set var ($arg0)->xListEnd.pxNext = &($arg1)->xStateListItem
  set var ($arg1)->xStateListItem.pvOwner = (void *)($arg1)
  set var ($arg1)->xStateListItem.pxNext = (ListItem_t *)&($arg0)->xListEnd
end
set $i = 0
while $i < 8
  linit &pxReadyTasksLists[$i]
  set $i = $i + 1
end
linit &xDelayedTaskList1
linit &xDelayedTaskList2
linit &xPendingReadyList
linit &xTasksWaitingTermination
linit &xSuspendedTaskList
set var pxDelayedTaskList = &xDelayedTaskList1
set var pxOverflowDelayedTaskList = &xDelayedTaskList2
set $a = (TCB_t *)&arena[0]
set $b = (TCB_t *)&arena[512]
lput &pxReadyTasksLists[3] $a
lput &xSuspendedTaskList $b
set var $a->pcTaskName[0] = 65
set var $b->pcTaskName[0] = 66
set var $a->uxPriority = 3
set var $b->uxPriority = 2
set var $a->pxStack = (StackType_t *)&arena[2048]
set var $a->pxTopOfStack = (StackType_t *)&arena[2448]
set var $b->pxStack = (StackType_t *)&arena[4096]
set var $b->pxTopOfStack = (StackType_t *)&arena[4496]
set $i = 0
while $i < 25
  set var ((unsigned int *)&arena[2048])[$i] = 0xa5a5a5a5
  set $i = $i + 1
end
set $q = (Queue_t *)&arena[1024]
linit &$q->xTasksWaitingToSend
linit &$q->xTasksWaitingToReceive
set var $q->uxLength = 1
set var $q->u.xSemaphore.xMutexHolder = (TaskHandle_t)$a
set var $b->xEventListItem.pvContainer = &$q->xTasksWaitingToReceive
set var pxCurrentTCB = $a
set var uxCurrentNumberOfTasks = 2
set var xSchedulerRunning = 1
"""

failed = []


def check(ok, text):
    """Печатает PASS или FAIL с пояснением; провал запоминает в failed."""
    print("PASS" if ok else "FAIL", text)
    if not ok:
        failed.append(text)


def run(args, timeout=180):
    """Запускает программу без ввода; возвращает (код, stdout + stderr). Бросает TimeoutExpired при зависании."""
    r = subprocess.run([str(a) for a in args], capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
    return r.returncode, (r.stdout + b"\n" + r.stderr).decode("utf8", "replace").replace("\r", "")


def sources(k, port, array_dir=None):
    """Список исходников ядра для порта port; array_dir - папка с правлеными tasks.c и port.c (вариант с массивом)."""
    names = ["queue.c", "list.c", "timers.c", "event_groups.c", "stream_buffer.c", "portable/MemMang/heap_4.c"]
    own = [array_dir / "tasks.c", array_dir / "port.c"] if array_dir else [k / "tasks.c", k / "portable" / port / "port.c"]
    return own + [k / n for n in names]


def array_copy(k, d):
    """Делает в папке d копии tasks.c и port.c, где текущая задача лежит в массиве pxCurrentTCBs[1]. Возвращает папку.

    Так устроены ядра ESP-IDF и SMP; остальной код продолжает писать pxCurrentTCB, имя раскрывает макрос.
    """
    out = d / "array"
    out.mkdir()
    macro = "\n#define pxCurrentTCB pxCurrentTCBs[ 0 ]\n"
    for src, pat, new in ((k / "tasks.c", r"volatile pxCurrentTCB = NULL;", "volatile pxCurrentTCBs[ 1 ] = { NULL };"),
                          (k / "portable/MSVC-MingW/port.c", r"(extern [^\n;]*)pxCurrentTCB;", r"\1pxCurrentTCBs[ 1 ];")):
        text, n = re.subn(pat, lambda m, new=new: m.expand(new) + macro, src.read_text(encoding="utf8"))
        if n != 1:
            print(f"{src}: объявление pxCurrentTCB не найдено")
            sys.exit(2)
        (out / src.name).write_text(text, encoding="utf8")
    return out


def build_host(k, gcc, d, name, extra=(), array_dir=None):
    """Собирает стенд под Windows в папке d. Возвращает путь к exe; при ошибке печатает вывод gcc и завершает с кодом 2."""
    exe = d / name
    port = "MSVC-MingW"
    code, out = run([gcc, "-g", "-O0", "-w", *extra, f"-I{d}", f"-I{k / 'include'}", f"-I{k / 'portable' / port}",
                     HERE / "freertos_host.c", *sources(k, port, array_dir), "-o", exe, "-lwinmm"])
    if code:
        print(out[:3000])
        sys.exit(2)
    return exe


def gdb_host(gdb, exe, *cmds):
    """Запускает сцену под gdb с командами cmds; возвращает весь вывод."""
    args = [gdb, "-nx", "-batch"]
    for c in (f"source {GDB_SCRIPT}", *cmds):
        args += ["-ex", c]
    return run([*args, exe])[1]


def check_scene(gdb, exe, v11, pre=()):
    """Сверяет таблицу и цепочки ожидания скрипта с эталоном REF, который печатает само ядро.

    v11 - ядро V11 и новее; pre - команды gdb до запуска (например, set $rtos_cores = 1).
    """
    out = gdb_host(gdb, exe, *pre, "break scene_ready", "run scene", "rtos_tasks", "rtos_waits")
    ref = {m[1]: m.groups()[1:] for m in re.finditer(r"^REF (.+?) (\d) (\d+) (\d+) (\d+)$", out, re.M)}
    rows = re.finditer(r"^0x\w+ (.{16}) (\w+\*?)\s+prio\s+(\d+)/(\d+)\s+stack min\s+(-?\d+) B, now", out, re.M)
    got = {m[1].strip(): m.groups()[1:] for m in rows}
    check(len(ref) > 10 and set(ref) == set(got), f"те же задачи, что у ядра: {len(ref)}")
    for n, (st, prio, base, mark) in ref.items():
        if n not in got:
            continue
        if n == "Notif" and not v11:
            check(st == "3", "ядро до V11 называет вечно ждущую уведомления задачу приостановленной")
            st = "2"  # настоящее состояние
        if n == "Pend" and not v11:
            check(st == "2", "ядро до V11 называет задачу из xPendingReadyList ждущей")
            st = "1"  # настоящее состояние: так её называет V11
        g = got[n]
        # ядро отбрасывает неполное слово (деление на sizeof(StackType_t) = 4), скрипт считает байты
        same = g[0].rstrip("*") == STATES[int(st)] and g[1:3] == (prio, base) and int(g[3]) // 4 * 4 == int(mark)
        check(same, f"{n}: ядро {STATES[int(st)]} {prio}/{base} {mark} Б, скрипт {' '.join(g)}")
    check("lists are consistent" in out, "число задач равно счётчику ядра")
    check(got.get("Delay", "----")[3] == "163", "хвост заливки посчитан до байта")
    check([got.get(n, "?")[0] for n in ("Notif", "QSend", "QRecv")] == ["BLOCKED*", "BLOCKED*", "BLOCKED"], "вечное ожидание отмечено звёздочкой")
    for text, pat in (("взаимная блокировка найдена", r"^MutA -> mutex \w+ held by MutB -> mutex \w+ held by MutA  <-- DEADLOCK$"),
                      ("ждущий за блокировкой отмечен", r"^Third -> mutex \w+ held by MutA -> .*BEHIND A DEADLOCK$"),
                      ("отправка в полную очередь", r"^QSend waits SEND on FULL queue \w+ \(length 1\)$"),
                      ("приём из пустой очереди", r"^QRecv waits RECEIVE/TAKE on queue \w+ \(length 4\)$"),
                      ("группа событий не принята за очередь", r"^Evt waits on list \w+ \(not a queue")):
        check(re.search(pat, out, re.M) is not None, text)
    check(got.get("Pend", "?")[0] == "READY" and not re.search(r"^Pend ", out, re.M), "задача из xPendingReadyList готова и ничего не ждёт")
    check(re.search(r"RUNNING0 .*, now in PSP", out) is not None, "у выполняющейся задачи старый SP не выдан за текущий")


def check_broken(gdb, exe):
    """Даёт скрипту испорченное состояние (меняется память стенда под gdb) и требует честного сообщения."""
    first = "set $t = (TCB_t *)pxDelayedTaskList->xListEnd.pxNext->pvOwner"
    cases = [("планировщик не запущен", "before_start", [], "scheduler is NOT running"),
             ("испорчен счётчик списка", "scene_ready", ["set var xSuspendedTaskList.uxNumberOfItems = 99999"], "list is corrupted"),
             ("SP ниже дна стека", "scene_ready", [first, "set var $t->pxTopOfStack = $t->pxStack - 2"], "SP BELOW STACK"),
             ("дно стека затёрто", "scene_ready", [first, "set var $t->pxStack[0] = 1"], "NO RESERVE OR NO FILL"),
             ("потерянная задача", "scene_ready", ["set var uxCurrentNumberOfTasks = 99"], "MISMATCH")]
    for text, where, cmds, want in cases:
        check(want in gdb_host(gdb, exe, f"break {where}", "run scene", *cmds, "rtos_tasks"), f"{text}: {want}")


class Memory:
    """Подставная память Cortex-M: флеш 1 МБ и ОЗУ 256 КБ, заполненные сегментами ELF."""

    def __init__(self, elf):
        """Читает программные заголовки ELF32 (little-endian) и копирует сегменты PT_LOAD."""
        d = Path(elf).read_bytes()
        off, n = struct.unpack_from("<I", d, 28)[0], struct.unpack_from("<H", d, 44)[0]
        self.areas = {0x20000000: bytearray(256 * 1024), 0x08000000: bytearray(1024 * 1024)}
        for i in range(n):
            kind, o, va, _, size, _ = struct.unpack_from("<6I", d, off + 32 * i)
            place = self.find(va, size) if kind == 1 and size else None
            if place:
                place[0][place[1]:place[1] + size] = d[o:o + size]

    def find(self, addr, size):
        """Возвращает (буфер, смещение) для диапазона или None, если он вне карты памяти."""
        for base, m in self.areas.items():
            if base <= addr and addr + size <= base + len(m):
                return m, addr - base
        return None


def serve(sock, mem):
    """Минимальный сервер протокола gdb: одно подключение, чтение и запись mem, регистры нулевые. Код не исполняет."""
    c, _ = sock.accept()
    buf = b""

    def reply(s):
        """Отправляет ответ с контрольной суммой протокола."""
        c.sendall(b"$" + s.encode() + b"#%02x" % (sum(s.encode()) & 255))

    while True:
        try:
            part = c.recv(4096)
        except OSError:
            return
        if not part:
            return
        buf += part
        while b"#" in buf and len(buf) >= buf.index(b"#") + 3:
            end = buf.index(b"#")
            pkt = buf[buf.index(b"$") + 1:end].decode("latin1")
            buf = buf[end + 3:]
            c.sendall(b"+")
            if pkt.startswith("qSupported"):
                reply("PacketSize=1000")
            elif pkt == "?":
                reply("S05")
            elif pkt == "g":
                reply("0" * 336)
            elif pkt[:1] in ("m", "M"):
                head, _, data = pkt[1:].partition(":")
                addr, size = (int(x, 16) for x in head.split(","))
                place = mem.find(addr, size)
                if not place:
                    reply("E01")
                elif pkt[0] == "m":
                    reply(bytes(place[0][place[1]:place[1] + size]).hex())
                else:
                    place[0][place[1]:place[1] + size] = bytes.fromhex(data)
                    reply("OK")
            elif pkt[:1] == "k":
                return
            else:
                reply("OK" if pkt[:1] in ("H", "D") else "")


def gdb_arm(gdb, elf, *cmds):
    """Подключает ARM gdb к свежей подставной памяти с образом elf, выполняет скрипт задач и cmds; возвращает вывод."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        threading.Thread(target=serve, args=(s, Memory(elf)), daemon=True).start()
        args = [gdb, "-nx", "-batch"]
        for c in (f"target remote 127.0.0.1:{s.getsockname()[1]}", f"source {GDB_SCRIPT}", *cmds):
            args += ["-ex", c]
        return run([*args, elf])[1]


def check_arm(k, gcc, gdb, d):
    """Собирает ядро с портом ARM_CM4F (-Os) и проверяет разбор структур указанным gdb на подставной памяти."""
    (d / "arm_main.c").write_text(ARM_MAIN, encoding="ascii")
    (d / "arm_setup.gdb").write_text(ARM_SETUP, encoding="ascii")
    elf = d / "arm.elf"
    port = "GCC/ARM_CM4F"
    code, out = run([gcc, "-mcpu=cortex-m4", "-mthumb", "-mfpu=fpv4-sp-d16", "-mfloat-abi=hard", "-Os", "-g", "-w", f"-I{d}",
                     f"-I{k / 'include'}", f"-I{k / 'portable' / port}", d / "arm_main.c", *sources(k, port), "--specs=nosys.specs",
                     "-nostartfiles", "-Wl,-e,main", "-Wl,-Ttext=0x08000000", "-Wl,-Tdata=0x20000000", "-o", elf])
    if code:
        print(out[:3000])
        sys.exit(2)
    setup = f"source {(d / 'arm_setup.gdb').as_posix()}"
    out = gdb_arm(gdb, elf, "rtos_tasks", setup, "rtos_tasks", "rtos_waits")
    before = len(failed)
    check("scheduler is NOT running" in out, "ARM: до запуска планировщика")
    check(re.search(r"^0x\w+ A +RUNNING0 prio +3/0 +stack min +100 B, now in PSP$", out, re.M) is not None, "ARM: задача A, запас 100 Б")
    check(re.search(r"^0x\w+ B +BLOCKED\* .*now +400 B  <-- .*NO FILL$", out, re.M) is not None, "ARM: задача B, SP на 400 Б выше дна, заливки нет")
    check(re.search(r"^B -> mutex \w+ held by A$", out, re.M) is not None, "ARM: B ждёт мьютекс у A")
    if len(failed) > before:
        print(out[:3000])
    check_where(k, gdb, elf, setup)


def check_where(k, gdb, elf, setup):
    """Проверяет rtos_where на кадрах трёх портов; как в настоящем ядре, LR указывает внутрь функции ядра, а не проекта.

    Раскладка кадра здесь составлена по словам заново; что порты ядра k сохраняют именно так, сверяется с их исходником.
    """
    push = {3: ("ARM_CM3/port.c", r"stmdb r0!, *\{ *r4-r11 *\}"), 4: ("ARM_CM4F/port.c", r"stmdb r0!, *\{ *r4-r11, *r14 *\}"),
            33: ("ARM_CM33_NTZ/non_secure/portasm.c", r"stmdb r0!, *\{ *r2-r11 *\}")}
    for port, (src, pat) in push.items():
        check(re.search(pat, (k / "portable/GCC" / src).read_text(encoding="utf8", errors="replace")) is not None, f"{src}: порядок сохранения регистров прежний")
    for port, fpu, pad in ((3, 0, 0), (4, 0, 0), (4, 1, 0), (4, 0, 1), (33, 0, 0), (33, 1, 1)):
        exc = (0xffffffbc if port == 33 else 0xfffffffd) - 16 * fpu
        regs = {3: [0] * 8, 4: [0] * 8 + [exc], 33: [0x20000000, exc] + [0] * 8}[port]
        words = [*regs, *[0] * 16 * fpu, 0, 0, 0, 0, 0, "(unsigned)&vTaskDelay + 63", "(unsigned)&vTaskDelay + 18", 0x01000000 | pad << 9,
                 *[0] * 18 * fpu, *[0] * pad, 0x1234, "((unsigned)&t + 20) | 1"]
        cmds = [setup, "set $w = (unsigned int *)$b->pxTopOfStack", *(f"set var $w[{i}] = {w}" for i, w in enumerate(words))]
        out = gdb_arm(gdb, elf, *cmds, f"rtos_where $b {port}", "echo ==WRONG\\n", f"rtos_where $b {4 if port != 4 else 33}",
                      "echo ==RUN\\n", f"rtos_where $a {port}", "echo ==USAGE\\n", "rtos_where $b")
        good, _, rest = out.partition("==WRONG")
        wrong, _, rest = rest.partition("==RUN")
        ok = re.search(r"^PC 0x\w+ vTaskDelay \+ 18 .*\nLR 0x\w+ vTaskDelay \+ 6[23] .*\ntask stack.*\n0x\w+[^\n]*:\s+0x1234\s+0x\w+ <t\+\d+>", good, re.M)
        check(ok is not None, f"rtos_where: порт {port}, FPU {fpu}, выравнивание {pad}: PC в ядре, вызвавшая t в начале стека")
        check("NOT CHECKED" in wrong and "PC 0x" not in wrong, f"rtos_where: кадр порта {port} с чужим номером порта отвергнут")
        check("task is RUNNING" in rest.partition("==USAGE")[0] and "usage:" in rest, "rtos_where: выполняющаяся задача и нехватка параметра названы")
        if ok is None:
            print(good[-3000:])


def verdict(bad, skipped):
    """Итог и код выхода: расхождения - 1; без них, но с пропущенными проверками - 2; всё проверено и сошлось - 0."""
    if bad:
        return f"провалов {len(bad)}", 1
    return ("проверено НЕ ВСЁ, остальное сошлось", 2) if skipped else ("всё сошлось", 0)


def main():
    """Разбирает параметры, проводит все проверки, возвращает код выхода (0, 1 или 2)."""
    ap = argparse.ArgumentParser(description="Самопроверка freertos_tasks.gdb")
    ap.add_argument("--kernel", required=True, type=Path)
    ap.add_argument("--mingw", required=True, type=Path)
    ap.add_argument("--arm-gcc")
    ap.add_argument("--arm-gdb", action="append", default=[])
    a = ap.parse_args()
    k, gcc, gdb = a.kernel.resolve(), a.mingw / "gcc.exe", a.mingw / "gdb.exe"
    for p in (k / "tasks.c", k / "portable/MSVC-MingW/port.c", gcc, gdb, *map(Path, [a.arm_gcc] if a.arm_gcc else []), *map(Path, a.arm_gdb)):
        if not p.exists():
            print("нет файла", p)
            return 2
    ver = re.search(r'tskKERNEL_VERSION_NUMBER\s+"V(\d+)[^"]*"', (k / "include/task.h").read_text(encoding="utf8", errors="replace"))
    v11 = int(ver[1]) >= 11
    print("ядро", ver[0].split('"')[1])
    d = Path(tempfile.mkdtemp(prefix="frt_"))
    try:
        (d / "FreeRTOSConfig.h").write_text(CONFIG, encoding="ascii")
        (d / "timeapi.h").write_text(TIMEAPI, encoding="ascii")
        exe = build_host(k, gcc, d, "host.exe")
        wrap = build_host(k, gcc, d, "wrap.exe", ["-DconfigINITIAL_TICK_COUNT=0xffffff00UL"])
        for e, text in ((exe, "опыты с ядром"), (wrap, "те же опыты через переполнение тика")):
            code, out = run([e, "claims"])
            print(out.strip())
            check(code == 0 and "RESULT OK" in out, text)
        check_scene(gdb, exe, v11)
        check_broken(gdb, exe)
        print("-- вариант с массивом pxCurrentTCBs[1]")
        check_scene(gdb, build_host(k, gcc, d, "array.exe", array_dir=array_copy(k, d)), v11, ["set $rtos_cores = 1"])
        check([verdict(*v)[1] for v in (([], []), ([], ["x"]), (["x"], ["x"]))] == [0, 2, 1], "пропущенная проверка не даёт кода 0")
        skipped = [] if a.arm_gcc and a.arm_gdb else ["разбор структур и кадров ARM (нужны и --arm-gcc, и --arm-gdb)"]
        if not skipped:
            for g in a.arm_gdb:
                print("--", Path(g).name)
                check_arm(k, a.arm_gcc, g, d)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    for s in skipped:
        print("НЕ ПРОВЕРЕНО:", s)
    text, code = verdict(failed, skipped)
    print("ИТОГ:", text)
    return code


if __name__ == "__main__":
    sys.exit(main())
