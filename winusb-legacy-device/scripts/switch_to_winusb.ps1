# One elevated run: remove the old vendor driver package and install the built-in WinUSB driver via
# install_winusb.ps1 (one UAC prompt instead of two).
# WRITES system driver configuration. Needs Administrator. Ask the user first. ASCII only (PowerShell 5.1).
# Example: switch_to_winusb.ps1 -PublishedInf oem244.inf -OriginalInf piusb.inf -HardwareId 'VID_0403&PID_ECA8'
#   (PublishedInf/OriginalInf: from `pnputil /enum-drivers`, "Published Name" / "Original Name")
# Undo: pnputil /add-driver <folder of the vendor driver>\<OriginalInf> /install
param([Parameter(Mandatory)][string]$PublishedInf, [Parameter(Mandatory)][string]$OriginalInf,
      [Parameter(Mandatory)][string]$HardwareId, [string]$Log = "$env:TEMP\switch_to_winusb.log")
"=== $(Get-Date)" | Out-File $Log -Encoding utf8
# Safety: delete only if the published INF really is the expected original INF.
$info = (pnputil /enum-drivers) -join "`n"
$pat = "Published Name:\s+$([regex]::Escape($PublishedInf))\s*\nOriginal Name:\s+$([regex]::Escape($OriginalInf))"
if ($info -notmatch $pat) {
    "ABORT: $PublishedInf is not $OriginalInf" | Out-File $Log -Append -Encoding utf8; exit 1
}
(pnputil /delete-driver $PublishedInf /uninstall /force) 2>&1 | Out-File $Log -Append -Encoding utf8
"pnputil exit $LASTEXITCODE" | Out-File $Log -Append -Encoding utf8
Start-Sleep -Seconds 3
pnputil /scan-devices 2>&1 | Out-File $Log -Append -Encoding utf8
Start-Sleep -Seconds 3
& "$PSScriptRoot\install_winusb.ps1" -HardwareId $HardwareId -Log "$env:TEMP\install_winusb.log" |
    Out-File $Log -Append -Encoding utf8
