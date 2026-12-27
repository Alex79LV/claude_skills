// Эталон микросхем серии 74 из Logisim-evolution: выводы и отклики на входы. Окон не открывает, файлов не меняет, пишет JSON в stdout.
//   java -Dstdout.encoding=UTF-8 -cp <logisim-evolution-…-all.jar> TtlRef.java pins                → { номер: { n, vcc, gnd, nc, desc, pins: [[вывод, имя, i|o|io]…] } }
//   java -Dstdout.encoding=UTF-8 -cp <…all.jar> TtlRef.java trace <шагов> <seed> [7400,74595]     → { номер: ["входы выходы", …] }, символ на вывод в порядке pins
// В trace за шаг меняется один случайный вход (чистые фронты). Символы: 0, 1, Z — отключён, E — ошибка, «-» — вывод не из этой половины, «.» — ещё не выдан.
import com.cburch.logisim.instance.*; import com.cburch.logisim.data.*; import com.cburch.logisim.std.ttl.*;
import java.lang.reflect.*; import java.util.*;
public class Ref {
  static Object fld(Object o, String n) throws Exception { Class<?> c = o.getClass(); while (c != null) { try { Field f = c.getDeclaredField(n); f.setAccessible(true); return f.get(o); } catch (NoSuchFieldException e) { c = c.getSuperclass(); } } throw new NoSuchFieldException(n); }
  static class St implements InvocationHandler { Value[] in, out; InstanceData d; AttributeSet a; InstanceFactory f; int ticks;
    public Object invoke(Object p, Method m, Object[] x) { switch (m.getName()) {
      case "getPortValue": { int i = (Integer) x[0]; return i < in.length ? in[i] : Value.UNKNOWN; }
      case "setPort": out[(Integer) x[0]] = (Value) x[1]; return null;
      case "getData": return d; case "setData": d = (InstanceData) x[0]; return null;
      case "getAttributeValue": return a.getValue((Attribute<?>) x[0]); case "getAttributeSet": return a;
      case "getFactory": return f; case "isPortConnected": return true; case "getTickCount": return ticks; case "isCircuitRoot": return true;
      case "hashCode": return 1; case "equals": return p == x[0]; case "toString": return "St"; default: return null; } } }
  static char ch(Value v) { return v == null ? '.' : v == Value.TRUE ? '1' : v == Value.FALSE ? '0' : v == Value.UNKNOWN ? 'Z' : 'E'; }
  @SuppressWarnings("unchecked") public static void main(String[] a) throws Exception {
    System.setProperty("java.awt.headless", "true"); StringBuilder sb = new StringBuilder("{"); boolean first = true;
    for (var t : new TtlLibrary().getTools()) { String name = t.getName(); AbstractTtlGate g; if (a.length > 3 && !Arrays.asList(a[3].split(",")).contains(name)) continue;
      try { g = (AbstractTtlGate) ((com.cburch.logisim.tools.AddTool) t).getFactory(); } catch (Throwable e) { System.err.println(name + " " + e); continue; }
      int N = (Byte) fld(g, "pinNumber"), vcc = (Byte) fld(g, "vccPin"), gnd = (Byte) fld(g, "gndPin"); var outs = (HashSet<Byte>) fld(g, "outputPorts"); var io = (HashSet<Byte>) fld(g, "inoutPorts"); var un = (HashSet<Byte>) fld(g, "unusedPins"); String[] pn = (String[]) fld(g, "portNames");
      List<Integer> pins = new ArrayList<>(); for (int p = 1; p <= N; p++) if (p != vcc && p != gnd && !un.contains((byte) p)) pins.add(p);
      if (!first) sb.append(",\n"); first = false; sb.append("\"").append(name).append("\":");
      if (a[0].equals("pins")) { sb.append("{\"n\":").append(N).append(",\"vcc\":").append(vcc).append(",\"gnd\":").append(gnd).append(",\"nc\":").append(un).append(",\"desc\":\"").append(t.getDisplayName().replace("\"", "'")).append("\",\"pins\":[");
        for (int i = 0; i < pins.size(); i++) { int p = pins.get(i); sb.append(i > 0 ? "," : "").append("[").append(p).append(",\"").append(pn != null && i < pn.length ? pn[i].replace("\\", "\\\\") : "").append("\",\"").append(outs.contains((byte) p) ? "o" : io.contains((byte) p) ? "io" : "i").append("\"]"); }
        sb.append("]}"); continue; }
      int steps = Integer.parseInt(a[1]); Random r = new Random(Long.parseLong(a[2]) * 31 + name.hashCode()); St s = new St(); s.f = g; s.a = g.createAttributeSet(); s.in = new Value[pins.size()]; s.out = new Value[pins.size() + 4];
      InstanceState st = (InstanceState) Proxy.newProxyInstance(Ref.class.getClassLoader(), new Class<?>[]{InstanceState.class}, s);
      for (int i = 0; i < pins.size(); i++) s.in[i] = outs.contains((byte) (int) pins.get(i)) ? Value.UNKNOWN : r.nextBoolean() ? Value.TRUE : Value.FALSE;
      sb.append("["); String err = null;
      for (int k = 0; k < steps; k++) {
        if (k > 0) { // по одному изменению за шаг
          int nch = 1; for (int q = 0; q < nch; q++) { int i; do i = r.nextInt(pins.size()); while (outs.contains((byte) (int) pins.get(i))); s.in[i] = s.in[i] == Value.TRUE ? Value.FALSE : Value.TRUE; } }
        try { g.propagateTtl(st); } catch (Throwable e) { err = e.toString(); break; }
        sb.append(k > 0 ? "," : "").append("\""); for (int i = 0; i < pins.size(); i++) sb.append(outs.contains((byte) (int) pins.get(i)) ? '-' : ch(s.in[i])); sb.append(" "); for (int i = 0; i < pins.size(); i++) { int p = pins.get(i); sb.append(outs.contains((byte) p) || io.contains((byte) p) ? ch(s.out[i]) : '-'); } sb.append("\"");
      }
      sb.append("]"); if (err != null) System.err.println(name + ": " + err);
    }
    System.out.println(sb.append("}")); System.exit(0);
  }
}
