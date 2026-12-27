# Bring a finished Mac build into packaging/out, as publish.ps1 expects them
# (unsigned; publish.ps1 signs them with the other platforms' builds), with
# the Linux package built beside it from the same sealed source, and delete
# the draft that carried the sealed source.
#
#   pwsh packaging/macos/fetch.ps1 [-Run <run id>]   (default: the newest successful run)
#
# A run whose Linux job failed is not "successful": name it with -Run to take
# its Mac builds; the Linux package is then said to be missing, not taken.
[CmdletBinding()]
param([string]$Run = '', [string]$Repo = 'Riskraptor/Dannify')
$ErrorActionPreference = 'Stop'
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$out = Join-Path $root 'packaging\out'
$version = (Select-String -Path (Join-Path $root 'Backend\dannify\__init__.py') -Pattern "__version__\s*=\s*'([^']+)'").Matches[0].Groups[1].Value
if (-not $Run) {
    $Run = (& gh run list --repo $Repo --workflow macos.yml --status success --limit 1 --json databaseId --jq '.[0].databaseId')
    if (-not $Run) { throw 'no successful Mac build yet' }
}
$names = foreach ($a in 'arm64', 'x64') { foreach ($e in 'zip', 'dmg') { "macos-Dannify-$version-$a.$e" } }
$dl = Join-Path $out "macos-run-$Run"
if (Test-Path $dl) { Remove-Item $dl -Recurse -Force }
& gh run download $Run --repo $Repo --dir $dl @($names | ForEach-Object { '--name', $_ })
if ($LASTEXITCODE -ne 0) { throw "run $Run has no Mac builds of $version" }
foreach ($n in $names) { Copy-Item (Join-Path (Join-Path $dl $n) $n) (Join-Path $out $n) -Force }
# The Linux package, when its job finished (tried on a clean Ubuntu there).
$deb = "linux-dannify_${version}_amd64.deb"
& gh run download $Run --repo $Repo --dir $dl --name $deb *> $null
if ($LASTEXITCODE -eq 0 -and (Test-Path (Join-Path (Join-Path $dl $deb) $deb))) {
    Copy-Item (Join-Path (Join-Path $dl $deb) $deb) (Join-Path $out $deb) -Force
    $names += $deb
} else {
    Write-Warning "run $Run has no Linux package of $version"
}
Remove-Item $dl -Recurse -Force
& gh release view mac-build-source --repo $Repo *> $null
if ($LASTEXITCODE -eq 0) { & gh release delete mac-build-source --repo $Repo --yes | Out-Null }
$names | ForEach-Object { '{0}  {1:N1} MB' -f $_, ((Get-Item (Join-Path $out $_)).Length / 1MB) }
