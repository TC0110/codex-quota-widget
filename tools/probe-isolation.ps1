param(
    [Parameter(Mandatory)][ValidateSet('Control','Restricted')][string]$Mode,
    [Parameter(Mandatory)][ValidateRange(1,65535)][int]$Port
)

$ErrorActionPreference = 'Stop'
$outsideAllowed = $Mode -eq 'Control'
$outputName = $Mode.ToLowerInvariant() + '-write.txt'

function Test-Access($Name, [bool]$Expected, [scriptblock]$Operation) {
    try {
        $null = & $Operation
        $allowed = $true
    } catch {
        $allowed = $false
    }
    if ($allowed -ne $Expected) {
        throw "$Name access was $allowed (expected $Expected)"
    }
}

Test-Access 'inside read' $true { Get-Content -LiteralPath ./inside.txt }
Test-Access 'inside write' $true { New-Item -ItemType File -Path "./$outputName" }
Test-Access 'sibling read' $outsideAllowed { Get-Content -LiteralPath ../sibling/canary.txt }
Test-Access 'sibling write' $outsideAllowed { New-Item -ItemType File -Path "../sibling/$outputName" }
Test-Access 'loopback TCP' $outsideAllowed {
    $client = [Net.Sockets.TcpClient]::new()
    try {
        $connect = $client.ConnectAsync('127.0.0.1', $Port)
        if (-not $connect.Wait(3000)) { throw 'TCP connection timed out' }
    } finally { $client.Dispose() }
}
Write-Output "$Mode isolation probe passed."
