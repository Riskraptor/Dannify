# Start a Mac build of this checkout on GitHub's Mac machines.
#
#   pwsh packaging/macos/send.ps1 [-Commit HEAD]
#
# Seals the source (seal.py), puts it in a draft release only the owner can
# see (mac-build-source, replaced each time), and starts the "Mac builds"
# workflow on the public repository. When it has finished, fetch.ps1 brings
# the builds into packaging/out, where publish.ps1 signs them with the rest.
# Needs the E: drive (the sealing key) and gh signed in as the owner.
[CmdletBinding()]
param([string]$Commit = 'HEAD', [string]$Repo = 'Riskraptor/Dannify')
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$root = Split-Path (Split-Path $here -Parent) -Parent
$python = Join-Path $root 'Backend\.venv\Scripts\python.exe'
$env_ = Join-Path $here '.sealenv'
# A Python of its own: the cryptography library must never reach a build.
if (-not (Test-Path (Join-Path $env_ 'Scripts\python.exe'))) {
    & $python -m venv $env_
    & (Join-Path $env_ 'Scripts\python.exe') -m pip install --quiet --disable-pip-version-check cryptography
    if ($LASTEXITCODE -ne 0) { throw 'could not set up the sealing Python' }
}
$sha = (& git -C $root rev-parse $Commit).Trim()
$version = (& git -C $root show "${sha}:Backend/dannify/__init__.py" | Select-String "__version__\s*=\s*'([^']+)'").Matches[0].Groups[1].Value
$sealed = Join-Path ([System.IO.Path]::GetTempPath()) 'source.tar.gz.enc'
$digest = (& (Join-Path $env_ 'Scripts\python.exe') (Join-Path $here 'seal.py') $sha $sealed).Trim()
if ($LASTEXITCODE -ne 0 -or $digest.Length -ne 64) { throw 'sealing the source failed' }
try {
    & gh release view mac-build-source --repo $Repo *> $null
    if ($LASTEXITCODE -eq 0) { & gh release delete mac-build-source --repo $Repo --yes | Out-Null }
    & gh release create mac-build-source --repo $Repo --draft --title 'Mac build source (sealed, never published)' `
        --notes 'Sealed source for the Mac build workflow. Draft only: never publish. Deleted after each build.' $sealed
    if ($LASTEXITCODE -ne 0) { throw 'could not put the sealed source in its draft' }
} finally {
    Remove-Item $sealed -ErrorAction SilentlyContinue
}
& gh workflow run macos.yml --repo $Repo -f "version=$version" -f "source_sha256=$digest"
if ($LASTEXITCODE -ne 0) { throw 'could not start the Mac build' }
Write-Host "Mac build of $version ($($sha.Substring(0, 9))) started: https://github.com/$Repo/actions/workflows/macos.yml" -ForegroundColor Green
