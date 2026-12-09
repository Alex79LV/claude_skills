# Full pipeline: DEFAULT.PRG + VARLIST.CSV -> named pseudocode and step tables (Ghidra headless, two passes).
# ASCII only: Windows PowerShell 5.1 reads BOM-less scripts as ANSI.
# Usage:
#   powershell -ExecutionPolicy Bypass -File rebuild.ps1 -Prg DEFAULT.PRG -Varlist VARLIST.CSV -Out <folder> `
#       [-Names names.csv] [-Ghidra C:\ghidra_X\support\analyzeHeadless.bat]
# READS Prg, Varlist, Names. WRITES into Out: symbols.csv, locals.csv, decomp.c, steps.md, ghidra\ (Ghidra project).
# Stops on the first failing step.
param(
    [Parameter(Mandatory = $true)][string]$Prg,
    [Parameter(Mandatory = $true)][string]$Varlist,
    [Parameter(Mandatory = $true)][string]$Out,
    [string]$Names = '',
    [string]$Ghidra = ''
)
$ErrorActionPreference = 'Stop'
$scripts = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Ghidra) {
    $Ghidra = (Get-ChildItem 'C:\ghidra_*' -Directory | Sort-Object Name -Descending | Select-Object -First 1).FullName + '\support\analyzeHeadless.bat'
}
New-Item -ItemType Directory -Force $Out, "$Out\ghidra" | Out-Null
$sym = Join-Path $Out 'symbols.csv'; $loc = Join-Path $Out 'locals.csv'
$pass1 = Join-Path $Out 'pass1.c'; $dec = Join-Path $Out 'decomp.c'

function Invoke-Py([string[]]$a) {
    python -X utf8 @a
    if ($LASTEXITCODE -ne 0) { throw "python $($a -join ' ') failed" }
}
function Invoke-Ghidra([string[]]$csvs, [string]$dst) {
    & $Ghidra "$Out\ghidra" prg -import $Prg -overwrite -noanalysis -loader BinaryLoader -loader-baseAddr 0x10000000 `
        -processor 'x86:LE:32:default' -cspec windows -scriptPath $scripts `
        -postScript SetupCoDeSys.java @csvs -postScript DumpDecompiled.java $dst *> "$dst.log"
    if ($LASTEXITCODE -ne 0) { throw "Ghidra failed, see $dst.log" }
    Select-String -Path "$dst.log" -Pattern 'SetupCoDeSys.java>|DumpDecompiled.java>' | ForEach-Object { $_.Line }
}

$symArgs = @("$scripts\prg_symbols.py", $Prg, $Varlist, $sym)
if ($Names) { $symArgs += $Names }
Invoke-Py $symArgs
Invoke-Ghidra @($sym) $pass1
Invoke-Py @("$scripts\prg_locals.py", $sym, $pass1, $loc)
Invoke-Ghidra @($sym, $loc) $dec
Invoke-Py @("$scripts\prg_steps.py", $dec, $loc, (Join-Path $Out 'steps.md'))
Remove-Item $pass1, "$pass1.log", "$dec.log" -ErrorAction SilentlyContinue
