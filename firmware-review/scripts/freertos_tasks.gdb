# Снимок задач FreeRTOS из остановленной цели: состояния, приоритеты, запас стека, кто чего ждёт.
#
# Написано на языке команд gdb, без Python: arm-none-eabi-gdb из Arm GNU Toolchain 14.2 и STM32CubeIDE 2.1.1
# собраны без него («Python scripting is not supported in this copy of GDB», проверено 01.01.2027).
#
# Только ЧИТАЕТ память цели, ничего не пишет и не запускает. Цель должна быть остановлена.
# Нужен ELF той же сборки с отладочной информацией (-g) для tasks.c и queue.c.
#
# Запуск:
#   (gdb) source freertos_tasks.gdb
#   (gdb) set $rtos_cores = 2     # только если в ядре массив pxCurrentTCBs: ESP-IDF (и при одном ядре - тогда 1), SMP V11
#   (gdb) rtos_tasks              # таблица задач
#   (gdb) rtos_waits              # кто какой мьютекс или очередь ждёт, поиск взаимной блокировки
#   (gdb) rtos_where 0xTCB 4      # где уснула задача; порт: 3 - ARM_CM3, 4 - ARM_CM4F/CM7, 33 - ARM_CM33_NTZ/CM55_NTZ
#
# Вывод намеренно латиницей: консоль gdb в Windows портит кириллицу.
# Проверено 01.01.2027: ядра V10.5.1 и V11.1.0. На работающем ядре - порт MSVC-MingW (32 бит), gdb 7.6.1, сверка с
# uxTaskGetSystemState(), в том числе с массивом pxCurrentTCBs[1]. На ELF порта ARM_CM4F (-Os -g) - arm-none-eabi-gdb 14.2
# и из STM32CubeIDE 2.1.1, память и кадры rtos_where подставные. На плате и с ESP-IDF не проверено.
# Самопроверка: freertos_selftest.py рядом.
# Сборка с -flto убирает часть переменных ядра («value has been optimized out»): отлаживать без LTO.
# Нужны в сборке configUSE_MUTEXES = 1 и уведомления задач (включены по умолчанию): без них gdb ответит
# «There is no member named ...».
# Ограничения: стек растёт вниз (portSTACK_GROWTH < 0); узел списка без MPU-обёрток.

# 0 - в ядре одна переменная pxCurrentTCB; N > 0 - массив pxCurrentTCBs[N].
set $rtos_cores = 0
# Предел прохода по списку: испорченный список не должен зациклить отладчик.
set $rtos_limit = 200

# rtos__evlist TCB : $rtos_l = адрес списка событий, в котором стоит задача, или 0.
# Имя поля зависит от сборки: pxContainer, а при configENABLE_BACKWARD_COMPATIBILITY = 1 (по умолчанию в ядре, не в
# ESP-IDF) макрос FreeRTOS.h превращает его в pvContainer. Поэтому поле берётся по месту - сразу за pvOwner.
define rtos__evlist
  set $rtos_l = *(char **)((char *)&($arg0)->xEventListItem.pvOwner + sizeof(void *))
end

# rtos__is_running TCB : ставит $rtos_run = номер ядра, на котором задача выполняется, или -1.
define rtos__is_running
  set $rtos_run = -1
  if $rtos_cores == 0
    if (unsigned long)pxCurrentTCB == (unsigned long)($arg0)
      set $rtos_run = 0
    end
  else
    set $rtos_c = 0
    while $rtos_c < $rtos_cores
      if (unsigned long)pxCurrentTCBs[$rtos_c] == (unsigned long)($arg0)
        set $rtos_run = $rtos_c
      end
      set $rtos_c = $rtos_c + 1
    end
  end
end

# rtos__stack TCB : запас стека в БАЙТАХ.
#   $rtos_min  - минимум за всё время: длина нетронутой заливки 0xA5 от дна стека (как uxTaskGetStackHighWaterMark,
#                но та делит на sizeof(StackType_t));
#   $rtos_now  - запас по сохранённому SP; у выполняющейся задачи он устарел (SP сейчас в регистрах ядра).
# Заливка есть, только если configCHECK_FOR_STACK_OVERFLOW > 1, configUSE_TRACE_FACILITY = 1 или включена
# INCLUDE_uxTaskGetStackHighWaterMark(2); иначе $rtos_min будет 0 у всех задач.
define rtos__stack
  set $rtos_b = (unsigned char *)($arg0)->pxStack
  set $rtos_e = (unsigned char *)($arg0)->pxTopOfStack
  set $rtos_now = (long)($rtos_e - $rtos_b)
  set $rtos_p = $rtos_b
  # Сначала словами: по SWD каждое чтение - отдельный обмен, побайтно вышло бы вчетверо дольше.
  while ($rtos_p + 4 <= $rtos_e) && (*(unsigned int *)$rtos_p == 0xa5a5a5a5)
    set $rtos_p = $rtos_p + 4
  end
  while ($rtos_p < $rtos_e) && (*$rtos_p == 0xa5)
    set $rtos_p = $rtos_p + 1
  end
  set $rtos_min = (long)($rtos_p - $rtos_b)
