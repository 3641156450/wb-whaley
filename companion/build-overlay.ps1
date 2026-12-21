param(
    [string]$OutputPath
)

$ErrorActionPreference = 'Stop'
$sourceDir = $PSScriptRoot
$source = Join-Path $sourceDir 'WorkBuddyOverlay.cs'
if (-not (Test-Path -LiteralPath $source)) { throw "Source not found: $source" }
if (-not $OutputPath) { $OutputPath = Join-Path $sourceDir 'WorkBuddyOverlay.exe' }

$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $csc)) {
    throw 'C# compiler not found. Requires Windows with .NET Framework 4.x.'
}

& $csc /nologo /target:winexe /optimize+ "/out:$OutputPath" `
    /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.Web.Extensions.dll $source
if ($LASTEXITCODE -ne 0) { throw "csc failed with exit code $LASTEXITCODE" }

$logoSource = Join-Path $sourceDir 'whale-logo.png'
$logoTarget = Join-Path (Split-Path -Parent $OutputPath) 'whale-logo.png'
if ([string]::Equals($logoSource, $logoTarget, [StringComparison]::OrdinalIgnoreCase)) {
    Write-Host "Logo already beside output: $logoTarget"
} else {
    Copy-Item -LiteralPath $logoSource -Destination $logoTarget -Force
}
Write-Host "Built $OutputPath"
