# Extracts the program from decompressed .cxp text: sections, rungs, rung comments and mnemonics (SL).
# Input: origin.txt (UTF-8, CR removed); output: listing printed to stdout.
import re,sys
t=open(sys.argv[1],encoding='utf-8').read()
sec=None; n=0
for m in re.finditer(r'SecName:="([^"]*)"|Com:="((?:[^"]|"")*)"|Com:=\n\$\?St\$Bk\?_#\[(\d+)\]\n(.*?)\n\$\?St\$Bk\?_#\[\3\]|SL:=\n\$\?St\$Bk\?_#\[(\d+)\]\n(.*?)\n\$\?St\$Bk\?_#\[\5\]',t,re.S):
    if m.group(1) is not None:
        sec=m.group(1); n=0; print(f'\n===== SECTION {sec}'); continue
    com=m.group(2) if m.group(2) is not None else m.group(4)
    if com is not None:
        if com.strip(): print(f'  // {com.strip()}')
        continue
    print(f'--- [{sec} #{n}]'); n+=1
    print('\n'.join('    '+l for l in m.group(6).splitlines()))
