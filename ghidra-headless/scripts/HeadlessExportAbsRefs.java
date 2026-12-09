// Выгрузить все обращения кода к абсолютным адресам памяти (глобальные переменные CoDeSys) в CSV.
// Строка: адрес_инструкции;функция;мнемоника;абсолютный_адрес;размер_операнда_байт;чтение/запись
// Аргумент скрипта: путь к выходному CSV.
// ЧИТАЕТ базу Ghidra (инструкции и операнды); ПИШЕТ только выходной файл.
// Зачем: по размерам обращений подбирается база областей данных VARLIST (адрес = база + смещение).
//@category Headless
//@author Claude

import ghidra.app.script.GhidraScript;
import ghidra.program.model.lang.OperandType;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.Instruction;
import ghidra.program.model.scalar.Scalar;

import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;

public class HeadlessExportAbsRefs extends GhidraScript {

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        String out = args.length > 0 ? args[0] : askString("Файл", "Куда записать CSV?");
        int n = 0;
        try (PrintWriter w = new PrintWriter(out, StandardCharsets.UTF_8)) {
            w.println("insn;func;mnem;addr;size;op");
            for (Instruction ins : currentProgram.getListing().getInstructions(true)) {
                if (monitor.isCancelled()) {
                    break;
                }
                for (int op = 0; op < ins.getNumOperands(); op++) {
                    int t = ins.getOperandType(op);
                    // Интересуют только операнды-память без регистров: [imm32]
                    if ((t & OperandType.DYNAMIC) != 0 || (t & OperandType.ADDRESS) == 0) {
                        continue;
                    }
                    if ((t & OperandType.INDIRECT) == 0 && (t & OperandType.DATA) == 0) {
                        // lea без разыменования тоже берём — это взятие адреса переменной
                        if (!ins.getMnemonicString().equalsIgnoreCase("LEA")) {
                            continue;
                        }
                    }
                    Object[] objs = ins.getOpObjects(op);
                    Long abs = null;
                    for (Object o : objs) {
                        if (o instanceof ghidra.program.model.address.Address a) {
                            abs = a.getOffset();
                        } else if (o instanceof Scalar s) {
                            abs = s.getUnsignedValue();
                        } else {
                            abs = null;
                            break; // есть регистр — не абсолютный адрес
                        }
                    }
                    if (abs == null) {
                        continue;
                    }
                    // Размер операнда: по второму операнду-регистру или по префиксу в тексте (byte/word/dword ptr)
                    String txt = ins.getDefaultOperandRepresentation(op).toLowerCase();
                    int size = txt.contains("byte") ? 1 : txt.contains("qword") ? 8 : txt.contains("dword") ? 4
                        : txt.contains("word") ? 2 : txt.contains("tword") ? 10 : 0;
                    Function f = getFunctionContaining(ins.getAddress());
                    String rw = op == 0 && ins.getNumOperands() > 1 && !ins.getMnemonicString().startsWith("CMP")
                        && !ins.getMnemonicString().startsWith("TEST") ? "W" : "R";
                    w.println(ins.getAddress() + ";" + (f == null ? "" : f.getName()) + ";" + ins.getMnemonicString()
                        + ";" + Long.toHexString(abs) + ";" + size + ";" + rw);
                    n++;
                }
            }
        }
        println("Абсолютных обращений: " + n + " → " + out);
    }
}
