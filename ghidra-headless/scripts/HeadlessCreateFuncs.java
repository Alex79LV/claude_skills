// Создать функции по байтовому прологу в «сыром» образе (загружен BinaryLoader без анализа, вызовы через таблицы).
// Аргументы скрипта (необязательные): шестнадцатеричный пролог и выравнивание адреса, байт.
//   x86 cdecl:   55 8B EC  (push ebp; mov ebp,esp) — по умолчанию, выравнивание 1;
//   ARM (APCS):  0D C0 A0 E1 (mov ip,sp), выравнивание 4.
// Пример headless: -postScript HeadlessCreateFuncs.java 0DC0A0E1 4
// ЧИТАЕТ байты программы; ПИШЕТ только базу Ghidra (инструкции и функции), файл на диске не меняется.
// Повторный запуск безопасен: адреса, где функция уже есть, пропускаются.
//@category Headless
//@author Claude

import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.address.AddressSet;
import ghidra.program.model.mem.Memory;
import ghidra.program.model.mem.MemoryBlock;

import java.util.HexFormat;

public class HeadlessCreateFuncs extends GhidraScript {

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        byte[] pat = HexFormat.of().parseHex(args.length > 0 ? args[0].replace(" ", "") : "558BEC");
        int align = args.length > 1 ? Integer.parseInt(args[1]) : 1;
        Memory mem = currentProgram.getMemory();
        int found = 0, created = 0;
        for (MemoryBlock b : mem.getBlocks()) {
            if (!b.isInitialized()) {
                continue;
            }
            Address cur = b.getStart();
            Address end = b.getEnd();
            // findBytes возвращает следующий адрес совпадения или null
            while (cur != null && cur.compareTo(end) <= 0 && !monitor.isCancelled()) {
                Address hit = mem.findBytes(cur, end, pat, null, true, monitor);
                if (hit == null) {
                    break;
                }
                cur = hit.add(1);
                if (hit.getOffset() % align != 0) {
                    continue;   // совпадение посреди инструкции/данных
                }
                found++;
                if (getFunctionAt(hit) == null) {
                    // сначала код (иначе createFunction не найдёт тело), затем функция
                    new DisassembleCommand(new AddressSet(hit), null, true).applyTo(currentProgram, monitor);
                    if (createFunction(hit, null) != null) {
                        created++;
                    }
                }
            }
        }
        println("Прологов найдено: " + found + ", функций создано: " + created);
    }
}
