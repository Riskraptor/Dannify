# Publish a release on Dannify's repository, beside every release before it.
# Installed copies update from its latest release.
#
#   pwsh packaging/publish.ps1 -Notes "what changed"
#   pwsh packaging/publish.ps1 -Notes (Get-Content notes.md -Raw)
#
# Runs wherever PowerShell does: releases are cut from Linux now.
#
# One release carries every platform: the Windows setup and package, the
# Linux .deb, the macOS apps and the Android APKs, all built by the release
# workflow on GitHub's machines when the tag is pushed. They come down
# unsigned: they are signed here, with the offline release key that never
# goes near GitHub, and every file is checked against the key installed
# copies trust before anything is uploaded. The APKs are signed first with
# the Android app's own key, which stays here too (see android/README.md).
#
# The Android signing needs the Android SDK's build-tools (apksigner, which
# runs on Java: JAVA_HOME), and the app's key: DANNIFY_APK_KEYSTORE names it
# (default ~/.dannify/dannify.keystore), and its password is in
# DANNIFY_APK_KEYSTORE_PASSWORD or in a file beside it, <keystore>.password.
#
# -WindowsFrom local takes the Windows files from packaging\out instead, as
# build.ps1 leaves them on a Windows desk, already signed.
#
# Since 4.17 the code is no longer on GitHub, and every build is made on the
# release machine (-BuildsFrom local, the default): the Linux .deb in WSL
# (packaging/linux/build-deb.sh), the APKs with Gradle, all left unsigned in
# packaging\out under the names a release carries, and signed here as the
# workflow's builds were. The release's tag is made on the public
# repository's main branch: push the release's code there first.
#
# Up to 4.6.1, builds went to a separate repository, dannify-releases, that
# carried the current build and nothing else, while the source was private.
# The source is public now; 4.6.2 was the last build put there as well, so
# that every copy installed from it could find its way here.

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Notes,
    # The tag is pushed with the merge, before this runs.
    [string]$Repo = 'Riskraptor/Dannify',
    # The platforms this release must carry. Leaving one out is a decision,
    # never something that happens because its build failed.
    [ValidateSet('windows', 'linux', 'macos', 'android')][string[]]$Platforms = @('windows', 'linux', 'macos', 'android'),
    # Where the Windows files come from: the release workflow, or a build.ps1
    # run on this machine.
    [ValidateSet('ci', 'local')][string]$WindowsFrom = 'local',
    # Where the other platforms' builds come from: packaging\out on this
    # machine, or (as up to 4.16) the release workflow on GitHub's machines.
    [ValidateSet('ci', 'local')][string]$BuildsFrom = 'local',
    # How long to wait for the release workflow to finish building.
    [int]$WaitMinutes = 90,
    # Also carry the 32-bit TV build, android-Dannify-<version>-arm32.apk.
    [switch]$Arm32,
    # Download, sign and check everything, then stop: nothing is published.
    [switch]$DryRun,
    # With -DryRun: take the builds from this workflow run rather than the
    # tag's own, to try the whole thing out on a branch.
    [Alias('FromRun')][string]$Run = '',
    # Where else the release's files are served, besides GitHub (each a base
    # address ending in /, the files named after it; {tag} is the release's
    # tag), as the signed update manifest names them, first to last. Copies
    # from 5.0 fetch from the first and fall back to the next, then GitHub:
    # GitHub's file servers can crawl on a phone's network (19 KB/s in
    # Kenya on 2026-10-28, against 4 MB/s elsewhere). The website mirrors the
    # newest release by itself on every build (redeploy it after publishing).
    [string[]]$Mirrors = @('https://dannify.kavangi.co.ke/dl/{tag}/', 'https://dannify-app.vercel.app/dl/{tag}/'),
    # The live site's clone: the signed update manifest is served from there
    # too, so copies from 5.0 find the update with GitHub down.
    [string]$LiveSite = (Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) 'dannify-live-site')
)

