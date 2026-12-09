// Выгрузить декомпиляцию (псевдокод C) всех функций программы в один текстовый файл — для Ghidra без окна
// (analyzeHeadless … -postScript DumpDecompiled.java <выходной_файл>) или из Script Manager.
// Аргумент скрипта: путь к выходному файлу; без аргумента скрипт спросит его.
// ЧИТАЕТ базу Ghidra; ПИШЕТ только выходной файл (UTF-8). Функция, которая не декомпилировалась за 30 с,
// отмечается строкой «// ОШИБКА: …», выгрузка идёт дальше.
// Заголовок каждой функции: «// ===== имя @ адрес (N байт)» — по нему удобно искать grep-ом и резать файл.
//@category Analysis
//@author Claude

import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.Function;

import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;

public class DumpDecompiled extends GhidraScript {

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        String out = args.length > 0 ? args[0] : askString("Файл", "Куда записать декомпиляцию?");
        DecompInterface dec = new DecompInterface();
        dec.openProgram(currentProgram);
        int ok = 0, bad = 0;
        try (PrintWriter w = new PrintWriter(out, StandardCharsets.UTF_8)) {
            w.println("// Декомпиляция " + currentProgram.getName() + " — функций: "
                + currentProgram.getFunctionManager().getFunctionCount());
            for (Function f : currentProgram.getFunctionManager().getFunctions(true)) {
                if (monitor.isCancelled()) {
                    break;
                }
                w.println();
                w.println("// ===== " + f.getName() + " @ " + f.getEntryPoint() + " (" + f.getBody().getNumAddresses()
                    + " байт)");
                // 30 с на функцию: большие функции (автоматы, разборщики) декомпилируются долго
                DecompileResults r = dec.decompileFunction(f, 30, monitor);
                if (r != null && r.decompileCompleted() && r.getDecompiledFunction() != null) {
                    w.println(r.getDecompiledFunction().getC());
                    ok++;
                } else {
                    w.println("// ОШИБКА: " + (r == null ? "нет результата" : r.getErrorMessage()));
                    bad++;
                }
            }
        }
        dec.dispose();
        println("Декомпилировано: " + ok + ", ошибок: " + bad + " → " + out);
    }
}
