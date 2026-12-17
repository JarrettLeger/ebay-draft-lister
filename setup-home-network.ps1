$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$admin = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $process = Start-Process powershell.exe -Verb RunAs -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $PSCommandPath + '"')) -WindowStyle Hidden -Wait -PassThru
    if ($process.ExitCode -ne 0) { throw 'Windows could not add the firewall rule. Make sure the administrator prompt was approved.' }
    Write-Host 'Home access is allowed for this app on Private local networks only.'
    Write-Host 'If the laptop cannot connect, check Windows Settings: your trusted home connection must be marked Private, not Public.'
    exit
}
$python = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run setup-windows.cmd first.' }
# Windows virtual environments may redirect to the base runtime. Match the image
# that actually owns the listener, rather than just its small venv bootstrap.
$consolePython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$python = & $consolePython -c "import ctypes,pathlib; b=ctypes.create_unicode_buffer(32768); ctypes.windll.kernel32.GetModuleFileNameW(None,b,len(b)); print(pathlib.Path(b.value).with_name('pythonw.exe'))"
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $python)) { throw 'Could not locate this app runtime.' }
$ruleName = 'eBayDraftLister-Home-HTTPS'
if (Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue) {
    Remove-NetFirewallRule -Name $ruleName
}
New-NetFirewallRule -Name $ruleName -DisplayName 'eBay Draft Lister - Home HTTPS' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8766 -Program $python -RemoteAddress LocalSubnet -Profile Private -EdgeTraversalPolicy Block | Out-Null
Write-Host 'Home access allowed for this app on Private local networks only. No router changes needed.'
