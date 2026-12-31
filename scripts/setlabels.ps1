param(
    [Parameter(Mandatory)][string]$Image,
    [Parameter(Mandatory)][string]$LogZip
)

$ErrorActionPreference = 'Stop'
function Convert-ImageJson([string]$Json) {
    if ((Get-Command ConvertFrom-Json).Parameters.ContainsKey('DateKind')) {
        ConvertFrom-Json -InputObject $Json -DateKind String
    } else { ConvertFrom-Json -InputObject $Json }
}
$originalId = docker image inspect --format '{{.Id}}' $Image
if ($LASTEXITCODE -ne 0 -or -not $originalId) { throw "Cannot inspect $Image" }
$oldJson = docker image inspect --format '{{json .Config.Labels}}' $originalId
if ($LASTEXITCODE -ne 0) { throw "Cannot inspect labels: $Image" }
$oldLabels = Convert-ImageJson $oldJson

Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $LogZip -ErrorAction Stop).Path)
try {
    $logs = @{}
    foreach ($name in @('tor-tests.log', 'runtime-validation.log', 'tor-source.log', 'tcmalloc-build.log', 'webtunnel-source.log', 'zlib-build.log', 'tor-pgo-build.log')) {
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

# Read the native zlib-ng release, not the zlib-compatible API version reported by Tor.
$zlibNgVersion = Get-VerifiedVersion $logs['zlib-build.log'] '(?m)^-- ZLIBNG_HEADER_VERSION:[ \t]*([0-9]+(?:\.[0-9A-Za-z]+)+(?:[-+][0-9A-Za-z.+-]+)?)[ \t]*\r?$' 'zlib-ng native'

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
$live = docker run --rm --entrypoint /usr/bin/tor $originalId --version
if ($LASTEXITCODE -ne 0) { throw "Cannot verify Tor version in $Image" }
$liveText = $live -join "`n"
$liveVersion = [regex]::Match($liveText, '(?m)^Tor version (\S+) \(git-([0-9a-f]{7,40})\)')
if (-not $liveVersion.Success -or $liveVersion.Groups[1].Value -cne $tor.Groups[1].Value -or -not $commits[0].StartsWith($liveVersion.Groups[2].Value, [StringComparison]::Ordinal)) {
    throw 'Tor executable does not match supplied logs. Image unchanged.'
}
$zipHash = (Get-FileHash -LiteralPath $LogZip -Algorithm SHA256 -ErrorAction Stop).Hash.ToLowerInvariant()
$hashTemp = Join-Path ([IO.Path]::GetTempPath()) ('webtunnel-hash-' + [Guid]::NewGuid().ToString('N'))
$hashContainer = $null
$embeddedMatch = $false
try {
    New-Item -ItemType Directory -Path $hashTemp | Out-Null
    $hashContainer = docker create $originalId
    if ($LASTEXITCODE -ne 0 -or -not $hashContainer) { throw 'Cannot create container for log verification. Image unchanged.' }
    foreach ($name in @('pgo-build-logs.zip', 'build-logs.zip')) {
        $local = Join-Path $hashTemp $name
        $copyExit = & {
            $ErrorActionPreference = 'Continue'
            $PSNativeCommandUseErrorActionPreference = $false
            docker cp -L "${hashContainer}:/build-logs/$name" $local 2>$null | Out-Null
            $LASTEXITCODE
        }
        if ($copyExit -ne 0) { continue }
        if ((Get-FileHash -LiteralPath $local -Algorithm SHA256 -ErrorAction Stop).Hash.ToLowerInvariant() -ceq $zipHash) {
            $embeddedMatch = $true
            break
        }
    }
    if (-not $embeddedMatch) { throw 'Supplied ZIP does not match embedded build logs. Image unchanged.' }
} finally {
    try {
        if ($hashContainer) {
            docker rm -v $hashContainer | Out-Null
            if ($LASTEXITCODE -ne 0) { throw 'Cannot remove log verification container.' }
        }
    } finally {
        if (Test-Path -LiteralPath $hashTemp) { Remove-Item -LiteralPath $hashTemp -Recurse -Force }
    }
}

# Extract exact component source revisions from BUILD-INFO files embedded in the
# same verified image. OpenSSL does not print its complete BUILD-INFO in its own log.
function Get-VerifiedLogValue([string]$Log, [string]$Pattern, [string]$Name) {
    $values = @([regex]::Matches($Log, $Pattern) | ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique)
    if ($values.Count -ne 1) { throw "Missing or conflicting $Name in source metadata. Image unchanged." }
    return $values[0]
}
$componentSources = @(
    @{ Name = 'openssl';    Path = '/opt/openssl/BUILD-INFO';          CommitKey = 'COMMIT' },
    @{ Name = 'libevent';   Path = '/usr/local/share/tor-stack/libevent.BUILD-INFO'; CommitKey = 'LIBEVENT_COMMIT' },
    @{ Name = 'glibc';      Path = '/opt/glibc/BUILD-INFO';    CommitKey = 'GLIBC_COMMIT' },
    @{ Name = 'zlib';       Path = '/usr/local/share/tor-stack/zlib.BUILD-INFO';     CommitKey = 'ZLIB_COMMIT' },
    @{ Name = 'xz';         Path = '/usr/local/share/tor-stack/xz.BUILD-INFO';       CommitKey = 'XZ_COMMIT' },
    @{ Name = 'zstd';       Path = '/usr/local/share/tor-stack/zstd.BUILD-INFO';     CommitKey = 'ZSTD_COMMIT' },
    @{ Name = 'gperftools'; Path = '/usr/local/share/tor-stack/tcmalloc.BUILD-INFO';          CommitKey = 'COMMIT' }
)
$sourceLabels = [ordered]@{}
foreach ($component in $componentSources) {
    $componentInfo = docker run --rm --entrypoint cat $originalId $component.Path
    if ($LASTEXITCODE -ne 0 -or -not $componentInfo) {
        throw "Cannot read embedded BUILD-INFO for $($component.Name). Image unchanged."
    }
    $componentLog = $componentInfo -join "`n"
    $commitPattern = '(?m)^' + [regex]::Escape($component.CommitKey) + '[ \t]+([0-9a-f]{40})[ \t]*\r?$'
    $sourceLabels[('io.github.mittar.{0}.commit' -f $component.Name)] = Get-VerifiedLogValue $componentLog $commitPattern "$($component.Name) commit"
}
$sourceLabels['io.github.mittar.webtunnel.commit'] = Get-VerifiedLogValue $logs['webtunnel-source.log'] '(?m)^(?:Actual commit[ \t]*:[ \t]*|WebTunnel commit:[ \t]*|WEBTUNNEL_ACTUAL_COMMIT=)([0-9a-f]{40})[ \t]*\r?$' 'WebTunnel commit'

# Record user-facing compilation options. Use actual build evidence.
$torBuild = [string]$logs['tor-pgo-build.log']
$hardening = @([regex]::Matches($torBuild, '(?m)^MEMORY_HARDENING[ \t]*=[ \t]*([01])[ \t]*\r?$') | ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique)
if ($hardening.Count -gt 1) { throw 'Conflicting MEMORY_HARDENING settings. Image unchanged.' }
if ($hardening.Count -eq 1) { $sourceLabels['io.github.mittar.tor.memory.hardening'] = $hardening[0] }
else { Write-Warning 'MEMORY_HARDENING was not recorded.' }

$variant = [string]$oldLabels.'io.github.mittar.build.variant'
if ($variant -cnotmatch '\.gen$') {
    $linkFlags = @([regex]::Matches($torBuild, '(?m)^LDFLAGS(?: \(configure/probe baseline\))?:[ \t]*\r?\n([^\r\n]+)') | ForEach-Object { $_.Groups[1].Value.Trim() } | Select-Object -Unique)
    if ($linkFlags.Count -gt 1) { throw 'Conflicting Tor linker flag reports. Image unchanged.' }
    if ($linkFlags.Count -eq 1 -and $linkFlags[0] -cmatch '(?:^|\s)-flto(?:=\S+)?(?:\s|$)') {
        $on = $linkFlags[0] -cmatch '(?:^|\s)-fipa-reorder-for-locality(?:\s|$)'
        $off = $linkFlags[0] -cmatch '(?:^|\s)-fno-ipa-reorder-for-locality(?:\s|$)'
        if ($on -and $off) { throw 'Conflicting Tor locality flags. Image unchanged.' }
        $sourceLabels['io.github.mittar.tor.locality'] = if ($on) { '1' } else { '0' }
        $cutoffFlags = @([regex]::Matches($linkFlags[0], '(?:^|\s)--param=lto-partition-locality-size-cutoff(?:=\S*)?(?=\s|$)') | ForEach-Object { $_.Value.Trim() })
        $cutoffValues = @($cutoffFlags | ForEach-Object {
            $cutoffMatch = [regex]::Match($_, '^--param=lto-partition-locality-size-cutoff=([1-9][0-9]{0,4})$')
            if (-not $cutoffMatch.Success -or [int]$cutoffMatch.Groups[1].Value -gt 65536) { throw 'Invalid LOCALITY_SIZE_CUTOFF setting. Image unchanged.' }
            $cutoffMatch.Groups[1].Value
        } | Select-Object -Unique)
        if ($cutoffValues.Count -gt 1) { throw 'Conflicting LOCALITY_SIZE_CUTOFF settings. Image unchanged.' }
        $cloningFlags = @([regex]::Matches($linkFlags[0], '(?:^|\s)--param=lto-partition-locality-cloning(?:=\S*)?(?=\s|$)') | ForEach-Object { $_.Value.Trim() })
        $cloningValues = @($cloningFlags | ForEach-Object {
            $cloningMatch = [regex]::Match($_, '^--param=lto-partition-locality-cloning=(no|non_interposable|maximal)$')
            if (-not $cloningMatch.Success) { throw 'Invalid locality cloning setting. Image unchanged.' }
            $cloningMatch.Groups[1].Value
        } | Select-Object -Unique)
        if ($cloningValues.Count -gt 1) { throw 'Conflicting locality cloning settings. Image unchanged.' }
        if (-not $on -and ($cutoffValues.Count -gt 0 -or $cloningValues.Count -gt 0)) {
            throw 'Locality parameters recorded without LOCALITY. Image unchanged.'
        }
        if ($cloningValues.Count -eq 1) {
            $sourceLabels['io.github.mittar.tor.locality.cloning'] = $cloningValues[0]
        }
        if ($cloningValues.Count -eq 1 -and $cloningValues[0] -ceq 'no') {
            # Dockerfile cutoff 0 is represented by cloning=no and GCC cutoff 1.
            if ($cutoffValues.Count -ne 1 -or $cutoffValues[0] -cne '1') {
                throw 'Expected GCC locality size cutoff 1 with cloning=no. Image unchanged.'
            }
            $sourceLabels['io.github.mittar.tor.locality.size.cutoff'] = '0'
        }
        elseif ($cutoffValues.Count -eq 1) {
            $sourceLabels['io.github.mittar.tor.locality.size.cutoff'] = $cutoffValues[0]
        }
        elseif ($on) { Write-Warning 'LOCALITY_SIZE_CUTOFF was not recorded.' }
    }
    else { Write-Warning 'LOCALITY was not recorded.' }

    $growthReports = @([regex]::Matches($torBuild, '(?m)^Final Tor growth limits:[ \t]*([^\r\n]*)\r?$') | ForEach-Object { $_.Groups[1].Value })
    $growthValues = @($growthReports | ForEach-Object {
        $growthMatch = [regex]::Match($_, '^--param=inline-unit-growth=([0-9]+)[ \t]+--param=ipa-cp-unit-growth=([0-9]+)[ \t]*$')
        if (-not $growthMatch.Success) { throw 'Invalid Tor growth limit report. Image unchanged.' }
        [PSCustomObject]@{ Inline = $growthMatch.Groups[1].Value; IpaCp = $growthMatch.Groups[2].Value }
    })
    $inlineGrowth = @($growthValues | ForEach-Object { $_.Inline } | Select-Object -Unique)
    $ipaCpGrowth = @($growthValues | ForEach-Object { $_.IpaCp } | Select-Object -Unique)
    if ($inlineGrowth.Count -gt 1) { throw 'Conflicting INLINE_UNIT_GROWTH settings. Image unchanged.' }
    if ($ipaCpGrowth.Count -gt 1) { throw 'Conflicting IPA_CP_UNIT_GROWTH settings. Image unchanged.' }
    if ($inlineGrowth.Count -eq 1) { $sourceLabels['io.github.mittar.tor.inline.unit.growth'] = $inlineGrowth[0] }
    else { Write-Warning 'INLINE_UNIT_GROWTH was not recorded.' }
    if ($ipaCpGrowth.Count -eq 1) { $sourceLabels['io.github.mittar.tor.ipa.cp.unit.growth'] = $ipaCpGrowth[0] }
    else { Write-Warning 'IPA_CP_UNIT_GROWTH was not recorded.' }
}


# Preserve an existing creation label on repeat runs. Otherwise use the original
# image's configuration timestamp, not the time at which this script runs.
$created = [string]$oldLabels.'org.opencontainers.image.created'
if (-not $created) {
    $created = docker image inspect --format '{{.Created}}' $originalId
    if ($LASTEXITCODE -ne 0 -or -not $created) { throw "Cannot inspect creation time: $Image" }
}
if ($created -cnotmatch '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})$') {
    throw 'Image creation timestamp is not RFC 3339. Image unchanged.'
}

$labels = [ordered]@{
    'io.github.mittar.gcc.version'         = $gcc.Groups[2].Value
    'io.github.mittar.gcc.package.version' = $gcc.Groups[1].Value
    'io.github.mittar.tor.version'         = $tor.Groups[1].Value
    'io.github.mittar.openssl.version'     = $ssl.Groups[1].Value
    'io.github.mittar.libevent.version'   = $libeventVersion
    'io.github.mittar.glibc.version'      = $glibcVersion
    'io.github.mittar.zlib.version'       = $zlibVersion
    'io.github.mittar.zlib-ng.version'    = $zlibNgVersion
    'io.github.mittar.xz.version'         = $xzVersion
    'io.github.mittar.zstd.version'       = $zstdVersion
    'io.github.mittar.gperftools.version' = $gperftoolsVersion
    'io.github.mittar.webtunnel.version'  = $webtunnelVersion
    'io.github.mittar.go.version'         = $goVersion
    'io.github.mittar.tor.ref'             = $refs[0]
    'io.github.mittar.tor.commit'          = $commits[0]
    'org.opencontainers.image.version'    = $tor.Groups[1].Value
    'org.opencontainers.image.created'    = $created
}
foreach ($key in $sourceLabels.Keys) { $labels[$key] = $sourceLabels[$key] }


# Preserve existing labels except the extra metadata added by the previous script.
$wanted = [ordered]@{}
foreach ($property in $oldLabels.PSObject.Properties) {
    if ($property.Name -cin @('io.github.mittar.tor.locality.size.cutoff', 'io.github.mittar.tor.locality.cloning') -and -not $labels.Contains($property.Name)) { continue }
    if ($property.Name -match '^io\.github\.mittar\.(?:build\.arg\.|tests\.|tor\.(?:cflags|ldflags|build\.jobs\.effective)$|build\.logs\.sha256$|libgcc\.|[a-z0-9-]+\.source\.ref$)') { continue }
    $wanted[$property.Name] = [string]$property.Value
}
foreach ($key in $labels.Keys) { $wanted[$key] = [string]$labels[$key] }
$removeLabels = @($oldLabels.PSObject.Properties | Where-Object { -not $wanted.Contains($_.Name) })
$changed = $removeLabels.Count -gt 0
foreach ($key in $wanted.Keys) {
    $prop = $oldLabels.PSObject.Properties[$key]
    if ($null -eq $prop -or $prop.Value -cne $wanted[$key]) { $changed = $true }
}
if (-not $changed) { Write-Host "OK: $Image labels already up to date."; return }

# Snapshot the runtime configuration and all filesystem layers before changing a tag.
function Get-ImageRuntime([string]$Id) {
    $json = docker image inspect --format '{{json .Config}}' $Id
    if ($LASTEXITCODE -ne 0) { throw "Cannot inspect runtime config: $Id" }
    $config = $json | ConvertFrom-Json
    $config.PSObject.Properties.Remove('Labels')
    return ($config | ConvertTo-Json -Depth 100 -Compress)
}
$before = docker image inspect --format '{{json .RootFS.Layers}}' $originalId
if ($LASTEXITCODE -ne 0) { throw "Cannot inspect layers: $Image" }
$runtime = Get-ImageRuntime $originalId
$identity = docker image inspect --format '{{.Os}}/{{.Architecture}}/{{.Created}}' $originalId
if ($LASTEXITCODE -ne 0) { throw "Cannot inspect image identity: $Image" }

$stagingId = [Guid]::NewGuid().ToString('N')
$sourceTag = "webtunnel-label-staging:${stagingId}-source"
$candidateTag = "webtunnel-label-staging:${stagingId}-result"
$tempDir = $null
$utf8 = New-Object System.Text.UTF8Encoding($false)

# Dockerfile LABEL cannot remove inherited keys. In that case rewrite only the
# image config in a temporary Docker save archive, without rebuilding layers.
# Retain the OCI manifest/layer descriptors when present (Docker Desktop).
function Write-JsonFile([string]$Path, $Value) {
    [IO.File]::WriteAllText($Path, (ConvertTo-Json -InputObject $Value -Depth 100 -Compress), $utf8)
}
function Get-ArchivePath([string]$Root, [string]$Name) {
    if (-not $Name -or $Name -match '(^/|\\|:|(?:^|/)\.\.(?:/|$))') { throw 'Invalid image archive path.' }
    return (Join-Path $Root $Name)
}
function New-ConfigArchive {
    $root = Join-Path $tempDir 'image'
    New-Item -ItemType Directory -Path $root | Out-Null
    $archive = Join-Path $tempDir 'original.tar'
    docker image save -o $archive $sourceTag
    if ($LASTEXITCODE -ne 0) { throw 'Cannot save local image.' }
    tar.exe -xf $archive -C $root
    if ($LASTEXITCODE -ne 0) { throw 'Cannot unpack local image.' }
    Remove-Item -LiteralPath $archive -Force

    $manifestPath = Join-Path $root 'manifest.json'
    # Windows PowerShell 5.1 returns a JSON array as a single pipeline object.
    # Assign it first, then normalize it to a flat array in both PS 5.1 and 7.
    $parsedManifest = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($manifestPath))
    $entries = @($parsedManifest)
    if ($entries.Count -ne 1) { throw 'Expected a single-platform image archive.' }
    $entry = $entries[0]
    if ($null -eq $entry -or $entry -is [array] -or $null -eq $entry.PSObject.Properties['Config'] -or $null -eq $entry.PSObject.Properties['RepoTags'] -or $null -eq $entry.PSObject.Properties['Layers']) {
        throw 'Invalid Docker save manifest entry. Image unchanged.'
    }
    $oldConfigPath = Get-ArchivePath $root $entry.Config
    $oldDigest = (Get-FileHash -LiteralPath $oldConfigPath -Algorithm SHA256).Hash.ToLowerInvariant()
    # Modern Docker may identify an image by manifest/index digest instead of config ID.
    if ($entry.Config -match '(?:^|/)([0-9a-f]{64})(?:\.json)?$' -and $Matches[1] -cne $oldDigest) {
        throw 'Saved config digest mismatch.'
    }
    $raw = [IO.File]::ReadAllText($oldConfigPath)
    # Replace just the flat JSON labels object; preserve all other config bytes,
    # including the nanosecond creation timestamp.
    $labelPattern = '"Labels"\s*:\s*\{\s*(?:"(?:[^"\\]|\\.)*"\s*:\s*"(?:[^"\\]|\\.)*"\s*(?:,\s*|(?=\})))*\}'
    $labelMatches = [regex]::Matches($raw, $labelPattern)
    if ($labelMatches.Count -ne 1) { throw 'Cannot locate unique labels object in image config.' }
    $match = $labelMatches[0]
    $replacement = '"Labels":' + (ConvertTo-Json -InputObject $wanted -Depth 10 -Compress)
    $raw = $raw.Substring(0, $match.Index) + $replacement + $raw.Substring($match.Index + $match.Length)
    # Remove obsolete metadata-only history entries from the previous labeling script.
    # Never remove a filesystem-layer entry or an original multi-label declaration.
    $historyPattern = '"history"\s*:\s*\[\s*(?<items>(?:\{(?:"(?:[^"\\]|\\.)*"|[^"{}])*\}\s*,?\s*)*)\]'
    $historyMatches = [regex]::Matches($raw, $historyPattern)
    if ($historyMatches.Count -eq 1) {
        $historyMatch = $historyMatches[0]
        $kept = @(
            foreach ($item in [regex]::Matches($historyMatch.Groups['items'].Value, '\{(?:"(?:[^"\\]|\\.)*"|[^"{}])*\}')) {
                $record = $item.Value | ConvertFrom-Json
                if ($record.empty_layer -eq $true -and $record.created_by -cmatch '^LABEL ([^=\s]+)=') {
                    $historyKey = $Matches[1]
                    if ($historyKey -in @($removeLabels | ForEach-Object { $_.Name })) { continue }
                }
                $item.Value
            }
        )
        $historyText = '"history":[' + ($kept -join ',') + ']'
        $raw = $raw.Substring(0, $historyMatch.Index) + $historyText + $raw.Substring($historyMatch.Index + $historyMatch.Length)
    }
    # Verify the edited JSON before writing it.
    $check = Convert-ImageJson $raw
    foreach ($key in $wanted.Keys) {
        if ($check.config.Labels.$key -cne $wanted[$key]) { throw "Config label verification failed: $key" }
    }
    if (@($check.config.Labels.PSObject.Properties).Count -ne $wanted.Count) { throw 'Unexpected config labels.' }
    $newConfigTmp = Join-Path $root 'config.new'
    [IO.File]::WriteAllText($newConfigTmp, $raw, $utf8)
    $newDigest = (Get-FileHash -LiteralPath $newConfigTmp -Algorithm SHA256).Hash.ToLowerInvariant()
    $newConfigName = if ($entry.Config -match '^blobs/sha256/') { "blobs/sha256/$newDigest" } else { "$newDigest.json" }
    $newConfigPath = Get-ArchivePath $root $newConfigName
    Move-Item -LiteralPath $newConfigTmp -Destination $newConfigPath -Force
    $entry.Config = $newConfigName
    $entry.RepoTags = @($candidateTag)
    Write-JsonFile $manifestPath @($entry)

    $files = @('manifest.json', $newConfigName) + @($entry.Layers)
    $indexPath = Join-Path $root 'index.json'
    $layoutPath = Join-Path $root 'oci-layout'
    if ((Test-Path -LiteralPath $indexPath) -and (Test-Path -LiteralPath $layoutPath)) {
        # Find the one actual OCI manifest referencing the original image config.
        $index = Get-Content -LiteralPath $indexPath -Raw | ConvertFrom-Json
        $pending = @($index.manifests)
        $found = @()
        while ($pending.Count -gt 0) {
            $desc = $pending[0]
            $pending = @($pending | Select-Object -Skip 1)
            if ($desc.digest -cnotmatch '^sha256:[0-9a-f]{64}$') { throw 'Invalid OCI descriptor.' }
            $blob = Get-ArchivePath $root ('blobs/sha256/' + $desc.digest.Substring(7))
            $obj = Get-Content -LiteralPath $blob -Raw | ConvertFrom-Json
            if ($obj.PSObject.Properties['manifests']) { $pending += @($obj.manifests); continue }
            if ($obj.config.digest -ceq "sha256:$oldDigest") { $found += @{ Descriptor=$desc; Manifest=$obj } }
        }
        if ($found.Count -ne 1) { throw 'Cannot identify unique OCI image manifest.' }
        $desc = $found[0].Descriptor
        $obj = $found[0].Manifest
        $obj.config.digest = "sha256:$newDigest"
        $obj.config.size = (Get-Item -LiteralPath $newConfigPath).Length
        $newManifestTmp = Join-Path $root 'manifest.new'
        Write-JsonFile $newManifestTmp $obj
        $manifestDigest = (Get-FileHash -LiteralPath $newManifestTmp -Algorithm SHA256).Hash.ToLowerInvariant()
        $manifestName = "blobs/sha256/$manifestDigest"
        $manifestBlob = Get-ArchivePath $root $manifestName
        Move-Item -LiteralPath $newManifestTmp -Destination $manifestBlob -Force
        $desc.digest = "sha256:$manifestDigest"
        $desc.size = (Get-Item -LiteralPath $manifestBlob).Length
        # Docker's OCI importer uses the image-name annotation; the standard
        # ref-name annotation is supplied too. Do not retain the old source tag.
        $desc | Add-Member -NotePropertyName annotations -NotePropertyValue ([ordered]@{
            'io.containerd.image.name' = "docker.io/library/$candidateTag"
            'org.opencontainers.image.ref.name' = $candidateTag
        }) -Force
        $index.manifests = @($desc)
        Write-JsonFile $indexPath $index
        $files += @('index.json', 'oci-layout', $manifestName)
        foreach ($layer in $obj.layers) {
            if ($layer.digest -cnotmatch '^sha256:[0-9a-f]{64}$') { throw 'Invalid OCI layer digest.' }
            $files += ('blobs/sha256/' + $layer.digest.Substring(7))
        }
    }
    $files = @($files | Select-Object -Unique)
    foreach ($file in $files) {
        if (-not (Test-Path -LiteralPath (Get-ArchivePath $root $file) -PathType Leaf)) { throw "Missing archive file: $file" }
    }
    $output = Join-Path $tempDir 'labels.tar'
    tar.exe -cf $output -C $root @files
    if ($LASTEXITCODE -ne 0) { throw 'Cannot pack updated image.' }
    docker image load -i $output | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Cannot load updated image.' }
    # The temporary tag is specified in both Docker and OCI archive metadata.
    # Its layers, labels and runtime configuration are checked below.
}

try {
    docker image tag $originalId $sourceTag
    if ($LASTEXITCODE -ne 0) { throw 'Cannot create staging source tag.' }
    if ($removeLabels.Count -gt 0) {
        $tempDir = Join-Path ([IO.Path]::GetTempPath()) ('webtunnel-labels-' + $stagingId)
        New-Item -ItemType Directory -Path $tempDir | Out-Null
        New-ConfigArchive
    } else {
        $dockerfile = @("FROM $sourceTag") + @(
            foreach ($key in $labels.Keys) {
                $value = [string]$labels[$key]
                if ($value -match '[\r\n\x00]') { throw "Invalid label: $key" }
                'LABEL {0}="{1}"' -f $key, $value.Replace('\', '\\').Replace('"', '\"').Replace('$', '\$')
            }
        )
        ($dockerfile -join "`n") | docker buildx build --load --pull=false --provenance=false --quiet -t $candidateTag - | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Metadata build failed.' }
    }
    $candidateId = docker image inspect --format '{{.Id}}' $candidateTag
    if ($LASTEXITCODE -ne 0 -or -not $candidateId) { throw 'Cannot inspect updated image.' }
    $after = docker image inspect --format '{{json .RootFS.Layers}}' $candidateId
    if ($LASTEXITCODE -ne 0 -or $before -cne $after) { throw 'RootFS verification failed.' }
    if ((Get-ImageRuntime $candidateId) -cne $runtime) { throw 'Runtime configuration changed.' }
    $newIdentity = docker image inspect --format '{{.Os}}/{{.Architecture}}/{{.Created}}' $candidateId
    if ($LASTEXITCODE -ne 0 -or $newIdentity -cne $identity) { throw 'Image identity or creation time changed.' }
    $actualJson = docker image inspect --format '{{json .Config.Labels}}' $candidateId
    if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect updated labels.' }
    $actual = Convert-ImageJson $actualJson
    if (@($actual.PSObject.Properties).Count -ne $wanted.Count) { throw 'Unexpected label count.' }
    foreach ($key in $wanted.Keys) {
        $prop = $actual.PSObject.Properties[$key]
        if ($null -eq $prop -or $prop.Value -cne $wanted[$key]) { throw "Label verification failed: $key" }
    }
    $currentId = docker image inspect --format '{{.Id}}' $Image
    if ($LASTEXITCODE -ne 0 -or $currentId -cne $originalId) { throw 'Original image tag changed during update.' }
    docker image tag $candidateId $Image
    if ($LASTEXITCODE -ne 0) { throw 'Cannot update image tag.' }
    $finalId = docker image inspect --format '{{.Id}}' $Image
    if ($LASTEXITCODE -ne 0 -or $finalId -cne $candidateId) { throw 'Final tag verification failed.' }
} finally {
    # Remove only our staging tags, never the source image tag.
    foreach ($tag in @($candidateTag, $sourceTag)) {
        try { docker image rm $tag 2>$null | Out-Null } catch { }
    }
    if ($tempDir -and (Test-Path -LiteralPath $tempDir)) { Remove-Item -LiteralPath $tempDir -Recurse -Force }
}
Write-Host "OK: $Image labels updated; RootFS unchanged."