end

# rtos__queue_of TCB : по списку событий задачи находит очередь или мьютекс, которого она ждёт.
#   $rtos_kind: 0 - не ждёт объекта, 1 - мьютекс, 2 - приём из очереди или семафор, 3 - отправка в полную очередь,
#               4 - список не от очереди (группа событий и прочее);
#   $rtos_q - адрес Queue_t, $rtos_own - держатель мьютекса.
# Адрес очереди вычисляется назад от адреса списка, поэтому догадка проверяется: в обоих списках настоящей очереди
# концевой элемент хранит наибольший тик (как в любом списке ядра), а счётчик сообщений равен 0 (ждут приёма)
# или длине (ждут места). У мьютекса вдобавок pcHead = 0, длина 1, размер элемента 0.
define rtos__queue_of
  set $rtos_kind = 0
  set $rtos_own = (TCB_t *)0
  rtos__evlist $arg0
  # Уже разбужена при остановленном планировщике: стоит в xPendingReadyList и ничего не ждёт.
  if ($rtos_l >= (char *)&xPendingReadyList) && ($rtos_l < (char *)&xPendingReadyList + sizeof(xPendingReadyList))
    set $rtos_l = 0
  end
  if $rtos_l != 0
    set $rtos_kind = 4
    set $rtos_q = (Queue_t *)($rtos_l - (unsigned long)&((Queue_t *)0)->xTasksWaitingToReceive)
    set $rtos_mx = pxReadyTasksLists[0].xListEnd.xItemValue
    if ($rtos_q->xTasksWaitingToSend.xListEnd.xItemValue == $rtos_mx) && ($rtos_q->uxLength > 0) && ($rtos_q->uxMessagesWaiting == 0)
      set $rtos_kind = 2
      if ($rtos_q->pcHead == 0) && ($rtos_q->uxLength == 1) && ($rtos_q->uxItemSize == 0)
        set $rtos_kind = 1
        set $rtos_own = (TCB_t *)$rtos_q->u.xSemaphore.xMutexHolder
      end
    else
      set $rtos_q = (Queue_t *)($rtos_l - (unsigned long)&((Queue_t *)0)->xTasksWaitingToSend)
      if ($rtos_q->xTasksWaitingToReceive.xListEnd.xItemValue == $rtos_mx) && ($rtos_q->uxLength > 0) && ($rtos_q->uxMessagesWaiting == $rtos_q->uxLength)
        set $rtos_kind = 3
      end
    end
  end
end

# rtos__row TCB СПИСОК : одна строка таблицы.
# СПИСОК: 1 - готовые, 2 - ожидание с таймаутом, 3 - приостановленные, 4 - удалённые, ждут idle.
# В списке приостановленных лежат и задачи, ждущие с portMAX_DELAY: их настоящее состояние BLOCKED,
# отличие - непустой список событий или ожидание уведомления (ucNotifyState = 1), как в eTaskGetState().
define rtos__row
  set $rtos_s = $arg1
  set $rtos_forever = 0
  rtos__evlist $arg0
  set $rtos_ev = $rtos_l
  if $rtos_s == 3
    if $rtos_ev != 0
      set $rtos_s = 2
      set $rtos_forever = 1
    else
      # Приведение к байтам годится и для массива (V10.4.0 и новее), и для одиночного поля старых ядер.
      set $rtos_i = 0
      while $rtos_i < sizeof(($arg0)->ucNotifyState)
        if ((unsigned char *)&($arg0)->ucNotifyState)[$rtos_i] == 1
          set $rtos_s = 2
          set $rtos_forever = 1
        end
        set $rtos_i = $rtos_i + 1
      end
    end
  end
  # Разбужена, пока планировщик был остановлен: по спискам ещё ждёт, на деле готова.
  if ($rtos_ev >= (char *)&xPendingReadyList) && ($rtos_ev < (char *)&xPendingReadyList + sizeof(xPendingReadyList))
    set $rtos_s = 1
    set $rtos_forever = 0
  end
  rtos__is_running $arg0
  rtos__stack $arg0
  printf "0x%08lx %-16s ", (unsigned long)($arg0), ($arg0)->pcTaskName
  if $rtos_run >= 0
    printf "RUNNING%d ", $rtos_run
  else
    if $rtos_s == 1
      printf "READY    "
    end
    if $rtos_s == 2
      if $rtos_forever
        printf "BLOCKED* "
      else
        printf "BLOCKED  "
      end
    end
    if $rtos_s == 3
      printf "SUSPEND  "
    end
    if $rtos_s == 4
      printf "DELETED  "
    end
  end
  printf "prio %2lu/%-2lu stack min %5ld B, ", (unsigned long)($arg0)->uxPriority, (unsigned long)($arg0)->uxBasePriority, $rtos_min
  # У выполняющейся задачи pxTopOfStack остался от прошлого переключения: выдавать его за текущий запас нельзя.
  if $rtos_run >= 0
    printf "now in PSP"
  else
    printf "now %5ld B", $rtos_now
  end
  if $rtos_now < 0
    printf "  <-- SP BELOW STACK"
  else
    if $rtos_min < 16
      printf "  <-- NO RESERVE OR NO FILL"
    end
  end
  printf "\n"
