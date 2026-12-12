$ErrorActionPreference = 'Stop'
$widgetFolder = $PSScriptRoot
$pythonWindowless = 'C:\Python311\pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonWindowless -PathType Leaf)) { throw 'Python 3.11 was not found. Update the Python path in this installer and Start Widget.vbs.' }
if (-not (Test-Path -LiteralPath (Join-Path $widgetFolder 'widget.pyw') -PathType Leaf)) { throw 'widget.pyw was not found beside this installer.' }
$startupFolder = [Environment]::GetFolderPath('Startup')
$linkPaths = @(
    (Join-Path $widgetFolder 'Codex Usage Widget.lnk'),
    (Join-Path $startupFolder 'Codex Usage Widget.lnk')
)
$linkShell = New-Object -ComObject WScript.Shell
foreach ($linkPath in $linkPaths) {
    $link = $linkShell.CreateShortcut($linkPath)
    $link.TargetPath = $pythonWindowless
    $link.Arguments = '"' + (Join-Path $widgetFolder 'widget.pyw') + '"'
    $link.WorkingDirectory = $widgetFolder
    $link.Description = 'Show the minimal usage widget while Codex is open'
    $link.IconLocation = $pythonWindowless + ',0'
    $link.Save()
    Write-Output ('Updated shortcut: ' + $linkPath)
}
