# Start / stop ComfyUI: text or picture to 3D model, text to effect.
# Local only (127.0.0.1), offline mode (--offline): the paid partner nodes are off, the UI has no internet access.
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File comfy.ps1 start|stop|status
param([ValidateSet('start', 'stop', 'status')][string]$Cmd = 'status')

$Root = Join-Path $PSScriptRoot 'ComfyUI'
$Url = 'http://127.0.0.1:8188'

# The text in the language of the kit (language.txt)
function Write-Text([string]$Text) { py -3 "$PSScriptRoot\language.py" say $Text }

function Get-ComfyProc {
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like '*ComfyUI\main.py*' }
}

function Test-ComfyUp {
    try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 "$Url/system_stats" | Out-Null; return $true }
    catch { return $false }
}

switch ($Cmd) {
    'start' {
        if (-not (Get-ComfyProc)) {
            Start-Process -FilePath "$Root\python_embeded\python.exe" -WorkingDirectory $Root -WindowStyle Minimized `
                -ArgumentList '-s', 'ComfyUI\main.py', '--windows-standalone-build', '--listen', '127.0.0.1', '--port', '8188', '--offline', '--disable-auto-launch'
        }
        Write-Text 'Waiting for ComfyUI to start (the first start can take 1-2 minutes)...'
        for ($i = 0; $i -lt 240; $i++) {
            if (Test-ComfyUp) { break }
            if (-not (Get-ComfyProc)) { break }
            Start-Sleep -Seconds 1
        }
        if (Test-ComfyUp) {
            Write-Host "READY: $Url"
            Start-Process $Url
        }
        else {
            Write-Text 'ERROR: ComfyUI did not start. Check the ComfyUI window on the taskbar, or run it by hand:'
            Write-Host "  $Root\python_embeded\python.exe -s $Root\ComfyUI\main.py --offline"
            exit 1
        }
    }
    'stop' {
        $p = @(Get-ComfyProc)
        foreach ($x in $p) { Stop-Process -Id $x.ProcessId -Force -ErrorAction SilentlyContinue }
        if ($p.Count -gt 0) { Write-Text 'ComfyUI stopped.' }
    }
    'status' {
        if (Test-ComfyUp) { Write-Text 'ComfyUI (3D, effects) is running:'; Write-Host "  $Url" }
        elseif (Get-ComfyProc) { Write-Text 'ComfyUI (3D, effects) is starting...' }
        else { Write-Text 'ComfyUI (3D, effects) is not running.' }
    }
}
