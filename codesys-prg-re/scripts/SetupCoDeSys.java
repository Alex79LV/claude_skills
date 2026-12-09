// Подготовка образа CoDeSys 2.3 SP RTE (x86, DEFAULT.PRG) в Ghidra: таблица POU, внешние функции, области данных,
// имена переменных. Аргументы: symbols.csv (prg_symbols.py) и необязательно locals.csv (prg_locals.py).
//
// Ожидает, что файл загружен как сырой x86-32 с базой 0x10000000 (код = 0x10000000 + смещение в файле).
// ПИШЕТ только в базу Ghidra:
//   - блок POUTAB от 0 до наименьшей базы области (только чтение): указатели на POU и внешние функции в ячейках 4*i,
//     размеры POU в 0x2000+4*i, базы областей в таблице баз. Только чтение — чтобы декомпилятор подставлял
//     адрес из ячейки как константу и показывал `call [0x408]` как вызов TON;
//   - блок EXT 0x20000000: заглушки внешних функций, по 4 байта на слот;
//   - по блоку без содержимого на каждую область из строк AREA (до следующей базы, последний — 0x40000 байт);
//   - функции по адресам POU с прототипами __cdecl по числу аргументов; метки и типы переменных.
// Ошибки отдельных меток (недопустимое имя, занятый адрес) пропускаются, их число печатается в конце.
//@category CoDeSys
//@author Claude

import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.address.AddressSet;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.Function;
import ghidra.program.model.mem.Memory;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.symbol.SourceType;
import ghidra.program.model.symbol.SymbolUtilities;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

public class SetupCoDeSys extends GhidraScript {

    static final long CODE_BASE = 0x10000000L;  // база загрузки кода в Ghidra
    static final long EXT_BASE = 0x20000000L;   // заглушки внешних функций

    @Override
    public void run() throws Exception {
        // Аргументы: symbols.csv и необязательно locals.csv (поля экземпляров программ, prg_locals.py).
        // Строки второго файла дописываются к первому без его заголовка.
        String[] args = getScriptArgs();
        String csv = args.length > 0 ? args[0] : askString("CSV", "Путь к symbols.csv");
        List<String> lines = new java.util.ArrayList<>(Files.readAllLines(Path.of(csv), StandardCharsets.UTF_8));
        for (int i = 1; i < args.length; i++) {
            List<String> more = Files.readAllLines(Path.of(args[i]), StandardCharsets.UTF_8);
            lines.addAll(more.subList(1, more.size()));
        }
        Memory mem = currentProgram.getMemory();

        // 1. Блоки памяти. Базы областей — из строк AREA (prg_symbols.py находит их в коде).
        java.util.TreeMap<Long, Integer> areas = new java.util.TreeMap<>();
        for (String line : lines) {
            String[] f = line.split(";", -1);
            if (f[0].equals("AREA")) {
                areas.put(Long.parseLong(f[2], 16), Integer.parseInt(f[1]));
            }
        }
        if (areas.isEmpty()) {
            throw new IllegalStateException("в CSV нет строк AREA — базы областей не найдены, см. FORMAT.md");
        }
        long low = areas.firstKey();
        MemoryBlock tab = mem.createInitializedBlock("POUTAB", toAddr(0), low, (byte) 0, monitor, false);
        for (var e : areas.entrySet()) {
            Long next = areas.higherKey(e.getKey());
            long size = next == null ? 0x40000 : next - e.getKey();
            mem.createUninitializedBlock("AREA" + e.getValue(), toAddr(e.getKey()), size, false);
        }
        MemoryBlock ext = mem.createInitializedBlock("EXT", toAddr(EXT_BASE), 0x1000, (byte) 0xC3, monitor, false);
        ext.setWrite(false);

        int pou = 0, exts = 0, vars = 0, bad = 0;
        for (String line : lines.subList(1, lines.size())) {
            String[] f = line.split(";", -1);
            if (f.length < 5) {
                continue;
            }
            String kind = f[0];
            int slot = Integer.parseInt(f[1]);
            long addr = Long.parseLong(f[2], 16);
            String name = SymbolUtilities.replaceInvalidChars(f[4], true);
            try {
                switch (kind) {
                    case "POU", "INIT" -> {
                        Address a = toAddr(CODE_BASE + addr);
                        new DisassembleCommand(new AddressSet(a), null, true).applyTo(currentProgram, monitor);
                        Function fn = getFunctionAt(a);
                        if (fn == null) {
                            fn = createFunction(a, name);
                        }
                        if (fn != null) {
                            fn.setName(name, SourceType.USER_DEFINED);
                            if (!f[5].isEmpty()) {
                                fn.setComment(f[5]);
                            }
                            setProto(fn, f);
                        }
                        if (kind.equals("POU")) {
                            putSlot(mem, slot, CODE_BASE + addr, "p" + name, fn);
                            mem.setInt(toAddr(0x2000 + 4L * slot), (int) Long.parseLong(f[3], 16));
                        }
                        pou++;
                    }
                    case "EXT" -> {
                        Address a = toAddr(EXT_BASE + 4L * slot);
                        new DisassembleCommand(new AddressSet(a), null, true).applyTo(currentProgram, monitor);
                        Function fn = createFunction(a, name);
                        if (fn != null) {
                            fn.setComment("внешняя функция SP RTE, слот " + slot);
                            setProto(fn, f);
                        }
                        putSlot(mem, slot, EXT_BASE + 4L * slot, "p" + name, fn);
                        exts++;
                    }
                    case "VAR" -> {
                        Address a = toAddr(addr);
                        createLabel(a, name, true, SourceType.USER_DEFINED);
                        DataType dt = typeOf(f[5], Integer.parseInt(f[3]));
                        if (dt != null) {
                            clearListing(a, a.add(dt.getLength() - 1));
                            createData(a, dt);
                        }
                        vars++;
                    }
                    default -> {
                    }
                }
            } catch (Exception e) {
                bad++;
            }
        }
        // Таблица — только чтение: тогда декомпилятор подставляет адрес из ячейки как константу
        tab.setWrite(false);
        println("POU: " + pou + ", внешних: " + exts + ", переменных: " + vars + ", пропущено: " + bad);
    }

