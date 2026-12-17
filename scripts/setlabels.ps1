param(
    [Parameter(Mandatory)][string]$Image,
    [Parameter(Mandatory)][string]$LogZip
)

Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $LogZip -ErrorAction Stop).Path)
try {
    $logs = @{}
    foreach ($name in @('tor-tests.log', 'runtime-validation.log', 'tor-source.log', 'tcmalloc-build.log', 'webtunnel-source.log')) {
        $entry = $zip.GetEntry($name)
        if ($null -eq $entry) { throw "Missing ZIP entry: $name" }
        $reader = [IO.StreamReader]::new($entry.Open())
        try { $logs[$name] = $reader.ReadToEnd() }
        finally { $reader.Dispose() }
    }
    # The WebTunnel build log has a different name in GEN, PGO-use and Stable.
    $goBuildEntries = @(@('go-pgo-build.log', 'webtunnel-pgo-build.log', 'webtunnel-build.log') | Where-Object { $null -ne $zip.GetEntry($_) })
    if ($goBuildEntries.Count -ne 1) { throw 'Missing or ambiguous WebTunnel build log. Image unchanged.' }
    $reader = [IO.StreamReader]::new($zip.GetEntry($goBuildEntries[0]).Open())
    try { $logs['go-build'] = $reader.ReadToEnd() }
    finally { $reader.Dispose() }
}
finally { $zip.Dispose() }

$gcc = [regex]::Match($logs['tor-tests.log'], '(?m)^GCC[ \t]*:[ \t]*gcc-\d+[ \t]+\(Debian[ \t]+([0-9A-Za-z.+:~\-]+)\)[ \t]+(\d+(?:\.\d+)+)[ \t]*\r?$')
$tor = [regex]::Match($logs['runtime-validation.log'], '(?m)^Tor version (\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.+-]+)?)(?=[ \t\r\n]|$)')
$ssl = [regex]::Match($logs['runtime-validation.log'], '(?m)^Tor is running on [^\r\n]*?\bOpenSSL (\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.+-]+)?)(?=,|[ \t\r\n]|$)')
if (-not ($gcc.Success -and $tor.Success -and $ssl.Success)) {
    throw 'Could not extract GCC, Tor or OpenSSL version. Image unchanged.'
}

# Read actual component versions from the linked-library report and build logs.
# Reject missing or conflicting values before changing the image.
function Get-VerifiedVersion([string]$Log, [string]$Pattern, [string]$Component) {
    $values = @([regex]::Matches($Log, $Pattern) | ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique)
    if ($values.Count -ne 1) { throw "Missing or conflicting $Component version. Image unchanged." }
    return $values[0]
}
$libeventVersion = Get-VerifiedVersion $logs['runtime-validation.log'] '(?m)^Tor is running on [^\r\n]*?\bLibevent (\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.+-]+)?)(?=,|[ \t\r\n]|$)' 'libevent'
$glibcVersion = Get-VerifiedVersion $logs['runtime-validation.log'] '(?m)^Tor is running on [^\r\n]*?\bGlibc (\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.+-]+)?)(?=,|[ \t\r\n]|$)' 'glibc'
$zlibVersion = Get-VerifiedVersion $logs['runtime-validation.log'] '(?m)^Tor is running on [^\r\n]*?\bZlib (\d+(?:\.[0-9A-Za-z]+)+(?:[-+][0-9A-Za-z.+-]+)?)(?=,|[ \t\r\n]|$)' 'zlib'
$xzVersion = Get-VerifiedVersion $logs['runtime-validation.log'] '(?m)^Tor is running on [^\r\n]*?\bLiblzma (\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.+-]+)?)(?=,|[ \t\r\n]|$)' 'xz'
$zstdVersion = Get-VerifiedVersion $logs['runtime-validation.log'] '(?m)^Tor is running on [^\r\n]*?\bLibzstd (\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.+-]+)?)(?=,|[ \t\r\n]|$)' 'zstd'
$gperftoolsVersion = Get-VerifiedVersion $logs['tcmalloc-build.log'] '(?m)^echo ''Version: (\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.+-]+)?)'' >> "libtcmalloc\.pc"\.tmp[ \t]*\r?$' 'gperftools'
$webtunnelVersion = Get-VerifiedVersion $logs['go-build'] '\\nmod\\tgitlab\.torproject\.org/tpo/anti-censorship/pluggable-transports/webtunnel\\t(v\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.+-]+)?|\(devel\))\\t' 'webtunnel'
$goVersion = Get-VerifiedVersion $logs['webtunnel-source.log'] '(?m)^go version go(\d+(?:\.\d+)+(?:[A-Za-z0-9.+-]+)?)[ \t]+linux/amd64[ \t]*\r?$' 'go'
$webtunnelVersion = $webtunnelVersion -creplace '^v', ''
if ($goVersion -cne (Get-VerifiedVersion $logs['go-build'] '(?m)^go version go(\d+(?:\.\d+)+(?:[A-Za-z0-9.+-]+)?)[ \t]+linux/amd64[ \t]*\r?$' 'Go build')) { throw 'Go version differs between source and build logs. Image unchanged.' }