$ErrorActionPreference = 'Stop'
# The notes may be given as their file: its words, never its name (a name
# once went out as the release's whole description in latest.json).
if ($Notes -and (Test-Path -LiteralPath $Notes -PathType Leaf)) { $Notes = Get-Content -Raw -LiteralPath $Notes }
$root = Split-Path -Parent $PSScriptRoot
$out = Join-Path $PSScriptRoot 'out'
# Where the workflow's builds are put and signed. A dry run keeps to a folder
# of its own: on a branch it carries the version of a release already made,
# and must not write over that release's files.
$work = if ($DryRun) { Join-Path $out 'dry-run' } else { $out }
New-Item -ItemType Directory -Force $work | Out-Null
# The Python the signing runs on: the one named, or this checkout's own
# environment. Its place for this system only (Scripts on Windows, bin
# everywhere else): a checkout that has moved between the two can hold both.
$python = $env:DANNIFY_PYTHON
$own = Join-Path $root $(if ($env:OS -eq 'Windows_NT') { 'Backend/venv/Scripts/python.exe' } else { 'Backend/venv/bin/python' })
if (-not $python -and (Test-Path $own)) { $python = $own }
if (-not $python) { throw 'no Python to sign with: make Backend/venv (see the README) or set DANNIFY_PYTHON' }
$releaseKey = Join-Path $PSScriptRoot 'release_key.py'
# What release_key.py calls a signature file (signing.SIGNATURE_SUFFIX).
$sig = '.dsig'
$gh = 'C:\Program Files\GitHub CLI\gh.exe'
if (-not (Test-Path $gh)) { $gh = 'gh' }

