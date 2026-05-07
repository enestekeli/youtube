param(
    [string]$TaskName = "FilmAutoRandom50to70",
    [int]$MinMinutes = 50,
    [int]$MaxMinutes = 70,
    [switch]$Force
)

$ErrorActionPreference = "Stop"

if ($MinMinutes -lt 1 -or $MaxMinutes -lt $MinMinutes) {
    throw "Invalid range. Use MinMinutes >= 1 and MaxMinutes >= MinMinutes."
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$loopScript = (Resolve-Path (Join-Path $PSScriptRoot "run_jitter_loop.ps1")).Path

$psArgs = @(
    "-NoProfile",
    "-ExecutionPolicy", "Bypass",
    "-File", ('"{0}"' -f $loopScript),
    "-MinMinutes", $MinMinutes,
    "-MaxMinutes", $MaxMinutes,
    "-PerfProfile", "gpu_turbo"
) -join " "

$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $psArgs -WorkingDirectory $repoRoot

# Start once after user logs in (interactive session is better for TikTok RPA / browser automation)
$trigger = New-ScheduledTaskTrigger -AtLogOn

$settings = New-ScheduledTaskSettingsSet `
    -MultipleInstances IgnoreNew `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Days 3650)

$currentUser = "$env:USERDOMAIN\$env:USERNAME"
$principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive

$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($existing) {
    if (-not $Force) {
        throw "Task '$TaskName' already exists. Re-run with -Force to replace."
    }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}

$task = New-ScheduledTask -Action $action -Trigger $trigger -Settings $settings -Principal $principal
Register-ScheduledTask -TaskName $TaskName -InputObject $task | Out-Null

Write-Host "Installed task: $TaskName"
Write-Host "Repo root: $repoRoot"
Write-Host "Loop script: $loopScript"
Write-Host "Behavior: Start on logon, then run pipeline repeatedly at random start-to-start interval $MinMinutes-$MaxMinutes minutes."
Write-Host "Task policy: If already running -> IgnoreNew"
Write-Host "Loop guard: Global mutex prevents duplicate loops."
Write-Host ""
Write-Host "Start now (optional):"
Write-Host "  Start-ScheduledTask -TaskName `"$TaskName`""