# Require consistent source identity across the build logs.
$source = $logs['tor-source.log']
$refs = @([regex]::Matches($source, '(?m)^Requested ref[ \t]*:[ \t]*([A-Za-z0-9._/+-]+)[ \t]*\r?$') | ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique)
$commits = @([regex]::Matches($source, '(?m)^Actual commit[ \t]*:[ \t]*([0-9a-f]{40})[ \t]*\r?$') | ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique)
$expected = @([regex]::Matches($source, '(?m)^Expected (?:commit|SHA)[ \t]*:[ \t]*([0-9a-f]{40})[ \t]*\r?$') | ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique)
$runtimeCommit = [regex]::Match($logs['runtime-validation.log'], '(?m)^Tor version [^\r\n]*?\(git-([0-9a-f]{7,40})\)')
if ($refs.Count -ne 1 -or $commits.Count -ne 1 -or $expected.Count -ne 1 -or $commits[0] -cne $expected[0] -or -not $runtimeCommit.Success -or -not $commits[0].StartsWith($runtimeCommit.Groups[1].Value, [StringComparison]::Ordinal)) {
    throw 'Missing or inconsistent Tor source identity in logs. Image unchanged.'
}

# Compare the actual executable and embedded logs with the supplied ZIP.
$originalId = docker image inspect --format '{{.Id}}' $Image
if ($LASTEXITCODE -ne 0 -or -not $originalId) { throw "Cannot inspect $Image" }
$live = docker run --rm --entrypoint /usr/bin/tor $originalId --version
if ($LASTEXITCODE -ne 0) { throw "Cannot verify Tor version in $Image" }
$liveText = $live -join "`n"
$liveVersion = [regex]::Match($liveText, '(?m)^Tor version (\S+) \(git-([0-9a-f]{7,40})\)')
if (-not $liveVersion.Success -or $liveVersion.Groups[1].Value -cne $tor.Groups[1].Value -or -not $commits[0].StartsWith($liveVersion.Groups[2].Value, [StringComparison]::Ordinal)) {
    throw 'Tor executable does not match supplied logs. Image unchanged.'
}
$zipHash = (Get-FileHash -LiteralPath $LogZip -Algorithm SHA256 -ErrorAction Stop).Hash.ToLowerInvariant()
$embedded = docker run --rm --entrypoint sh $originalId -c 'for f in /build-logs/pgo-build-logs.zip /build-logs/build-logs.zip; do if [ -f "$f" ]; then sha256sum "$f"; fi; done'
if ($LASTEXITCODE -ne 0 -or -not @($embedded | Where-Object { $_ -match ('^' + $zipHash + '\s') }).Count) {
    throw 'Supplied ZIP does not match embedded build logs. Image unchanged.'
}

