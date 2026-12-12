$ErrorActionPreference = 'Stop'
$startupFolder = [Environment]::GetFolderPath('Startup')
$startupLink = Join-Path $startupFolder 'Codex Usage Widget.lnk'
if (Test-Path -LiteralPath $startupLink -PathType Leaf) {
    Remove-Item -LiteralPath $startupLink
    Write-Output 'Automatic start removed. Quit the running watcher using its right-click menu.'
} else {
    Write-Output 'Automatic start was already disabled.'
}