    /**
     * Прототип по числу аргументов из CSV (колонка nargs): __cdecl, все аргументы по 4 байта в стеке.
     * Код CoDeSys кладёт в стек указатель на экземпляр блока или аргументы функции и после вызова сам чистит стек
     * (`add esp, N`). При одном аргументе это почти всегда экземпляр блока — он называется inst.
     * nargs = -1 (функцию через таблицу не вызывают, например PLC_PRG — её зовёт задача) — прототип не трогаем.
     */
    private void setProto(Function fn, String[] f) throws Exception {
        if (f.length < 7 || f[6].isEmpty()) {
            return;
        }
        int n = Integer.parseInt(f[6]);
        if (n < 0) {
            return;
        }
        java.util.List<ghidra.program.model.listing.Variable> ps = new java.util.ArrayList<>();
        for (int i = 0; i < n; i++) {
            String pn = n == 1 ? "inst" : "a" + (i + 1);
            ps.add(new ghidra.program.model.listing.ParameterImpl(pn, Undefined4DataType.dataType, currentProgram));
        }
        fn.updateFunction("__cdecl", null, ps, Function.FunctionUpdateType.DYNAMIC_STORAGE_ALL_PARAMS, true,
            SourceType.USER_DEFINED);
    }

    /**
     * Записать в ячейку таблицы 4*slot указатель на функцию и подписать ячейку.
     * Ячейка получает тип «указатель на сигнатуру этой функции»: тогда декомпилятор знает у вызова `call [ячейка]`
     * число аргументов и то, что стек чистит вызывающий (__cdecl). Без этого Ghidra считает вызов __stdcall,
     * и учёт стека в вызывающей функции сбивается на каждом вызове.
     */
    private void putSlot(Memory mem, int slot, long target, String label, Function fn) throws Exception {
        Address cell = toAddr(4L * slot);
        mem.setInt(cell, (int) target);
        clearListing(cell, cell.add(3));
        DataType pt = fn == null ? new Pointer32DataType()
            : new PointerDataType(new FunctionDefinitionDataType(fn, false), 4);
        createData(cell, pt);
        createLabel(cell, SymbolUtilities.replaceInvalidChars(label, true), true, SourceType.USER_DEFINED);
    }

    /** Тип данных Ghidra по типу МЭК и размеру; null — оставить без типа (структуры DATA, строки). */
    private DataType typeOf(String iec, int size) {
        return switch (iec) {
            case "BOOL" -> BooleanDataType.dataType;
            case "BYTE", "USINT" -> ByteDataType.dataType;
            case "SINT" -> SignedByteDataType.dataType;
            case "WORD", "UINT" -> WordDataType.dataType;
            case "INT" -> ShortDataType.dataType;
            case "DWORD", "UDINT", "TIME", "DT", "TOD", "DATE" -> DWordDataType.dataType;
            case "DINT" -> IntegerDataType.dataType;
            case "REAL" -> FloatDataType.dataType;
            case "LREAL" -> DoubleDataType.dataType;
            // поле экземпляра программы с указателем на глобальную переменную (derive_locals.py)
            case "PTR" -> new PointerDataType(ByteDataType.dataType, 4);
            default -> null;
        };
    }
}
