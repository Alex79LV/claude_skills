# Reads device + configuration descriptors of a USB device from its parent hub (no device driver needed).
# Only READS (IOCTL_USB_GET_DESCRIPTOR_FROM_NODE_CONNECTION). ASCII only for PowerShell 5.1.
param([Parameter(Mandatory)][string]$Vid, [Parameter(Mandatory)][string]$UPid)  # hex, e.g. -Vid 0403 -UPid ECA8
$src = @'
using System; using System.Runtime.InteropServices; using System.Text;
public static class UsbDesc {
  [DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Auto)]
  static extern IntPtr CreateFile(string n, uint a, uint s, IntPtr sa, uint c, uint f, IntPtr t);
  [DllImport("kernel32.dll", SetLastError=true)]
  static extern bool DeviceIoControl(IntPtr h, uint code, byte[] inb, int inl, byte[] outb, int outl, out int ret, IntPtr ov);
  [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
  const uint IOCTL_GET_DESC = 0x220410;   // IOCTL_USB_GET_DESCRIPTOR_FROM_NODE_CONNECTION
  // Returns descriptor bytes (type: 1=device, 2=config) for hub port, or null.
  public static byte[] Get(string hub, int port, int type, int len) {
    IntPtr h = CreateFile(hub, 0x40000000, 2, IntPtr.Zero, 3, 0, IntPtr.Zero);
    if (h == new IntPtr(-1)) throw new Exception("open hub err " + Marshal.GetLastWin32Error());
    try {
      byte[] b = new byte[12 + len];
      BitConverter.GetBytes(port).CopyTo(b, 0);
      b[4] = 0x80; b[5] = 6;                       // bmRequest=IN, GET_DESCRIPTOR
      b[6] = 0; b[7] = (byte)type;                 // wValue = type<<8 | index 0
      BitConverter.GetBytes((short)len).CopyTo(b, 10);
      int r; if (!DeviceIoControl(h, IOCTL_GET_DESC, b, b.Length, b, b.Length, out r, IntPtr.Zero))
        throw new Exception("ioctl err " + Marshal.GetLastWin32Error());
      byte[] o = new byte[r - 12]; Array.Copy(b, 12, o, 0, o.Length); return o;
    } finally { CloseHandle(h); }
  }
}
'@
Add-Type -TypeDefinition $src
$dev = Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match "VID_$Vid&PID_$UPid" } | Select-Object -First 1
$loc = (Get-PnpDeviceProperty -InstanceId $dev.InstanceId -KeyName DEVPKEY_Device_LocationInfo).Data
$port = [int]($loc -replace '^Port_#0*(\d+).*', '$1')
$parent = (Get-PnpDeviceProperty -InstanceId $dev.InstanceId -KeyName DEVPKEY_Device_Parent).Data
$hub = '\\?\' + ($parent -replace '\\', '#') + '#{f18a0e88-c30c-11d0-8815-00a0c906bed8}'
"device=$($dev.InstanceId) loc=$loc port=$port hub=$hub"
$d = [UsbDesc]::Get($hub, $port, 1, 18); 'DEV : ' + (($d | ForEach-Object { $_.ToString('X2') }) -join ' ')
$c = [UsbDesc]::Get($hub, $port, 2, 9); $tl = $c[2] + 256 * $c[3]
$c = [UsbDesc]::Get($hub, $port, 2, $tl); 'CONF: ' + (($c | ForEach-Object { $_.ToString('X2') }) -join ' ')
