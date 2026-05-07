param(
    [int]$MinMinutes = 50,
    [int]$MaxMinutes = 70,
    [string]$PerfProfile = "gpu_turbo"
)

$ErrorActionPreference = "Continue"

if ($MinMinutes -lt 1 -or $MaxMinutes -lt $MinMinutes) {
    throw "Invalid range. Use MinMinutes >= 1 and MaxMinutes >= MinMinutes."
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$logDir = Join-Path $repoRoot "logs"
$logFile = Join-Path $logDir "scheduler_runner.log"

if (-not (Test-Path $logDir)) {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
}

Set-Location $repoRoot

$pythonExe = Join-Path $repoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $pythonExe)) {
    $pythonExe = "python"
}

# Single-instance guard for the loop itself (prevents duplicate scheduled launches)
$mutexName = "Global\FilmAutoJitterLoop"
$mutex = New-Object System.Threading.Mutex($false, $mutexName)
$hasHandle = $false
try {
    $hasHandle = $mutex.WaitOne(0, $false)
} catch {
    $hasHandle = $false
}

if (-not $hasHandle) {
    Add-Content -Path $logFile -Value ("[{0}] Another jitter loop is already running. Exiting." -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"))
    exit 0
}

try {
    Add-Content -Path $logFile -Value ("[{0}] Jitter loop started (range={1}-{2} min, profile={3})" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $MinMinutes, $MaxMinutes, $PerfProfile)

    while ($true) {
        $runStart = Get-Date
        Add-Content -Path $logFile -Value ("[{0}] Starting pipeline run..." -f ($runStart.ToString("yyyy-MM-dd HH:mm:ss")))

        try {
            & $pythonExe "main.py" "run" "--perf-profile" $PerfProfile 2>&1 | Tee-Object -FilePath $logFile -Append
            $exitCode = $LASTEXITCODE
        } catch {
            $exitCode = 1
            Add-Content -Path $logFile -Value ("[{0}] Runner exception: {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $_)
        }

        $runEnd = Get-Date
        Add-Content -Path $logFile -Value ("[{0}] Pipeline finished (exit={1})" -f ($runEnd.ToString("yyyy-MM-dd HH:mm:ss")), $exitCode)

        $targetGapMin = Get-Random -Minimum $MinMinutes -Maximum ($MaxMinutes + 1)
        $targetNextStart = $runStart.AddMinutes($targetGapMin)
        $sleepSec = [math]::Max(0, [int][math]::Ceiling(($targetNextStart - (Get-Date)).TotalSeconds))

        Add-Content -Path $logFile -Value ("[{0}] Next run in ~{1} min (target start: {2})" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $targetGapMin, $targetNextStart.ToString("yyyy-MM-dd HH:mm:ss"))

        Start-Sleep -Seconds $sleepSec
    }
}
finally {
    if ($hasHandle) {
        try { $mutex.ReleaseMutex() | Out-Null } catch {}
    }
    $mutex.Dispose()
}
