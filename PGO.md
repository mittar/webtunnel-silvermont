# Profile-guided optimization (PGO) workflow

This guide describes the collection, inspection, optional merging and normalization of GCC and Go profiles, followed by analytical and production builds. See [BUILD.md](BUILD.md) for release commands.

## 1. Build instrumented gen images

Run from the repository root in PowerShell. Keep separate profile directories for each channel. Add `--pull --no-cache` when a completely fresh toolchain and source build is intended; keep the exact generation toolchain and source metadata with the collected profiles.

All gen and profile-use builds support optional `--build-arg IMAGE_MINIMAL=1` (default `0`). Export logs using the host-side commands below; profile collection and inspection use the persistent mount as before.

`TOR_BUILD_JOBS=16` is the default for Tor compilation; override it with `--build-arg TOR_BUILD_JOBS=8` if needed. `LOCALITY`, `LOCALITY_SIZE_CUTOFF`, `INLINE_UNIT_GROWTH` and `IPA_CP_UNIT_GROWTH` are not available in gen.

Tor memory hardening is enabled by default (`MEMORY_HARDENING=1`). To disable it, use `--build-arg MEMORY_HARDENING=0` in both gen and profile-use builds. Changing the setting can invalidate existing PGO profiles; collect fresh matching profiles.

All variants additionally use experimental selective glibc PGO for network, time, string, sorting and math PIC objects in `libc.so.6` and `libm.so.6`. The loader, allocator and core GCOV dependencies remain uninstrumented; glibc is not part of Tor's final LTO link. No additional build argument or runtime mount is required. All variants select 48 instrumentable objects in the current configurations, retaining zero-count profiles for cold paths. The expanded scope requires matching per-channel profiles; profile-use builds reject missing required glibc profiles.

Beta uses pinned maintenance-branch sources, while Silvermont uses pinned stable sources. All variants use upstream zlib-ng runtime CPU dispatch. PGO optimizes measured paths; it does not guarantee removal of unused SIMD implementations.

### Alpha gen

```powershell
docker buildx build `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg "BUILD_REVISION=$(git rev-parse HEAD)" `
  --build-arg PGO_GCOV_NOTES=1 `
  -t alpha:gen `
  -f Dockerfile.alpha.gen .
docker run --rm --entrypoint /usr/bin/tor alpha:gen --version
docker save alpha:gen -o alpha_gen.tar
$id = docker create alpha:gen
if ($LASTEXITCODE -ne 0) { throw "Container creation failed" }
try {
    docker cp "${id}:/build-logs/pgo-build-logs.zip" ./alpha-gen-build-logs.zip
    if ($LASTEXITCODE -ne 0) { throw "Log export failed" }
} finally {
    docker rm -v $id
}
```

### Beta gen

```powershell
docker buildx build `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg "BUILD_REVISION=$(git rev-parse HEAD)" `
  --build-arg PGO_GCOV_NOTES=1 `
  -t beta:gen `
  -f Dockerfile.beta.gen .
docker run --rm --entrypoint /usr/bin/tor beta:gen --version
docker save beta:gen -o beta_gen.tar
$id = docker create beta:gen
if ($LASTEXITCODE -ne 0) { throw "Container creation failed" }
try {
    docker cp "${id}:/build-logs/pgo-build-logs.zip" ./beta-gen-build-logs.zip
    if ($LASTEXITCODE -ne 0) { throw "Log export failed" }
} finally {
    docker rm -v $id
}
```

### Silvermont gen

```powershell
docker buildx build `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg "BUILD_REVISION=$(git rev-parse HEAD)" `
  --build-arg PGO_GCOV_NOTES=1 `
  -t silvermont:gen `
  -f Dockerfile.silvermont.gen .
docker run --rm --entrypoint /usr/bin/tor silvermont:gen --version
docker save silvermont:gen -o silvermont_gen.tar
$id = docker create silvermont:gen
if ($LASTEXITCODE -ne 0) { throw "Container creation failed" }
try {
    docker cp "${id}:/build-logs/pgo-build-logs.zip" ./silvermont-gen-build-logs.zip
    if ($LASTEXITCODE -ne 0) { throw "Log export failed" }
} finally {
    docker rm -v $id
}
```

Deploy the gen image in the intended environment with a writable persistent mount backing `/var/lib/tor/pgo` (or its parent). gen uses `GCOV_PREFIX=/var/lib/tor/pgo`. The deployment configuration is site-specific and not included here.

## 2. Inspect GCC profiles during collection

