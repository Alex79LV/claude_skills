# Снимает сеанс gdb для урока так, как он выглядел бы при ручном вводе: перед выводом каждой
# команды печатается строка «(gdb) команда». Команды берутся из файла (по одной в строке).
# Запуск (из папки опыта, после source tools_env.sh): python gdbsession.py program.exe commands.txt
# Пишет транскрипт в stdout; служебные строки gdb 7.6 под Windows (номера потоков, ошибка
# windows-nat.c при выходе, вопрос kill в пакетном режиме) убираются, чтобы листинг был чистым.
import re
import subprocess
import sys
from pathlib import Path

program, commands = sys.argv[1], Path(sys.argv[2]).read_text(encoding="utf-8").splitlines()

script = ["set pagination off", "set confirm off"]
for cmd in commands:
    if not cmd.strip():
        continue
    shown = cmd.replace("\\", "\\\\").replace('"', '\\"')
    script.append(f'echo (gdb) {shown}\\n')
    script.append(cmd)
Path("_session.gdb").write_text("\n".join(script) + "\n", encoding="utf-8")

# stderr — в тот же поток, чтобы сообщения об ошибках стояли на своих местах.
out = subprocess.run(["gdb", "-q", "-batch", "-x", "_session.gdb", program],
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
text = out.stdout
skip = re.compile(r"^\[New Thread |^error return .*windows-nat|^Kill the program being debugged")
print("\n".join(line for line in text.splitlines() if not skip.match(line)))
