param([switch]$Smoke,[int]$ClientId=0)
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
$mutex=[Threading.Mutex]::new($false,'Local\CadAgent-18763')
$lease=Join-Path $work "lease-$PID"
$state=Join-Path $work 'runtime.json'
function Enter-CadAgentLauncher {
    try { if (!$mutex.WaitOne(90000)){throw 'Launcher busy'} }
    catch [Threading.AbandonedMutexException] { }
}
function Test-CadAgentServer {
    $socket=New-Object Net.Sockets.TcpClient
    try { return $socket.ConnectAsync('127.0.0.1',18763).Wait(300) }
    catch { return $false }
    finally { $socket.Dispose() }
}
Enter-CadAgentLauncher
try {
    if (Test-CadAgentServer) {
        if (!(Test-Path $state) -or $Smoke){throw 'Local port in use'}
        $shared=Get-Content -Raw -LiteralPath $state | ConvertFrom-Json
        if ($shared.data -ne $env:CAD_AGENT_DATA -or !(Get-Process -Id $shared.process -ErrorAction SilentlyContinue)){throw 'Different service on this port'}
    } else {
        $env:CAD_AGENT_STOP=Join-Path $work ("shutdown-"+[guid]::NewGuid())
        $server=Start-Process -FilePath $py -ArgumentList '-m','backend.service' -WindowStyle Hidden -PassThru -WorkingDirectory $PSScriptRoot -RedirectStandardError "$work\server.log"
        $ready=$false
        for ($i=0;$i -lt 150;$i++) {
            Start-Sleep -Milliseconds 500
            if($server.HasExited){throw "Service failed, check $work\server.log"}
            if ((Test-Path "$env:CAD_AGENT_DATA\session.bin") -and (Test-CadAgentServer)){ $ready=$true;break }
        }
        if(!$ready){New-Item -ItemType File -Path $env:CAD_AGENT_STOP | Out-Null;throw 'Local service did not start'}
        $shared=@{process=$server.Id;data=$env:CAD_AGENT_DATA;flag=$env:CAD_AGENT_STOP}
        $shared | ConvertTo-Json | Set-Content -Encoding UTF8 -LiteralPath $state
    }
    Set-Content -LiteralPath $lease -Value $shared.process
} finally { $mutex.ReleaseMutex() }
try {
    if ($ClientId) {
        $client=Get-Process -Id $ClientId
        if ($client.ProcessName -ne 'acad'){throw 'Expected AutoCAD process'}
        $client.WaitForExit()
    } else {
        if($Smoke){
            $ui=Start-Process -FilePath $desktop -PassThru -WindowStyle Hidden
            if (!$ui.WaitForExit(50000)){ $ui.Kill(); throw 'UI smoke timed out' }
        } else {
            $ui=Start-Process -FilePath $desktop -PassThru
            $ui.WaitForExit()
        }
        if($ui.ExitCode -ne 0){throw "Desktop failed ($($ui.ExitCode))"}
    }
} finally {
    Enter-CadAgentLauncher
    try {
        Remove-Item -LiteralPath $lease -ErrorAction SilentlyContinue
        $others=Get-ChildItem -LiteralPath $work -Filter 'lease-*' -File | Where-Object {
            $_.Name -match '^lease-(\d+)$' -and (Get-Process -Id ([int]$Matches[1]) -ErrorAction SilentlyContinue) -and
            [int](Get-Content -LiteralPath $_.FullName) -eq $shared.process
        }
        if (!$others) {
            New-Item -ItemType File -Path $shared.flag -Force | Out-Null
            $server=Get-Process -Id $shared.process -ErrorAction SilentlyContinue
            if($server -and !$server.WaitForExit(15000)){ throw 'Server still finishing tasks' }
        }
    } finally { $mutex.ReleaseMutex();$mutex.Dispose() }
}
