// Заменить байты в БАЗЕ Ghidra по шаблону с подстановочными знаками (файл на диске не меняется).
// Нужен, когда в коде стоят слова, которые Ghidra считает «плохой инструкцией» и обрывает на них функцию:
// например, у CoDeSys для ARM после каждого вызова `mov pc, rN` лежит метка F0000000 (условие NV),
// и без замены на NOP каждая функция заканчивается на первом вызове (halt_baddata).
// Аргументы: шаблон hex (пробелы допустимы, «?» — любая полубайтовая цифра), смещение замены в шаблоне (байт),
//            замена hex, выравнивание начала совпадения (байт, по умолчанию 1).
//   Пример (ARM LE, слова записаны байтами по порядку в памяти):
//   -preScript HeadlessPatchBytes.java "0?F0A0E1 000000F0" 4 0000A0E1 4      ; mov pc,rN + F0000000 → nop
// Запускать как -preScript (до создания функций) или -postScript перед HeadlessCreateFuncs.
// У каждой замены ставится комментарий с исходными байтами. Повторный запуск безопасен (шаблон уже не совпадёт).
//@category Headless
//@author Claude

import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.CodeUnit;
import ghidra.program.model.mem.Memory;
import ghidra.program.model.mem.MemoryBlock;

import java.util.HexFormat;

public class HeadlessPatchBytes extends GhidraScript {

    @Override
    public void run() throws Exception {
        String[] a = getScriptArgs();
        String pat = a[0].replace(" ", "");
        int off = Integer.parseInt(a[1]);
        byte[] repl = HexFormat.of().parseHex(a[2].replace(" ", ""));
        int align = a.length > 3 ? Integer.parseInt(a[3]) : 1;
        // Шаблон → байты и маски: «?» в полубайте даёт 0 в маске этого полубайта.
        int n = pat.length() / 2;
        byte[] val = new byte[n], mask = new byte[n];
        for (int i = 0; i < n; i++) {
            int v = 0, m = 0;
            for (int k = 0; k < 2; k++) {
                char c = pat.charAt(2 * i + k);
                v <<= 4;
                m <<= 4;
                if (c != '?') {
                    v |= Character.digit(c, 16);
                    m |= 0xF;
                }
            }
            val[i] = (byte) v;
            mask[i] = (byte) m;
        }
        Memory mem = currentProgram.getMemory();
        int done = 0;
        for (MemoryBlock b : mem.getBlocks()) {
            if (!b.isInitialized()) {
                continue;
            }
            Address cur = b.getStart();
            Address end = b.getEnd();
            while (cur != null && cur.compareTo(end) <= 0 && !monitor.isCancelled()) {
                Address hit = mem.findBytes(cur, end, val, mask, true, monitor);
                if (hit == null) {
                    break;
                }
                cur = hit.add(1);
                if (hit.getOffset() % align != 0) {
                    continue;
                }
                Address at = hit.add(off);
                byte[] old = new byte[repl.length];
                mem.getBytes(at, old);
                clearListing(at, at.add(repl.length - 1));   // снять разбор, если байты уже стали кодом
                mem.setBytes(at, repl);
                currentProgram.getListing().setComment(at, CodeUnit.EOL_COMMENT,
                    "patched, было " + HexFormat.of().formatHex(old));
                done++;
            }
        }
        println("Заменено: " + done);
    }
}
