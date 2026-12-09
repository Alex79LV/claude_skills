# Installs the built-in Windows WinUSB driver (C:\Windows\INF\winusb.inf, model "WinUsb Device") on the first
# present device whose instance id matches -HardwareId (e.g. 'VID_0403&PID_ECA8'), the same way Device Manager
# "pick from list" does.
# Usage:  install_winusb.ps1 -HardwareId 'VID_xxxx&PID_yyyy' -DryRun  -> only lists the driver, changes nothing
#         install_winusb.ps1 -HardwareId 'VID_xxxx&PID_yyyy'          -> installs (Administrator; WRITES driver binding)
# If the device keeps the class of its old INF, WinUsb Device is not listed: remove the old package first
# (switch_to_winusb.ps1). Rollback: Device Manager -> Driver -> Roll Back, or re-add the old INF with pnputil.
# ASCII only (Windows PowerShell 5.1).
param([Parameter(Mandatory)][string]$HardwareId, [switch]$DryRun,
      [string]$Log = "$env:TEMP\install_winusb.log")
$src = @'
using System; using System.Runtime.InteropServices; using System.Text;
public static class WinUsbInstall {
  const int DIF_SELECTBESTCOMPATDRV = 0x17;
  const uint DI_ENUMSINGLEINF = 0x00010000, DI_FLAGSEX_ALLOWEXCLUDEDDRVS = 0x00000800;
  const uint SPDIT_CLASSDRIVER = 1, SPDRP_CLASSGUID = 8;
  [StructLayout(LayoutKind.Sequential)] public struct SP_DEVINFO_DATA { public uint cbSize; public Guid ClassGuid; public uint DevInst; public IntPtr Reserved; }
  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)] public struct SP_DEVINSTALL_PARAMS {
    public uint cbSize; public uint Flags; public uint FlagsEx; public IntPtr hwndParent; public IntPtr InstallMsgHandler;
    public IntPtr InstallMsgHandlerContext; public IntPtr FileQueue; public UIntPtr ClassInstallReserved; public uint Reserved;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst=260)] public string DriverPath; }
  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)] public struct SP_DRVINFO_DATA {
    public uint cbSize; public uint DriverType; public UIntPtr Reserved;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst=256)] public string Description;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst=256)] public string MfgName;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst=256)] public string ProviderName;
    public System.Runtime.InteropServices.ComTypes.FILETIME DriverDate; public ulong DriverVersion; }
  [DllImport("setupapi.dll", SetLastError=true)] static extern IntPtr SetupDiCreateDeviceInfoList(IntPtr g, IntPtr h);
  [DllImport("setupapi.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern bool SetupDiOpenDeviceInfo(IntPtr s, string id, IntPtr h, uint f, ref SP_DEVINFO_DATA d);
  [DllImport("setupapi.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern bool SetupDiGetDeviceInstallParams(IntPtr s, ref SP_DEVINFO_DATA d, ref SP_DEVINSTALL_PARAMS p);
  [DllImport("setupapi.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern bool SetupDiSetDeviceInstallParams(IntPtr s, ref SP_DEVINFO_DATA d, ref SP_DEVINSTALL_PARAMS p);
  [DllImport("setupapi.dll", SetLastError=true)] static extern bool SetupDiBuildDriverInfoList(IntPtr s, ref SP_DEVINFO_DATA d, uint t);
  [DllImport("setupapi.dll", SetLastError=true)] static extern bool SetupDiDestroyDriverInfoList(IntPtr s, ref SP_DEVINFO_DATA d, uint t);
  [DllImport("setupapi.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern bool SetupDiEnumDriverInfo(IntPtr s, ref SP_DEVINFO_DATA d, uint t, uint i, ref SP_DRVINFO_DATA dr);
  [DllImport("setupapi.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern bool SetupDiSetSelectedDriver(IntPtr s, ref SP_DEVINFO_DATA d, ref SP_DRVINFO_DATA dr);
  [DllImport("setupapi.dll", SetLastError=true)] static extern bool SetupDiSetDeviceRegistryProperty(IntPtr s, ref SP_DEVINFO_DATA d, uint p, byte[] b, uint n);
  [DllImport("setupapi.dll", SetLastError=true)] static extern bool SetupDiDestroyDeviceInfoList(IntPtr s);
  [DllImport("newdev.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern bool DiInstallDevice(IntPtr h, IntPtr s, ref SP_DEVINFO_DATA d, ref SP_DRVINFO_DATA dr, uint f, out bool reboot);

  // Builds the class-driver list from the single INF for the device; returns index of "WinUsb Device" or -1.
  static int FindWinUsb(IntPtr set, ref SP_DEVINFO_DATA d, string inf, StringBuilder log, out SP_DRVINFO_DATA found) {
    found = new SP_DRVINFO_DATA();
    SetupDiDestroyDriverInfoList(set, ref d, SPDIT_CLASSDRIVER);
    var p = new SP_DEVINSTALL_PARAMS(); p.cbSize = (uint)Marshal.SizeOf(p);
    if (!SetupDiGetDeviceInstallParams(set, ref d, ref p)) { log.AppendLine("GetDeviceInstallParams err " + Marshal.GetLastWin32Error()); return -1; }
    p.Flags |= DI_ENUMSINGLEINF; p.FlagsEx |= DI_FLAGSEX_ALLOWEXCLUDEDDRVS; p.DriverPath = inf;
    if (!SetupDiSetDeviceInstallParams(set, ref d, ref p)) { log.AppendLine("SetDeviceInstallParams err " + Marshal.GetLastWin32Error()); return -1; }
    if (!SetupDiBuildDriverInfoList(set, ref d, SPDIT_CLASSDRIVER)) { log.AppendLine("BuildDriverInfoList err " + Marshal.GetLastWin32Error()); return -1; }
    for (uint i = 0; ; i++) {
      var dr = new SP_DRVINFO_DATA(); dr.cbSize = (uint)Marshal.SizeOf(dr);
      if (!SetupDiEnumDriverInfo(set, ref d, SPDIT_CLASSDRIVER, i, ref dr)) break;
      log.AppendLine("  driver[" + i + "]: " + dr.Description + " / " + dr.MfgName + " / " + dr.ProviderName);
      if (dr.Description == "WinUsb Device") { found = dr; return (int)i; }
    }
    return -1;
  }

  public static string Run(string instanceId, string inf, bool dry) {
    var log = new StringBuilder();
    IntPtr set = SetupDiCreateDeviceInfoList(IntPtr.Zero, IntPtr.Zero);
    try {
      var d = new SP_DEVINFO_DATA(); d.cbSize = (uint)Marshal.SizeOf(d);
      if (!SetupDiOpenDeviceInfo(set, instanceId, IntPtr.Zero, 0, ref d)) return "OpenDeviceInfo err " + Marshal.GetLastWin32Error();
      log.AppendLine("device class " + d.ClassGuid);
      SP_DRVINFO_DATA dr;
      int idx = FindWinUsb(set, ref d, inf, log, out dr);
      if (idx < 0) {
        // Device class is "USB" (from piusb.inf), winusb.inf is class "USBDevice": switch the class as the
        // Device Manager wizard does when another device type is picked, then list again.
        Guid usbDevice = new Guid("88BAE032-5A81-49f0-BC3D-A4FF138216D6");
        if (dry) { log.AppendLine("not in current class list; install run would switch class to USBDevice"); return log.ToString(); }
        byte[] g = Encoding.Unicode.GetBytes(usbDevice.ToString("B").ToUpper() + "\0");
        if (!SetupDiSetDeviceRegistryProperty(set, ref d, SPDRP_CLASSGUID, g, (uint)g.Length))
          { log.AppendLine("SetClassGuid err " + Marshal.GetLastWin32Error()); return log.ToString(); }
        d.ClassGuid = usbDevice;
        idx = FindWinUsb(set, ref d, inf, log, out dr);
        if (idx < 0) { log.AppendLine("WinUsb Device not found in " + inf); return log.ToString(); }
      }
      log.AppendLine("selected: " + dr.Description);
      if (dry) { log.AppendLine("dry run: nothing changed"); return log.ToString(); }
      if (!SetupDiSetSelectedDriver(set, ref d, ref dr)) { log.AppendLine("SetSelectedDriver err " + Marshal.GetLastWin32Error()); return log.ToString(); }
      bool reboot;
      if (!DiInstallDevice(IntPtr.Zero, set, ref d, ref dr, 0, out reboot)) { log.AppendLine("DiInstallDevice err " + Marshal.GetLastWin32Error()); return log.ToString(); }
      log.AppendLine("INSTALLED, reboot needed=" + reboot);
      return log.ToString();
    } finally { SetupDiDestroyDeviceInfoList(set); }
  }
}
'@
Add-Type -TypeDefinition $src
$dev = Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like "*$HardwareId*" } | Select-Object -First 1
if (-not $dev) { $msg = "device $HardwareId not connected" } else {
    $msg = "device $($dev.InstanceId) [$($dev.FriendlyName)]`r`n" + [WinUsbInstall]::Run($dev.InstanceId, "$env:windir\INF\winusb.inf", [bool]$DryRun)
}
$msg | Out-File -FilePath $Log -Encoding utf8
$msg