Run the following on the Docker host. Set the container name and resolve the host-side PGO directory from its mounts; repeat for each channel. If the persistent mount is on a parent directory, include the appropriate relative `pgo` suffix.

```sh
container=alpha
docker inspect --format '{{range .Mounts}}{{println .Source .Destination}}{{end}}' "$container"
pgo_dir=/absolute/path/to/alpha/pgo

for name in build-tor build-openssl build-libevent build-tcmalloc build-zlib build-xz build-zstd build-glibc; do
    printf '%-20s ' "$name"
    find "$pgo_dir/$name" -type f -name '*.gcda' 2>/dev/null | wc -l
done

find "$pgo_dir" -type f -name '*.gcda' | wc -l
du -sh "$pgo_dir"
find "$pgo_dir" -type f -name '*.gcda' | head

# Oldest 50 files (GNU-compatible stat)
find "$pgo_dir" -type f -name '*.gcda' \
    -exec stat -c '%Y %y %s %n' {} \; \
    | sort -n | head -n 50 | cut -d' ' -f2-

docker exec "$container" grep '^GCC_VERSION=' /usr/local/share/tor-pgo/tor-generation.env
```

The recorded GCC version uses `-dumpfullversion -dumpversion`, which may omit distribution package revisions. Retain the gen build logs for the complete toolchain information. File counts and ages are useful diagnostics but do not alone prove profile coverage or compatibility.

### Start a fresh collection

Stop the gen container gracefully first and back up the existing profile directory. Do not delete live profiles while the instrumented process can still write them. After confirming the backup and the correct mount path, clear only the old GCC counter files and restart.

```sh
# Set container, pgo_dir and backup_dir to verified locations first.
# backup_dir must be outside pgo_dir and must not exist yet.
docker stop "$container"
cp -a "$pgo_dir" "$backup_dir"
# Proceed only after checking that the backup is complete.
find "$pgo_dir" -type f -name '*.gcda' -print
# Explicit destructive step, only after verification:
# find "$pgo_dir" -type f -name '*.gcda' -delete
docker start "$container"
```

## 3. Collect Go CPU profiles

| Channel | gen pprof port |
|---|---:|
| Alpha | 6045 |
| Beta | 6035 |
| Silvermont | 6055 |

The gen servers listen on all interfaces inside their containers. Keep these diagnostic ports private: bind any published port to loopback or use equivalent restricted access. The commands below assume the endpoints are accessible on the Docker host at the listed loopback ports.

```sh
curl -fsS http://127.0.0.1:6045/debug/pprof/
curl -fsS http://127.0.0.1:6035/debug/pprof/
curl -fsS http://127.0.0.1:6055/debug/pprof/

# Choose separate existing output directories for each channel.
curl -fS -o "$alpha_profile_dir/webtunnel-$(date +%Y%m%d-%H%M).pprof" \
    'http://127.0.0.1:6045/debug/pprof/profile?seconds=1800'
curl -fS -o "$beta_profile_dir/webtunnel-$(date +%Y%m%d-%H%M).pprof" \
    'http://127.0.0.1:6035/debug/pprof/profile?seconds=1800'
curl -fS -o "$silvermont_profile_dir/webtunnel-$(date +%Y%m%d-%H%M).pprof" \
    'http://127.0.0.1:6055/debug/pprof/profile?seconds=1800'
```

These commands collect 30-minute CPU profiles under the running workload. Preserve representative samples separately for all three variants.

## 4. Stop collection and export GCC profiles

A graceful shutdown allows instrumented processes to flush their remaining GCDA counters. A forced kill may lose pending data. Copy the complete directory only after shutdown, preserving its structure. Use a new destination rather than merging files into an existing export.

```sh
# Set container, pgo_dir and export_dir for the chosen channel.
# export_dir must be outside pgo_dir and must not exist yet.
docker stop "$container"
cp -a "$pgo_dir" "$export_dir"
# Check copy success before treating the export as valid.
docker start "$container"
```

Transfer the exported directory into `alpha/pgo/`, `beta/pgo/` or `silvermont/pgo/` in the repository. Keep each variant's data separate. Also transfer the matching Go samples into the corresponding variant's `pgo/` directory.

## 5. Extract gen GCNO notes

