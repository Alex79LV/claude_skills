// Разметить программу по CSV: метки, функции и комментарии из своих таблиц (второй проход «назвать и пересобрать»).
// Строка CSV: адрес;имя[;вид[;комментарий]]   вид: label (по умолчанию) | func | comment
//   адрес — шестнадцатеричный (0x1000A2C или 1000A2C) в адресном пространстве по умолчанию;
//   имя — допустимые знаки Ghidra; «.», «[», «]» и пробелы заменяются на «_» (как делает сама Ghidra);
//   строки с «#» в начале и заголовок «addr;…» пропускаются.
// Аргументы: один или несколько путей к CSV. Пример: -postScript HeadlessImportLabels.java C:\work\names.csv
// ЧИТАЕТ CSV; ПИШЕТ только базу Ghidra. Ошибочные строки пропускаются, их число печатается в конце.
//@category Headless
//@author Claude

import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.address.AddressSet;
import ghidra.program.model.listing.CodeUnit;
import ghidra.program.model.listing.Function;
import ghidra.program.model.symbol.SourceType;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

public class HeadlessImportLabels extends GhidraScript {

    @Override
    public void run() throws Exception {
        int ok = 0, bad = 0;
        for (String csv : getScriptArgs()) {
            for (String line : Files.readAllLines(Path.of(csv), StandardCharsets.UTF_8)) {
                String s = line.strip();
                if (s.isEmpty() || s.startsWith("#") || s.toLowerCase().startsWith("addr")) {
                    continue;
                }
                String[] f = s.split(";", 4);
                try {
                    Address a = toAddr(Long.parseUnsignedLong(f[0].replaceFirst("(?i)^0x", ""), 16));
                    String name = f[1].replaceAll("[.\\[\\] ]", "_");
                    String kind = f.length > 2 ? f[2].strip().toLowerCase() : "label";
                    if (kind.equals("comment")) {
                        setPlateComment(a, f.length > 3 ? f[3] : f[1]);
                    } else if (kind.equals("func")) {
                        Function fn = getFunctionAt(a);
                        if (fn == null) {
                            new DisassembleCommand(new AddressSet(a), null, true).applyTo(currentProgram, monitor);
                            fn = createFunction(a, name);
                        }
                        if (fn == null) {
                            throw new IllegalStateException("функция не создана");
                        }
                        fn.setName(name, SourceType.USER_DEFINED);
                    } else {
                        createLabel(a, name, true, SourceType.USER_DEFINED);
                    }
                    if (f.length > 3 && !kind.equals("comment")) {
                        currentProgram.getListing().setComment(a, CodeUnit.EOL_COMMENT, f[3]);
                    }
                    ok++;
                } catch (Exception e) {
                    bad++;
                    if (bad <= 10) {
                        printerr("пропущено: " + line + " — " + e.getMessage());
                    }
                }
            }
        }
        println("Размечено: " + ok + ", пропущено: " + bad);
    }
}
