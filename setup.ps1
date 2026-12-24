param([switch]$NoPlugin)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
if (!$env:CAD_AGENT_WORK) { $env:CAD_AGENT_WORK='E:\codex work\CAD-Agent' }
$work=$env:CAD_AGENT_WORK
New-Item -ItemType Directory -Force $work | Out-Null
$env:TEMP=$work
$env:TMP=$work
$env:PIP_CACHE_DIR=Join-Path $work 'cache'
$env:PYTHONDONTWRITEBYTECODE='1'
function Invoke-CheckedTool {
    param([string]$Tool,[string[]]$Options)
    & $Tool @Options
    if ($LASTEXITCODE -ne 0) { throw "$Tool failed ($LASTEXITCODE)" }
}
function Get-PinnedSource {
    param([string]$Folder,[string]$Repository,[string]$Commit)
    if (!(Test-Path -LiteralPath "$Folder\.git")) {
        if ((Test-Path -LiteralPath $Folder) -and (Get-ChildItem -Force -LiteralPath $Folder)) {throw "Directory in use: $Folder"}
        Invoke-CheckedTool git @('init',$Folder)
        Invoke-CheckedTool git @('-C',$Folder,'remote','add','origin',"https://github.com/$Repository.git")
        Invoke-CheckedTool git @('-C',$Folder,'fetch','--depth','1','origin',$Commit)
        Invoke-CheckedTool git @('-C',$Folder,'checkout','--detach','FETCH_HEAD')
    }
    if ((git -C $Folder rev-parse HEAD) -ne $Commit) { throw "Unexpected revision in $Folder" }
}
Get-PinnedSource 'upstream\u-c4n-autocad-mcp' 'U-C4N/Autocad-MCP' '1a8c3415a83bfdbfd491211fb30ffc43b16c291e'
Get-PinnedSource 'upstream\puran-autocad-mcp' 'puran-water/autocad-mcp' '4e5aa9c6480a2096f739ff191cc5b25306c90281'
foreach ($name in 'env','puran') {
    $dir=Join-Path $work $name
    $python=Join-Path $dir 'Scripts\python.exe'
    if (!(Test-Path $python)) { Invoke-CheckedTool py @('-3.12','-m','venv',$dir) }
    $lock=if ($name -eq 'env') {'requirements.lock'} else {'puran.lock'}
    Invoke-CheckedTool $python @('-m','pip','install','--disable-pip-version-check','-r',$lock)
    if($name -eq 'puran'){ Invoke-CheckedTool $python @('-m','pip','install','--disable-pip-version-check','--no-deps','.\upstream\puran-autocad-mcp') }
    Invoke-CheckedTool $python @('-m','pip','check')
}
Invoke-CheckedTool dotnet @('build','apps/desktop','-c','Release')
if (!$NoPlugin -and (Test-Path 'C:\Program Files\Autodesk\AutoCAD 2026\AcMgd.dll')){
    Invoke-CheckedTool dotnet @('build','apps/autocad-plugin','-c','Release')
}