With `PGO_GCOV_NOTES=1`, gen exports component archives inside `pgo-build-logs.zip`: Tor, OpenSSL, Libevent, TCMalloc, zlib-ng, XZ and Zstd, plus `glibc-gcno.tar.gz` in all current variants. All record `build-glibc/` GCDA in the same persistent PGO directory; files may not be written until graceful process exit. The glibc GCDA/GCNO count may change with source revisions. Use the notes from the matching gen build; mismatched GCNO and GCDA files are not valid analysis inputs.

```powershell
foreach ($channel in @('alpha', 'beta', 'silvermont')) {
    $dir = ".\${channel}-gcov"
    Expand-Archive -LiteralPath ".\${channel}-gen-build-logs.zip" -DestinationPath $dir -Force
    $components = @('tor','openssl','libevent','tcmalloc','zlib','xz','zstd','glibc')
    foreach ($component in $components) {
        $archive = Join-Path $dir "$component-gcno.tar.gz"
        if (!(Test-Path -LiteralPath $archive)) { throw "Missing $archive" }
        tar -xzf $archive -C $dir
        if ($LASTEXITCODE -ne 0) { throw "Extraction failed: $archive" }
    }
    (Get-ChildItem $dir -Recurse -Filter *.gcno -File).Count
}
```

If the channels are maintained in separate contexts, execute the corresponding iteration only. For older Alpha or Beta logs without glibc PGO, use the original seven-component list. Use clean extraction directories when comparing builds.

## 6. Merge Go pprof samples on Windows

Run separately from the `alpha/`, `beta/` or `silvermont/` directory. Replace the example image tag with the Go version used for that gen build; using `golang:latest` is possible but less reproducible. Make sure the input glob includes only original samples, not previous merged profiles.

```powershell
$goImage = 'golang:latest'
docker run --rm --pull=always -v "${PWD}\pgo:/work" -w /work $goImage sh -c 'go tool pprof -proto webtunnel-*.pprof > webtunnel_merged.pprof && go tool pprof -text webtunnel_merged.pprof > webtunnel_report.txt'
if ($LASTEXITCODE -ne 0) { throw 'Go profile merge failed' }
Copy-Item .\pgo\webtunnel_merged.pprof .\webtunnel_merged.pprof -Force
```

Alpha and Beta test Dockerfiles and the Silvermont stable Dockerfile read `alpha/webtunnel_merged.pprof`, `beta/webtunnel_merged.pprof` and `silvermont/webtunnel_merged.pprof`, respectively, from the repository-root build context.

## 7. Optional GCC profile merge and normalization

Use the published [PGO helper scripts](scripts/README.md) with compatible GCC 16.2 profiles. Stop collection before processing profiles and preserve original exports.

Use [mergepgo.py](scripts/mergepgo.py) for weighted merging on Windows or Linux, including Synology DSM. Both `--source` and `--target` are required and refer to distinct instance directories containing `pgo/`. Alpha, Beta, Silvermont and custom instance names are supported.

Windows (from `scripts/`):

```powershell
py mergepgo.py --source beta --target alpha --ratio 1:1
py mergepgo.py --source alpha --target beta --ratio 1:3
```

Linux / Synology (from `scripts/`):

```sh
python3 mergepgo.py --source beta --target alpha --ratio 1:1
python3 mergepgo.py --source alpha --target beta --ratio 1:3
```

The default workspace is the current working directory, or its parent when named `scripts` (case-insensitive), without requiring Git metadata or Dockerfiles. Use `--workdir` to override it; relative paths resolve against the current directory. For example, from the repository root on Windows:

```powershell
py -3 scripts/mergepgo.py --source alpha-old --target alpha --ratio 1:4
py -3 scripts/mergepgo.py --source beta --target silvermont --ratio 1:2
```

On Linux, use `python3` instead of `py -3`.

The ratio is source:target (default `1:1`). A ratio of `1:3` gives the source 25% and target 75% of the weighted per-run mean for compatible counters. Unmatched functions retain normalized target data. Output uses `runs=1` and is written under `PGO-Merged/<target>` (lowercase instance name). Both inputs remain unchanged. Validate the output before using it in a build.

Merge original, independent profiles. Standalone normalization before merging is unnecessary and may introduce additional rounding. Merging an older snapshot with a newer cumulative snapshot that already includes it overweights the older training data. Use the newer snapshot alone unless that weighting is intentional.

For standalone Linux normalization, use [normpgo.py](scripts/normpgo.py). From the repository root:

```sh
python3 scripts/normpgo.py --instance alpha --test
python3 scripts/normpgo.py --instance alpha
python3 scripts/normpgo.py --instance alpha --allow-zero-arcs
```

