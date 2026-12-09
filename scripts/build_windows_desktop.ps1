param(
    [Parameter(Mandatory = $true)]
    [string]$Version,
    [string]$PythonExe = "python"
)

$ErrorActionPreference = "Stop"
$repositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location -LiteralPath $repositoryRoot

$buildMetadataPath = Join-Path $repositoryRoot ".desktop-build"
New-Item -ItemType Directory -Path $buildMetadataPath -Force | Out-Null
$versionPath = Join-Path $buildMetadataPath "APP_VERSION.txt"
[System.IO.File]::WriteAllText($versionPath, $Version, [System.Text.UTF8Encoding]::new($false))

$pythonCommand = Get-Command $PythonExe -ErrorAction Stop
$pythonRoot = Split-Path -Parent $pythonCommand.Source
$runtimeDllDirectories = @(
    (Join-Path $pythonRoot "Library\bin"),
    (Join-Path $pythonRoot "DLLs")
) | Where-Object { Test-Path -LiteralPath $_ }
if ($runtimeDllDirectories) {
    $env:PATH = (($runtimeDllDirectories -join ";") + ";" + $env:PATH)
}

& $PythonExe -m PyInstaller --noconfirm --clean desktop_launcher.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE." }

$executablePath = Join-Path $repositoryRoot "dist\ValidationService.exe"
& $executablePath --smoke-test
if ($LASTEXITCODE -ne 0) { throw "Packaged dashboard smoke test failed with exit code $LASTEXITCODE." }

Write-Output "Windows executable created: $executablePath"
