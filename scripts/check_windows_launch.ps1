# Starts the dashboard with run_dashboard.bat, as the owner does, and checks that the production
# server answers and that a second copy stops before its bot starts. CI runs it on Windows.
# Set SETTINGS_FILE to a temporary folder first, so the owner's own files are never used.
$ErrorActionPreference = 'Stop'
if (-not $env:SETTINGS_FILE) { throw 'Set SETTINGS_FILE to a temporary file first' }
if ($env:PORT) { throw 'Unset PORT: it turns on cloud mode' }

$startSeconds = 120  # the launcher installs the requirements first
$root = Split-Path $PSScriptRoot
$logs = Split-Path $env:SETTINGS_FILE
New-Item -ItemType Directory -Force $logs | Out-Null
$errors = Join-Path $logs 'console.txt'

$launcher = Start-Process cmd.exe '/c', 'run_dashboard.bat' -WorkingDirectory $root -PassThru `
    -RedirectStandardOutput (Join-Path $logs 'install.txt') -RedirectStandardError $errors
try {
    $deadline = (Get-Date).AddSeconds($startSeconds)
    $answer = $null
    while (-not $answer) {
        try {
            $answer = Invoke-WebRequest 'http://127.0.0.1:5000/healthz' -TimeoutSec 5
        } catch {
            if ($launcher.HasExited -or (Get-Date) -gt $deadline) { throw 'The dashboard did not start' }
            Start-Sleep -Milliseconds 500
        }
    }
    $server = "$($answer.Headers['Server'])"
    if ($server -ne 'waitress') { throw "Expected the waitress server, got '$server'" }

    $ErrorActionPreference = 'Continue'  # the second copy writes its message to the error stream
    $second = & python (Join-Path $root 'Trading_Bot_Dashboard.py') 2>&1 | Out-String
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 1 -or $second -notmatch 'already in use' -or $second -match 'Automatic start:') {
        throw "A second copy should stop at the busy port. It exited with $code and said: $second"
    }
    Write-Output 'The launcher started the dashboard on waitress, and a second copy stopped.'
} finally {
    Get-Content (Join-Path $logs 'install.txt'), $errors -ErrorAction SilentlyContinue | Select-Object -Last 40
    if (-not $launcher.HasExited) { taskkill /PID $launcher.Id /T /F | Out-Null }
}
exit 0