end

# rtos__chain TCB : цепочка «задача - мьютекс - держатель - ...» до свободной задачи или возврата к началу.
define rtos__chain
  rtos__queue_of $arg0
  if $rtos_kind != 0
    printf "%s", ($arg0)->pcTaskName
    if $rtos_kind == 2
      printf " waits RECEIVE/TAKE on queue 0x%lx (length %lu)", (unsigned long)$rtos_q, (unsigned long)$rtos_q->uxLength
    end
    if $rtos_kind == 3
      printf " waits SEND on FULL queue 0x%lx (length %lu)", (unsigned long)$rtos_q, (unsigned long)$rtos_q->uxLength
    end
    if $rtos_kind == 4
      printf " waits on list 0x%lx (not a queue: event group?)", (unsigned long)$rtos_l
    end
    set $rtos_hop = 0
    while ($rtos_kind == 1) && ($rtos_hop < 10)
      printf " -> mutex 0x%lx", (unsigned long)$rtos_q
      if $rtos_own == 0
        printf " (free)"
        set $rtos_kind = 0
      else
        printf " held by %s", $rtos_own->pcTaskName
        if (unsigned long)$rtos_own == (unsigned long)($arg0)
          printf "  <-- DEADLOCK"
          set $rtos_kind = 0
        else
          # Копия: следующий вызов перезаписывает $rtos_own.
          set $rtos_nx = $rtos_own
          rtos__queue_of $rtos_nx
        end
      end
      set $rtos_hop = $rtos_hop + 1
    end
    # Сама задача не в кольце, но ждёт того, кто в кольце.
    if $rtos_hop == 10
      printf " ...  <-- BEHIND A DEADLOCK"
    end
    printf "\n"
  end
end

# rtos__walk &СПИСОК НОМЕР : обходит List_t. $rtos_mode: 0 - строка таблицы, 1 - цепочка ожидания.
define rtos__walk
  set $rtos_n = ($arg0)->uxNumberOfItems
  set $rtos_it = (ListItem_t *)($arg0)->xListEnd.pxNext
  if $rtos_n > $rtos_limit
    printf "list 0x%lx: %lu items - list is corrupted or RAM is not initialised\n", (unsigned long)($arg0), (unsigned long)$rtos_n
    set $rtos_n = 0
  end
  while $rtos_n > 0
    set $rtos_t = (TCB_t *)$rtos_it->pvOwner
    if $rtos_mode == 0
      rtos__row $rtos_t $arg1
    else
      rtos__chain $rtos_t
    end
    set $rtos_seen = $rtos_seen + 1
    set $rtos_it = (ListItem_t *)$rtos_it->pxNext
    set $rtos_n = $rtos_n - 1
  end
end

# rtos__all : обходит все списки ядра. До запуска планировщика выходит сразу: списки ещё не созданы.
# xTasksWaitingTermination и xSuspendedTaskList есть не в каждой сборке (INCLUDE_vTaskDelete, INCLUDE_vTaskSuspend),
# поэтому они последние: ошибка «No symbol» оборвёт только хвост, напечатанное выше верно.
define rtos__all
  set $rtos_seen = 0
  if xSchedulerRunning == 0
    printf "scheduler is NOT running (vTaskStartScheduler not reached or returned: heap?)\n"
  else
    set $rtos_pr = (int)(sizeof(pxReadyTasksLists) / sizeof(pxReadyTasksLists[0])) - 1
    while $rtos_pr >= 0
      rtos__walk &pxReadyTasksLists[$rtos_pr] 1
      set $rtos_pr = $rtos_pr - 1
    end
    rtos__walk pxDelayedTaskList 2
    rtos__walk pxOverflowDelayedTaskList 2
    rtos__walk &xSuspendedTaskList 3
    rtos__walk &xTasksWaitingTermination 4
  end
