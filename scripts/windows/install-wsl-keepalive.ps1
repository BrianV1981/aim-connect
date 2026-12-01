param(
    [switch]$Install,
    [switch]$Uninstall,
    [switch]$Status,
    [switch]$ForceWslConfig,
    [string]$Distro = "Ubuntu",
    [string]$TaskName = "AIM-Connect-WSL-Boot"
)

$ErrorActionPreference = "Stop"

$ScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
$LegacyTaskName = "AIM-WSL-Keepalive"
$WslConfigPath = Join-Path $env:USERPROFILE ".wslconfig"
$StateDir = Join-Path $env:LOCALAPPDATA "AIM-Connect"
$VbsPath = Join-Path $StateDir "aim-wsl-keepalive.vbs"
$LegacyVbsPath = Join-Path $StateDir "wsl-keepalive.vbs"
$MarkerPath = Join-Path $StateDir "onstart-task.installed"

function Set-WslIdleTimeout {
    param([string]$Path, [bool]$Force)
    if (-not (Test-Path $Path)) {
        Set-Content -Path $Path -Value "[wsl2]`r`nvmIdleTimeout=-1`r`n" -Encoding UTF8
        Write-Host "[wsl-keepalive] Created $Path with vmIdleTimeout=-1"
        return
    }

    $Raw = Get-Content -Path $Path -Raw
    if ($Raw -match '(?im)^\s*vmIdleTimeout\s*=\s*-1\b') {
        Write-Host "[wsl-keepalive] vmIdleTimeout=-1 already present in $Path"
        return
    }

    Copy-Item -Path $Path -Destination "$Path.bak" -Force
    if ($Raw -match '(?im)^\s*\[wsl2\]\s*$') {
        if ($Force -and ($Raw -match '(?im)^\s*vmIdleTimeout\s*=')) {
            $Updated = [regex]::Replace($Raw, '(?im)^\s*vmIdleTimeout\s*=.*$', 'vmIdleTimeout=-1')
        } else {
            $Updated = [regex]::Replace($Raw, '(?im)(^\s*\[wsl2\]\s*$)', "`$1`r`nvmIdleTimeout=-1", 1)
        }
    } else {
        $Trimmed = $Raw.TrimEnd()
        $Updated = "$Trimmed`r`n`r`n[wsl2]`r`nvmIdleTimeout=-1`r`n"
    }
    Set-Content -Path $Path -Value $Updated -Encoding UTF8
    Write-Host "[wsl-keepalive] Updated $Path with vmIdleTimeout=-1 (backup at $Path.bak)"
}

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $LegacyTaskName -Confirm:$false -ErrorAction SilentlyContinue
    foreach ($p in @($VbsPath, $LegacyVbsPath, $MarkerPath)) {
        if (Test-Path $p) {
            Remove-Item -Path $p -Force
        }
    }
    $StartupVbs = Join-Path ([Environment]::GetFolderPath("Startup")) "aim-wsl-keepalive.vbs"
    if (Test-Path $StartupVbs) {
        Remove-Item -Path $StartupVbs -Force
    }
    if (Test-Path $WslConfigPath) {
        $RawCfg = Get-Content -Path $WslConfigPath -Raw
        if ($RawCfg -match '(?im)^\s*vmIdleTimeout\s*=\s*-1\s*$') {
            Copy-Item -Path $WslConfigPath -Destination "$WslConfigPath.bak" -Force
            $CleanedCfg = [regex]::Replace($RawCfg, '(?im)^\s*vmIdleTimeout\s*=\s*-1\s*\r?\n?', '')
            Set-Content -Path $WslConfigPath -Value $CleanedCfg -Encoding UTF8
        }
    }
    Write-Host "[wsl-keepalive] Removed Scheduled Task '$TaskName' (and legacy '$LegacyTaskName'), Startup launcher, and vmIdleTimeout=-1."
    exit 0
}

if ($Install) {
    Set-WslIdleTimeout -Path $WslConfigPath -Force $ForceWslConfig

    New-Item -ItemType Directory -Path $StateDir -Force | Out-Null
    $SafeDistro = $Distro -replace '[^a-zA-Z0-9_.-]', ''
    $VbsContent = @"
' Headless zero-window WSL2 keepalive handle for AIM-Connect (#299/#311/#354)
Set sh = CreateObject("WScript.Shell")
sh.Run "wsl.exe -d $SafeDistro --exec bash -c ""pgrep -f '^aim_wsl_keepalive_sleep([[:space:]]|\$)' >/dev/null 2>&1 || exec -a aim_wsl_keepalive_sleep sleep infinity""", 0, False
"@
    Set-Content -Path $VbsPath -Value $VbsContent -Encoding ASCII
    Unregister-ScheduledTask -TaskName $LegacyTaskName -Confirm:$false -ErrorAction SilentlyContinue

    $Action = New-ScheduledTaskAction -Execute "wscript.exe" -Argument "//B //NoLogo `"$VbsPath`""
    # Register pre-login ONSTART boot trigger (-AtStartup) aligned with wsl-keepalive.sh (#322/#354)
    $Trigger = New-ScheduledTaskTrigger -AtStartup
    $Settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -MultipleInstances IgnoreNew

    Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -User $env:USERNAME -Force | Out-Null
    Set-Content -Path $MarkerPath -Value "$TaskName`n" -Encoding ASCII
    Start-Process -FilePath "wscript.exe" -ArgumentList "//B //NoLogo `"$VbsPath`"" -WindowStyle Hidden
    Write-Host "[wsl-keepalive] Installed & started zero-window ONSTART keepalive task '$TaskName' for distro '$SafeDistro' (script dir: $ScriptDir)."
    Write-Host "[wsl-keepalive] NOTE: Active WSL sessions were NOT restarted. vmIdleTimeout=-1 takes full effect on your next host reboot."
    exit 0
}

# Default: Status check
$HasTimeout = (Test-Path $WslConfigPath) -and ((Get-Content -Path $WslConfigPath -Raw) -match '(?im)^\s*vmIdleTimeout\s*=\s*-1\b')
$Task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Write-Host ("[wsl-keepalive] .wslconfig vmIdleTimeout=-1 : " + ($(if ($HasTimeout) { "PRESENT" } else { "MISSING" })))
Write-Host ("[wsl-keepalive] Scheduled Task '$TaskName' : " + ($(if ($Task) { $Task.State } else { "NOT INSTALLED" })))
