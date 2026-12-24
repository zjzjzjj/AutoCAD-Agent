param([switch]$Smoke)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
if (!$env:CAD_AGENT_WORK) { $env:CAD_AGENT_WORK='E:\codex work\CAD-Agent' }
$work=$env:CAD_AGENT_WORK
if (!$env:CAD_AGENT_DATA) { $env:CAD_AGENT_DATA=Join-Path $env:LOCALAPPDATA 'CadAgent\Data' }
$desktop=Join-Path $PSScriptRoot 'dist\CadAgent\Release\net8.0-windows\CadAgent.exe'
$py=Join-Path $work 'env\Scripts\python.exe'
if (!(Test-Path $desktop) -or !(Test-Path $py)){throw 'Run setup.ps1 first'}
$env:TEMP=$work
$env:TMP=$work
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
if ($Smoke) {
    $env:CAD_AGENT_SMOKE='1'
    $env:CAD_AGENT_DATA=Join-Path $work ("smoke-"+[guid]::NewGuid())
}
$created=$false
$mutex=[Threading.Mutex]::new($true,'Local\CadAgent-18763',[ref]$created)
if(!$created){throw 'CAD Agent is already running'}
try {
    $env:CAD_AGENT_STOP=Join-Path $work ("shutdown-"+[guid]::NewGuid())
    $server=Start-Process -FilePath $py -ArgumentList '-m','backend.service' -WindowStyle Hidden -PassThru -WorkingDirectory $PSScriptRoot -RedirectStandardError "$work\server.log"
    $ready=$false
    for ($i=0;$i -lt 150;$i++) {
        Start-Sleep -Milliseconds 500
        if($server.HasExited){throw "Service failed, check $work\server.log"}
        if (!(Test-Path "$env:CAD_AGENT_DATA\session.bin")){continue}
        $socket=New-Object Net.Sockets.TcpClient
        try { $ready=$socket.ConnectAsync('127.0.0.1',18763).Wait(300) } catch {} finally { $socket.Dispose() }
        if($ready){ break }
    }
    if(!$ready){throw 'Local service did not start'}
    if($Smoke){
        $ui=Start-Process -FilePath $desktop -PassThru -WindowStyle Hidden
        if (!$ui.WaitForExit(45000)){ $ui.Kill(); throw 'UI smoke timed out' }
    } else {
        $ui=Start-Process -FilePath $desktop -PassThru
        $ui.WaitForExit()
    }
    if($ui.ExitCode -ne 0){throw "Desktop failed ($($ui.ExitCode))"}
} finally {
    if($server -and !$server.HasExited) {
        New-Item -ItemType File -Path $env:CAD_AGENT_STOP | Out-Null
        if(!$server.WaitForExit(15000)){ throw 'Server still finishing tasks' }
    }
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