$labels = [ordered]@{
    'io.github.mittar.gcc.version'         = $gcc.Groups[2].Value
    'io.github.mittar.gcc.package.version' = $gcc.Groups[1].Value
    'io.github.mittar.tor.version'         = $tor.Groups[1].Value
    'io.github.mittar.openssl.version'     = $ssl.Groups[1].Value
    'io.github.mittar.libevent.version'   = $libeventVersion
    'io.github.mittar.glibc.version'      = $glibcVersion
    'io.github.mittar.zlib.version'       = $zlibVersion
    'io.github.mittar.xz.version'         = $xzVersion
    'io.github.mittar.zstd.version'       = $zstdVersion
    'io.github.mittar.gperftools.version' = $gperftoolsVersion
    'io.github.mittar.webtunnel.version'  = $webtunnelVersion
    'io.github.mittar.go.version'         = $goVersion
    'io.github.mittar.tor.ref'             = $refs[0]
    'io.github.mittar.tor.commit'          = $commits[0]
    'org.opencontainers.image.version'    = $tor.Groups[1].Value
}

$before = docker image inspect --format '{{json .RootFS.Layers}}' $originalId
if ($LASTEXITCODE -ne 0) { throw "Cannot inspect $Image" }

$oldJson = docker image inspect --format '{{json .Config.Labels}}' $originalId
if ($LASTEXITCODE -ne 0) { throw "Cannot inspect labels: $Image" }
$oldLabels = $oldJson | ConvertFrom-Json -ErrorAction Stop
foreach ($key in $labels.Keys) {
    if ($oldLabels.$key -cne $labels[$key]) {
        Write-Host "${key} : '$($oldLabels.$key)' -> '$($labels[$key])'"
    }
}

# Metadata-only build: inherit the image and replace only the selected labels.
$stagingId = [Guid]::NewGuid().ToString('N')
$sourceTag = "webtunnel-label-staging:${stagingId}-source"
$candidateTag = "webtunnel-label-staging:${stagingId}-result"

try {
    docker image tag $originalId $sourceTag
    if ($LASTEXITCODE -ne 0) { throw "Cannot create staging source tag" }

    $dockerfile = @("FROM $sourceTag") + @(
        foreach ($key in $labels.Keys) { 'LABEL {0}="{1}"' -f $key, $labels[$key] }
    )
    ($dockerfile -join "`n") | docker buildx build --load --pull=false --provenance=false -t $candidateTag -
    if ($LASTEXITCODE -ne 0) { throw "Metadata build failed: $Image" }

    $candidateId = docker image inspect --format '{{.Id}}' $candidateTag
    if ($LASTEXITCODE -ne 0 -or -not $candidateId) { throw "Cannot inspect staging image" }

    $after = docker image inspect --format '{{json .RootFS.Layers}}' $candidateId
    if ($LASTEXITCODE -ne 0 -or $before -cne $after) { throw "RootFS verification failed: $Image" }
    $actualJson = docker image inspect --format '{{json .Config.Labels}}' $candidateId
    if ($LASTEXITCODE -ne 0) { throw "Cannot inspect staging labels: $Image" }
    $actual = $actualJson | ConvertFrom-Json -ErrorAction Stop
    foreach ($key in $labels.Keys) {
        if ($actual.$key -cne $labels[$key]) { throw "Label verification failed: $key" }
        Write-Host "$key = $($labels[$key])"
    }

    $currentId = docker image inspect --format '{{.Id}}' $Image
    if ($LASTEXITCODE -ne 0 -or $currentId -cne $originalId) {
        throw "Original image tag changed during metadata update: $Image"
    }

    docker image tag $candidateId $Image
    if ($LASTEXITCODE -ne 0) { throw "Cannot replace image tag: $Image" }

    $publishedId = docker image inspect --format '{{.Id}}' $Image
    if ($LASTEXITCODE -ne 0 -or $publishedId -cne $candidateId) {
        throw "Final tag verification failed: $Image"
    }
}
finally {
    foreach ($tag in @($candidateTag, $sourceTag)) {
        docker image inspect $tag 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
            docker image rm $tag | Out-Null
            if ($LASTEXITCODE -ne 0) { Write-Warning "Cannot remove staging tag: $tag" }
        }
    }
}
Write-Host "OK: $Image labels updated; RootFS layers unchanged."
