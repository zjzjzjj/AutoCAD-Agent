param([switch]$Uninstall)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
if (!$env:CAD_AGENT_WORK) { $env:CAD_AGENT_WORK='E:\codex work\CAD-Agent' }
$env:TEMP=$env:CAD_AGENT_WORK
$env:TMP=$env:CAD_AGENT_WORK
$root=Join-Path $env:ProgramData 'Autodesk\ApplicationPlugins\CadAgent.bundle'
$plugin=Join-Path $root 'Contents\CadAgentPlugin.dll'
$manifest=Join-Path $root 'PackageContents.xml'
if ((Test-Path $manifest) -and !(Select-String -LiteralPath $manifest -SimpleMatch 'FF6BEDA5-806C-4D5D-9238-297E514AAF84' -Quiet)) {throw "Different plugin in $root"}
if($Uninstall){
    foreach($file in @($manifest,$plugin)) { if(Test-Path -LiteralPath $file){Remove-Item -LiteralPath $file} }
    return
}
dotnet build apps/autocad-plugin -c Release
if ($LASTEXITCODE) {throw 'AutoCAD plugin build failed'}
$src='dist\CadAgentPlugin\Release\net8.0-windows\CadAgentPlugin.dll'
New-Item -ItemType Directory -Force (Join-Path $root Contents) | Out-Null
if (!(Test-Path $plugin) -or (Get-FileHash $plugin).Hash -ne (Get-FileHash $src).Hash) {
    Copy-Item -LiteralPath $src -Destination $plugin
}
Copy-Item -LiteralPath apps\autocad-plugin\PackageContents.xml -Destination $manifest
Write-Output "AutoCAD 2026 plugin installed in $root. Restart AutoCAD if already running."