end

define rtos_tasks
  set $rtos_mode = 0
  printf "tick %lu, tasks %lu, scheduler suspended ", (unsigned long)xTickCount, (unsigned long)uxCurrentNumberOfTasks
  output uxSchedulerSuspended
  printf "\n"
  rtos__all
  if xSchedulerRunning != 0
    if $rtos_seen == uxCurrentNumberOfTasks
      printf "total %d = kernel counter, lists are consistent\n", $rtos_seen
    else
      printf "total %d, kernel counter %lu - MISMATCH: stopped inside the kernel or lists are corrupted\n", $rtos_seen, (unsigned long)uxCurrentNumberOfTasks
    end
  end
end
document rtos_tasks
Table of FreeRTOS tasks. BLOCKED* = blocked forever (portMAX_DELAY). prio = current/base. Stack reserve in BYTES.
Set $rtos_cores = N first if the kernel has pxCurrentTCBs[N] (ESP-IDF, SMP). Reads target memory only.
end

define rtos_waits
  set $rtos_mode = 1
  rtos__all
end
document rtos_waits
For every task blocked on a kernel object: queue or mutex address, mutex holder, chain of holders, DEADLOCK mark.
Reads target memory only.
end

# rtos_where TCB ПОРТ : где уснула невыполняющаяся задача. Печатает PC, LR и 40 слов её стека выше кадра переключения.
# Вызвавшая функция проекта видна только в стеке: LR перезаписан последним вызовом внутри функции ядра.
# Раскладка от pxTopOfStack вверх (PendSV портов V10.5.1 и V11.1.0, без MPU):
#   3  - r4-r11 (8 слов);  4 - r4-r11, EXC_RETURN (9);  33 - PSPLIM, EXC_RETURN, r4-r11 (10);
#   далее s16-s31 (16), если бит 4 EXC_RETURN = 0; аппаратный кадр 8 слов (с FPU 26); слово выравнивания, если бит 9 xPSR = 1.
# Кадр проверяется по виду EXC_RETURN и биту T в xPSR (у Cortex-M всегда 1): не сошлось - ответа нет, «NOT CHECKED».
define rtos_where
  if $argc != 2
    printf "usage: rtos_where TCB PORT (3 = ARM_CM3, 4 = ARM_CM4F/CM7, 33 = ARM_CM33_NTZ/CM55_NTZ without MPU)\n"
  else
    set $rtos_w = (unsigned int *)((TCB_t *)($arg0))->pxTopOfStack
    set $rtos_h = 0
    set $rtos_len = 8
    set $rtos_x = 0xffffffff
    if $arg1 == 3
      set $rtos_h = 8
    end
    if $arg1 == 4
      set $rtos_h = 9
      set $rtos_x = $rtos_w[8]
    end
    if $arg1 == 33
      set $rtos_h = 10
      set $rtos_x = $rtos_w[1]
    end
    if ($rtos_x & 0x10) == 0
      set $rtos_h = $rtos_h + 16
      set $rtos_len = 26
    end
    rtos__is_running (TCB_t*)($arg0)
    if $rtos_run >= 0
      printf "task is RUNNING: saved frame is stale, use bt\n"
    else
      if ($rtos_h < 8) || (($rtos_x & 0xffffff80) != 0xffffff80) || (($rtos_w[$rtos_h + 7] & 0x1000000) == 0)
        printf "NOT CHECKED: saved frame does not match port %d (wrong port number or damaged stack)\n", $arg1
      else
        printf "PC 0x%08x ", $rtos_w[$rtos_h + 6]
        info symbol $rtos_w[$rtos_h + 6]
        printf "LR 0x%08x ", $rtos_w[$rtos_h + 5]
        info symbol $rtos_w[$rtos_h + 5]
        printf "task stack above the frame, look for the caller:\n"
        x/40wa $rtos_w + $rtos_h + $rtos_len + (($rtos_w[$rtos_h + 7] >> 9) & 1)
      end
    end
  end
end
document rtos_where
rtos_where TCB PORT: PC, LR and stack words of a task that is not running. PORT: 3, 4 or 33 (see the file header).
Reads target memory only.
end