The first command is a dry run; the other two modify profiles and create a backup beside the script. Files already at `runs=1` are skipped. Exactly one of `--instance alpha|beta|silvermont` and `--targetdir` is required. With `--instance`, the workspace is the current working directory or its parent when named `scripts` (case-insensitive). Use `--targetdir /absolute/path/to/pgo` for other profile directories, including Docker volumes. Relative `--targetdir` paths resolve against the current directory. Recovery of wrapped 32-bit `sum_max` is a lower-bound estimate, not exact reconstruction (see [GCC bug 129517](https://gcc.gnu.org/bugzilla/show_bug.cgi?id=129517)). A wrapped summary does not by itself establish that the wider ARC counters overflowed. Normalization does not guarantee profile compatibility or improved performance.

Both scripts preserve positive ARC counts at a minimum of 1 by default. Optional `--allow-zero-arcs` permits positive ARC counts below 0.5 to round to zero; exactly 0.5 still rounds to 1. Rare execution paths may be lost. Other counter handling is unchanged.

The merge script requires the seven `build-*` modules in both inputs; `build-glibc/` is optional. The normalization script dynamically scans all existing `build-*` directories without requiring specific modules. Both ignore unrelated directories and ZIP archives. Unmatched target glibc profiles are normalized and retained; source-only profiles are not added. Both use a shared recovery scope for the known Tor stack and separate glibc libc and math scopes. Additional modules scanned only by the normalization script retain separate scopes.

## 8. Analytical build before production

Run the following build commands from the repository root. Use `PGO_OPT_RECORD=1` to collect optimization diagnostics. All current variants also export `glibc-opt-records.tar.gz` and its summary; `stats.py` automatically selects the eight-component analysis when selective glibc PGO is recorded in the test input. Older logs without glibc PGO retain seven-component analysis. `NO_MISMATCH=1` downgrades GCC coverage mismatch errors to warnings; it does not repair mismatched profiles. The following commands preserve the supplied analytical workflow, using the same local image tags as the production builds. A subsequent production build replaces the analytical image under that tag.

For an experimental locality comparison, repeat the profile-use build with `--build-arg LOCALITY=1` and keep the same profiles, sources and toolchain. The defaults are `LOCALITY=0`, `LOCALITY_SIZE_CUTOFF=16`, `INLINE_UNIT_GROWTH=24` and `IPA_CP_UNIT_GROWTH=6`. The cutoff applies only when locality is enabled. To isolate locality reordering without locality cloning, use `--build-arg LOCALITY=1 --build-arg LOCALITY_SIZE_CUTOFF=0` (GCC receives cloning=no and size cutoff=1). Compare against the default locality-off build and a locality-enabled build with a positive cutoff. Keep the growth limits unchanged when isolating locality effects. Locality may substantially increase compilation time and peak RAM usage; if necessary, reduce parallelism with `--build-arg TOR_BUILD_JOBS=8` or lower. Use fresh matching profiles for changed source pins or compiler settings and check profile compatibility in the build audit.

### Alpha

```powershell
docker buildx build `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg "BUILD_REVISION=$(git rev-parse HEAD)" `
  --build-arg NO_MISMATCH=1 `
  --build-arg PGO_OPT_RECORD=1 `
  -t alpha:test `
  -f Dockerfile.alpha.test .
docker run --rm --entrypoint /usr/bin/tor alpha:test --version
docker save alpha:test -o alpha_test.tar
$id = docker create alpha:test
if ($LASTEXITCODE -ne 0) { throw "Container creation failed" }
try {
    docker cp "${id}:/build-logs/pgo-build-logs.zip" ./alpha-test-build-logs.zip
    if ($LASTEXITCODE -ne 0) { throw "Log export failed" }
} finally {
    docker rm -v $id
}
Expand-Archive -LiteralPath .\alpha-test-build-logs.zip -DestinationPath .\alpha-test-analysis -Force
```

### Beta

```powershell
docker buildx build `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg "BUILD_REVISION=$(git rev-parse HEAD)" `
  --build-arg NO_MISMATCH=1 `
  --build-arg PGO_OPT_RECORD=1 `
  -t beta:test `
  -f Dockerfile.beta.test .
docker run --rm --entrypoint /usr/bin/tor beta:test --version
docker save beta:test -o beta_test.tar
$id = docker create beta:test
if ($LASTEXITCODE -ne 0) { throw "Container creation failed" }
try {
    docker cp "${id}:/build-logs/pgo-build-logs.zip" ./beta-test-build-logs.zip
    if ($LASTEXITCODE -ne 0) { throw "Log export failed" }
} finally {
    docker rm -v $id
}
Expand-Archive -LiteralPath .\beta-test-build-logs.zip -DestinationPath .\beta-test-analysis -Force
```

### Silvermont

```powershell
docker buildx build `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg "BUILD_REVISION=$(git rev-parse HEAD)" `
  --build-arg PGO_OPT_RECORD=1 `
  -t silvermont:stable `
  -f Dockerfile.silvermont.stable .
docker run --rm --entrypoint /usr/bin/tor silvermont:stable --version
docker save silvermont:stable -o silvermont_stable.tar
$id = docker create silvermont:stable
if ($LASTEXITCODE -ne 0) { throw "Container creation failed" }
try {
    docker cp "${id}:/build-logs/pgo-build-logs.zip" ./silvermont-stable-build-logs.zip
    if ($LASTEXITCODE -ne 0) { throw "Log export failed" }
} finally {
    docker rm -v $id
}
Expand-Archive -LiteralPath .\silvermont-stable-build-logs.zip -DestinationPath .\silvermont-stable-analysis -Force
```

### Review analysis results

Run `stats.py` from the workspace root or `scripts/`. The default workspace is the current working directory or its parent when named `scripts` (case-insensitive). An explicit `--root` overrides this selection; no Git metadata or Dockerfiles are required. Matching gen and test build logs may remain in the root or the corresponding `alpha/`, `beta/` or `silvermont/` directory. GCDA defaults to the matching variant's `pgo/` directory if it contains GCDA files, otherwise its public PGO ZIP. Use `--pgo` if the exact test input differs.

```powershell
# Set the analysis directory to the extracted log archive.
Get-ChildItem $analysisDir -Recurse -Filter gcov-summary.txt |
    Select-String -Pattern 'GCDA count|coverage-mismatch|missing-profile|not-found profile'

# Run from the repository root; select the matching variant:
py -3 scripts/stats.py alpha
py -3 scripts/stats.py beta
py -3 scripts/stats.py silvermont
# Explicit test and gen ZIPs; the variant is inferred from their names:
py -3 scripts/stats.py --test beta/beta-test-build-logs.zip --gen beta/beta-gen-build-logs.zip
# From scripts/:
py -3 stats.py beta
```

Without `--test`, `stats.py` selects `alpha-test-build-logs.zip`, `beta-test-build-logs.zip` or `silvermont-stable-build-logs.zip` (also accepts `silvermont-test-build-logs.zip`) in the working directory or matching variant subdirectory. If multiple variants are available, specify `alpha`, `beta`, `silvermont`, `--instance`, or infer the variant from a named `--test` or `--gen` ZIP. Do not combine an explicit variant with `--test`. Conflicting variant names in explicit inputs are rejected. Multiple matching test or gen ZIPs require explicit `--test` or `--gen`, respectively. test and gen inputs must be ZIP files; `--pgo` accepts a directory or ZIP. Missing automatic gen/GCDA inputs or gen notes skip GCOV analysis with a warning in the console and summary. Production test logs without optimizer records remain usable; unavailable diagnostics are reported separately. Preserve analytical build logs before rebuilding without the extended diagnostics (`PGO_OPT_RECORD=0` by default), as the production workflow uses the same archive names.

Check individual compiler logs and PGO statistics as well as the Tor completion marker `TOR PGO BUILD COMPLETED SUCCESSFULLY`. Review true coverage mismatches separately from source-location or diagnostic changes, and distinguish unused/test-only missing profiles from missing profiles in important runtime objects. A successful build alone is not proof of good PGO coverage. Inspect IPA, inlining, LTO and optimization-record output where available. Confirm that the analysis and intended release use the same compatible input profiles, source revisions and relevant compiler options.

gen builds with `PGO_GCOV_NOTES=1` and analytical builds with `PGO_OPT_RECORD=1` also capture a report-only compiler/linker audit. Use the matching gen ZIP (or gen image TAR) and profile-use ZIP. In the generated statistics archive, review `audit/summary.txt`, `audit/gen-test-pairing-coverage.csv`, `audit/gen-test-flag-differences.csv`, `audit/producer-coverage.csv`, `audit/gen-test-link-libraries.csv` and `audit/glibc-provenance.csv`. Original audit evidence is retained separately for both phases. Pairing compares selected flags; it is not proof of full command equivalence. Link-time glibc provenance and runtime resolution are reported separately. Extended reports include `audit/gen-test-extra-flag-differences.csv`, `audit/gen-test-unmatched-commands.csv`, `audit/source-revisions.csv`, `audit/compiler-object-counts.csv`, `audit/finding-object-counts.csv`, `audit/glibc-multiarch.csv`, `audit/glibc-multiarch-counts.csv`, `audit/zlib-configuration.csv`, `audit/gcc-link-provenance.csv` and `audit/gcc-unwinder-provenance.csv`. Captured-object counts deduplicate exact source/output identities; they are not a complete filesystem inventory. Test-only ISA is classified separately from multiarch production code. Explicit ISA flags alone cannot establish runtime dispatch safety, and matching revisions alone cannot establish profile compatibility. Older audits without the extended evidence remain supported. Keep raw logs, audit evidence and original profiles private.

## 9. Production release

After successful analysis, follow [BUILD.md](BUILD.md) for Alpha, Beta and Silvermont production builds. Production commands set `TOR_RUN_TESTS=1` and retain the default `PGO_OPT_RECORD=0`. Silvermont imports the full `silvermont/pgo/` profile tree and `silvermont/webtunnel_merged.pprof`; the current release workflow expects 1,183 GCC profile files and uses growth limits 24/6 with experimental locality disabled (`LOCALITY=0`, optional cutoff 16).

Preserve build logs, source and toolchain metadata, profile provenance and test results for later comparison. Keep original production profiles and host-specific deployment data private.

## 10. Public sanitized profiles

The repository provides [silvermont/silvermontPGO.zip](silvermont/silvermontPGO.zip), containing 1,183 sanitized and run-normalized GCC 16.2 GCDA files across eight modules and one merged Go CPU profile, intended for `Dockerfile.silvermont.stable`. Extract from the repository root (do not mix with older profiles):

```powershell
Expand-Archive -LiteralPath .\silvermont\silvermontPGO.zip -DestinationPath .
```

The resulting `silvermont/pgo/` directory and `silvermont/webtunnel_merged.pprof` are the inputs expected by the stable Dockerfile. The archive retains ARC execution counts, indirect-call profiles, function identifiers, checksums and normalized summary counters (`runs=1`). Other value profiles and first-execution ordering are cleared, and original ZIP timestamps are removed. Sanitization removes recorded runtime operand values from the cleared value profiles while preserving execution frequencies and indirect-call profiles for profile-guided optimization.

Check source and compiler compatibility before building; do not suppress genuine coverage mismatches. Alpha and Beta sanitized full PGO profiles are available in [alpha/alphaPGO.zip](alpha/alphaPGO.zip) and [beta/betaPGO.zip](beta/betaPGO.zip). Follow [BUILD.md](BUILD.md#required-local-inputs) for extraction. Keep original profiles private. On 2026-12-21, local profile-use builds of Alpha, Beta and Silvermont passed runtime/linkage validation with zero GCC coverage mismatches (1,187 / 1,183 / 1,183 GCDA files). Locality was disabled; cutoff 16 and full test suites were not exercised. Byte-for-byte identity of the local inputs with the public archives and runtime performance equivalence have not been established.

**PGO compatibility (2026-12-31):** Alpha and Beta dependency commits have changed; the public PGO archives have not been refreshed. Collect fresh matching profiles, or temporarily use `--build-arg NO_MISMATCH=1` for a profile-use build and review the mismatch diagnostics. This option does not repair incompatible profiles. Silvermont source pins are unchanged.

Target source revisions and toolchain metadata are documented alongside each archive: [Alpha](alpha/README.md), [Beta](beta/README.md) and [Silvermont](silvermont/README.md).

### Creating sanitized profile archives

Use [sanitizepgo.py](scripts/sanitizepgo.py) to create a sanitized copy of a ZIP archive containing GCC 16.2 GCDA and/or symbolized Go pprof profiles:

```powershell
py -3 scripts/sanitizepgo.py build-tor.zip build-tor-public.zip
```

The script processes `.gcda` and `.pprof` files regardless of their location in the archive. For GCDA, it preserves ARC execution counts, indirect-call profiles, function identifiers, checksums and existing summary counters. Other value profiles and first-execution ordering are cleared by default. For pprof, it preserves sample values, stack and symbol data while removing sample labels, build IDs, timestamps, duration, comments and documentation URLs.

Archive paths and entry order are preserved; other files are copied without sanitization. Review retained filenames, paths and other files before publication. The original archive remains unchanged. See [script documentation](scripts/README.md#sanitizepgopy) for options and limitations.
