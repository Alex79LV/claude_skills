// Выгрузить декомпиляцию (псевдокод C) всех функций программы в один текстовый файл.
// Аргумент скрипта: путь к выходному файлу (в headless: -postScript HeadlessDumpDecompiled.java C:\путь\out.c).
// ЧИТАЕТ базу Ghidra; ПИШЕТ только выходной файл. Функции, которые не декомпилировались, отмечаются строкой «// ОШИБКА».
//@category Headless
//@author Claude

import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.Function;

import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;

public class HeadlessDumpDecompiled extends GhidraScript {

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
                // 30 с на функцию: большие POU CoDeSys декомпилируются долго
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