$version = (Select-String -Path (Join-Path $root 'Backend/dannify/__init__.py') `
    -Pattern "__version__\s*=\s*'([^']+)'").Matches[0].Groups[1].Value
if (-not $version) { throw 'could not read the version' }
$tag = "v$version"

# No point waiting on a build for a key that is not there.
& $python $releaseKey public | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'no release signing key (see packaging/release_key.py)' }

# The installer (new installs, and Dannify 3.x moving to 4.0) and the package
# installed copies update from. Deliberately not manifest-* or files-*: 3.x
# would try to patch its old layout with those.
$windows = @("Dannify-Setup-$version.exe", "package-$version.json", "package-$version.zip")
$files = @()
$wanted = @()
if ($Platforms -contains 'windows') {
    if ($WindowsFrom -eq 'local') {
        $files += @(
            (Join-Path $out "Dannify-Setup-$version.exe"),
            (Join-Path $out "Dannify-Setup-$version.exe$sig"),
            (Join-Path $out "package-$version.json"),
            (Join-Path $out "package-$version.json$sig"),
            (Join-Path $out "package-$version.zip")
        )
        foreach ($f in $files) { if (-not (Test-Path $f)) { throw "missing $f (run build.ps1)" } }
    } else {
        $wanted += $windows
    }
}

# --- Built by the release workflow for this tag -----------------------------
if ($Platforms -contains 'linux') { $wanted += "linux-dannify_${version}_amd64.deb" }
if ($Platforms -contains 'macos') {
    foreach ($arch in 'arm64', 'x64') {
        $wanted += "macos-Dannify-$version-$arch.zip", "macos-Dannify-$version-$arch.dmg"
    }
}
$apks = @()
if ($Platforms -contains 'android') {
    # 32-bit TVs and sticks, only when asked: that build is made and checked apart.
    $apks = @('arm64', 'x86_64') + @(if ($Arm32) { 'arm32' }) | ForEach-Object { "android-Dannify-$version-$_.apk" }
    $wanted += $apks
}

# Everything the Android signing needs is checked before any waiting.
if ($apks) {
    $sdk = @($env:ANDROID_HOME, $env:ANDROID_SDK_ROOT, (Join-Path $HOME 'Android/sdk')) |
        Where-Object { $_ -and (Test-Path (Join-Path $_ 'build-tools')) } | Select-Object -First 1
    if (-not $sdk) { throw "no Android SDK build-tools for apksigner (set ANDROID_HOME)" }
    $apksigner = Get-ChildItem (Join-Path $sdk 'build-tools') -Directory |
        Sort-Object { [version](($_.Name -replace '-.*$', '') + '.0' * (3 - ($_.Name -replace '-.*$', '').Split('.').Count)) } -Descending |
        ForEach-Object { Join-Path $_.FullName $(if ($env:OS -eq 'Windows_NT') { 'apksigner.bat' } else { 'apksigner' }) } |
        Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $apksigner) { throw "no apksigner in $sdk/build-tools" }
    $keystore = if ($env:DANNIFY_APK_KEYSTORE) { $env:DANNIFY_APK_KEYSTORE } else { Join-Path $HOME '.dannify/dannify.keystore' }
    if (-not (Test-Path $keystore)) { throw "no Android signing key at $keystore (DANNIFY_APK_KEYSTORE)" }
    # The password is handed over by name, never on a command line.
    $keyPass = if ($env:DANNIFY_APK_KEYSTORE_PASSWORD) { 'env:DANNIFY_APK_KEYSTORE_PASSWORD' } else { "file:$keystore.password" }
    if (-not $env:DANNIFY_APK_KEYSTORE_PASSWORD -and -not (Test-Path "$keystore.password")) {
        throw "no password for $keystore (DANNIFY_APK_KEYSTORE_PASSWORD, or $keystore.password)"
    }
    # The certificate every Dannify APK has ever been signed with. Android
    # installs an update only over an app signed with the same key: an APK
    # signed with any other could never update a single phone.
    $certificate = (Get-Content (Join-Path $PSScriptRoot 'android/certificate.sha256') -Raw).Trim().ToLower()
}
if ($Run -and -not $DryRun) { throw '-Run is for -DryRun only: a release carries the builds of its own tag' }
if ($wanted -and $BuildsFrom -eq 'local') {
    # Built here, unsigned, under the names the release carries.
    foreach ($name in $wanted) {
        $built = Join-Path $out $name
        if (-not (Test-Path $built)) { throw "missing ${built}: build it first (see the top of this file)" }
        $dest = Join-Path $work $name
        if ($dest -ne $built) { Copy-Item $built $dest -Force }
        $files += $dest
    }
}
if ($wanted -and $BuildsFrom -eq 'ci') {
    $requestedRun = $Run
    $workflowRun = $null
    if ($requestedRun) {
        $workflowRun = & $gh run view $requestedRun --repo $Repo --json databaseId,status,conclusion | ConvertFrom-Json
        if (-not $workflowRun -or $workflowRun.status -ne 'completed') { throw "workflow run $requestedRun has not finished" }
    } else {
        $sha = (& git -c safe.directory=* -C $root rev-list -n 1 $tag).Trim()
        if (-not $sha) { throw "no tag $tag here; push it first" }
        Write-Host "Waiting for the release workflow on $tag ($($sha.Substring(0, 9)))" -ForegroundColor Cyan
        $deadline = (Get-Date).AddMinutes($WaitMinutes)
    }
    while (-not $workflowRun) {
        $runs = & $gh run list --repo $Repo --workflow release.yml --limit 30 --json databaseId,headSha,status,conclusion,event | ConvertFrom-Json
        $workflowRun = $runs | Where-Object { $_.headSha -eq $sha -and $_.event -in @('push', 'workflow_dispatch') } | Select-Object -First 1
        if ($workflowRun -and $workflowRun.status -ne 'completed') {
            if ((Get-Date) -gt $deadline) { throw 'the release workflow did not finish in time' }
            & $gh run watch $workflowRun.databaseId --repo $Repo --exit-status --interval 30 | Out-Null
            $workflowRun = $null
            continue
        }
        if (-not $workflowRun) {
            if ((Get-Date) -gt $deadline) { throw "no release workflow run for $tag" }
            Start-Sleep -Seconds 20
        }
    }
    if ($workflowRun.conclusion -ne 'success') { throw "the release workflow for $tag ended: $($workflowRun.conclusion)" }

    $ci = Join-Path $work "ci-$version"
    if (Test-Path $ci) { Remove-Item $ci -Recurse -Force }
    # Only what this release carries: the run also keeps screenshots and
    # parts of its own, and every megabyte comes down this machine's line.
    $names = $wanted | ForEach-Object { '--name', $_ }
    & $gh run download $workflowRun.databaseId --repo $Repo --dir $ci @names
    if ($LASTEXITCODE -ne 0) { throw 'could not download the workflow builds' }
    foreach ($name in $wanted) {
        $found = Get-ChildItem -Path $ci -Recurse -File -Filter $name | Select-Object -First 1
        if (-not $found) { throw "the workflow did not build $name" }
        $dest = Join-Path $work $name
        Copy-Item $found.FullName $dest -Force
        $files += $dest
    }
}
if ($wanted) {

    # The APKs first get the Android app's own signature, which the release
    # signature below then covers with the rest of the file.
    foreach ($name in $apks) {
        $apk = Join-Path $work $name
        Write-Host "Signing $name for Android" -ForegroundColor Cyan
        & $apksigner sign --ks $keystore --ks-pass $keyPass --ks-key-alias dannify --v4-signing-enabled false $apk
        if ($LASTEXITCODE -ne 0) { throw "signing $name for Android failed" }
        $printed = & $apksigner verify --print-certs $apk
        if ($LASTEXITCODE -ne 0) { throw "$name does not verify as an APK" }
        $found = $printed | Select-String 'certificate SHA-256 digest: ([0-9a-f]{64})' | Select-Object -First 1
        $digest = if ($found) { $found.Matches[0].Groups[1].Value } else { '' }
        if ($digest -ne $certificate) { throw "$name is signed with another key ($digest), not the app's ($certificate)" }
    }

    # Signed here, with the offline key. release_key.py refuses to sign with
    # any key but the one installed copies trust. The package archive has no
    # signature of its own: the signed list names the hash of every file in it.
    Write-Host 'Signing the builds' -ForegroundColor Cyan
    $toSign = $wanted | Where-Object { $_ -notlike 'package-*.zip' } | ForEach-Object { Join-Path $work $_ }
    & $python $releaseKey sign-release @toSign
    if ($LASTEXITCODE -ne 0) { throw 'signing the platform builds failed' }
    $files += $toSign | ForEach-Object { "$_$sig" }
}

# --- Every file checked against the key the app carries --------------------
# Every installed copy from 4.7.0 on refuses an update that does not verify,
# so a release that would be refused everywhere is never put up at all.
$signed = $files | Where-Object { $_ -notlike "*$sig" -and $_ -notlike '*package-*.zip' }
& $python $releaseKey verify-release @signed
if ($LASTEXITCODE -ne 0) { throw 'a release file does not verify against PUBLIC_KEY in updates.py' }

# --- The release, described by itself -------------------------------------
# What installed copies read first (updates._from_description). GitHub's API
# answers 60 times an hour per address, shared by everyone behind one router
# (often a whole mobile network), and up to 4.14.1 a copy that was refused
# said "Could not check for updates" until the hour turned. This file is
# fetched like any download, from /releases/latest/download/, with no such
# limit. Its every file is still checked against its signature before use.
$described = Join-Path $work 'latest.json'
$assets = @($files | ForEach-Object {
    $leaf = Split-Path $_ -Leaf
    [ordered]@{
        name                 = $leaf
        size                 = (Get-Item $_).Length
        browser_download_url = "https://github.com/$Repo/releases/download/$tag/$leaf"
    }
})
[ordered]@{
    tag_name     = $tag
    name         = "Dannify $version"
    body         = $Notes
    html_url     = "https://github.com/$Repo/releases/tag/$tag"
    published_at = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    assets       = $assets
} | ConvertTo-Json -Depth 5 | Set-Content -Path $described -Encoding utf8NoBOM
$files += $described

# --- The signed update manifest (5.0) ----------------------------------------
# One file, signed with the release key and valid for 60 days, that says what
# this release is and where its files are (updates._from_manifest). Served
# from the live site, the website and GitHub, so copies from 5.0 find and
# fetch the update with GitHub down. Each file is still checked against its
# own signature as before.
$manifestPath = Join-Path $work 'update.json'
$mirrorBases = @($Mirrors | Where-Object { $_ } | ForEach-Object { $_.Replace('{tag}', $tag).TrimEnd('/') + '/' }) + @("https://github.com/$Repo/releases/download/$tag/")
$listed = @($files | Where-Object { (Split-Path $_ -Leaf) -ne 'latest.json' } | ForEach-Object {
    [ordered]@{
        name   = Split-Path $_ -Leaf
        size   = (Get-Item $_).Length
        sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $_).Hash.ToLowerInvariant()
    }
})
[ordered]@{
    version   = $version
    tag       = $tag
    published = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    expires   = [int64]([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() + 60 * 86400)
    notes     = $Notes
    page      = "https://github.com/$Repo/releases/tag/$tag"
    mirrors   = $mirrorBases
    files     = $listed
} | ConvertTo-Json -Depth 5 | Set-Content -Path $manifestPath -Encoding utf8NoBOM
& $python $releaseKey sign update $version $manifestPath
if ($LASTEXITCODE -ne 0) { throw 'the update manifest could not be signed' }
$files += $manifestPath
$files += "$manifestPath$sig"

if ($DryRun) {
    Write-Host "Dry run: $($files.Count) files signed and checked, nothing published." -ForegroundColor Green
    $files | ForEach-Object { '  ' + (Split-Path $_ -Leaf) }
    return
}

Write-Host "Publishing $tag on $Repo with $($files.Count) files" -ForegroundColor Cyan
# A release goes up as a draft, one file at a time (each tried again when an
# upload fails, as large ones do on a slow line), is checked file by file,
# and only then made public. Run again after anything stops it: it carries
# on with the draft already there instead of leaving it behind. (One upload
# of every file at once could fail halfway and leave a draft nobody sees.)
$existing = & $gh release view $tag --repo $Repo --json isDraft,assets 2>$null | ConvertFrom-Json
if ($existing -and -not $existing.isDraft) {
    throw "${tag} is already published on ${Repo}: nothing to do (delete it by hand first only if it must be replaced)"
}
if (-not $existing) {
    # The tag: pushed with the code when CI made the builds; made on the
    # public main branch otherwise.
    $tagArgs = if ($BuildsFrom -eq 'ci') { @('--verify-tag') } else { @('--target', 'main') }
    & $gh release create $tag --repo $Repo @tagArgs --draft --title "Dannify $version" --notes $Notes
    if ($LASTEXITCODE -ne 0) { throw "gh release create failed ($LASTEXITCODE)" }
    $existing = [pscustomobject]@{ isDraft = $true; assets = @() }
}
$have = @{}
foreach ($a in @($existing.assets)) { $have[$a.name] = [int64]$a.size }
foreach ($f in $files) {
    $name = Split-Path $f -Leaf
    $size = (Get-Item -LiteralPath $f).Length
    if ($have.ContainsKey($name) -and $have[$name] -eq $size) { continue }
    $done = $false
    for ($try = 1; $try -le 6 -and -not $done; $try++) {
        & $gh release upload $tag $f --repo $Repo --clobber
        $done = ($LASTEXITCODE -eq 0)
        if (-not $done) { Write-Host "  ${name}: upload failed, trying again ($try)" -ForegroundColor Yellow; Start-Sleep -Seconds (15 * $try) }
    }
    if (-not $done) { throw "$name could not be uploaded: run publish.ps1 again to carry on" }
}
$up = (& $gh release view $tag --repo $Repo --json assets --jq '.assets[] | "\(.name) \(.size)"') | Sort-Object
$want = $files | ForEach-Object { "$(Split-Path $_ -Leaf) $((Get-Item -LiteralPath $_).Length)" } | Sort-Object
if (($up -join '|') -ne ($want -join '|')) { throw "$tag's files on GitHub differ from the ones signed here: run publish.ps1 again" }
& $gh release edit $tag --repo $Repo --draft=false --latest
if ($LASTEXITCODE -ne 0) { throw "making $tag public failed ($LASTEXITCODE): run publish.ps1 again" }

# The manifest on the live site too: copies from 5.0 ask there first.
if ($LiveSite -and (Test-Path (Join-Path $LiveSite 'public'))) {
    Copy-Item -LiteralPath $manifestPath, "$manifestPath$sig" -Destination (Join-Path $LiveSite 'public') -Force
    git -C $LiveSite add public/update.json "public/update.json$sig"
    git -C $LiveSite -c user.name=Riskraptor -c user.email=262344856+Riskraptor@users.noreply.github.com commit -q -m "Update manifest for $tag"
    git -C $LiveSite push -q origin live
    if ($LASTEXITCODE -ne 0) { Write-Warning "The live site did not take the update manifest: push $LiveSite by hand" }
} else {
    Write-Warning "No live site clone at ${LiveSite}: the update manifest is on GitHub only"
}

Write-Host "Done. $tag is the latest release on $Repo." -ForegroundColor Green
