# Build, validation and export

The commands below reproduce the supplied Windows PowerShell build workflow. Run them from the repository root with Docker and Buildx available. Each profile-use Dockerfile reads its own variant directory; keep the profile sets separate.

## Quick start — Silvermont from a fresh clone

The Silvermont variant can be built using the public full-PGO archive, including GCC library profiles and a merged Go CPU profile. No private production data are required.

### Prerequisites

- Git.
- Windows PowerShell.
- Docker with Linux containers and Buildx.
- Internet access to download base images, build dependencies and source code.

### 1. Clone the repository

```powershell
git clone https://github.com/mittar/webtunnel-silvermont.git
cd webtunnel-silvermont
git status
```

### 2. Verify the build environment

```powershell
git --version
docker --version
docker buildx version
docker info
docker buildx inspect --bootstrap
```

### 3. Prepare the public PGO profiles

```powershell
Expand-Archive -LiteralPath .\silvermont\silvermontPGO.zip -DestinationPath .

$profiles = Get-ChildItem .\silvermont\pgo -Filter *.gcda -Recurse -File
if (!(Test-Path -LiteralPath .\silvermont\webtunnel_merged.pprof -PathType Leaf)) { throw "Missing Go PGO profile" }
$profiles.Count
```

Expected profile count: `1183`.

### 4. Build and test the Silvermont image

Perform a full rebuild with Tor self-tests enabled and strict PGO compatibility checks:

```powershell
docker buildx build `
  --pull `
  --no-cache `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg "BUILD_REVISION=$(git rev-parse HEAD)" `
  --build-arg TOR_RUN_TESTS=1 `
  -t silvermont:stable `
  -f Dockerfile.silvermont.stable .
```

### 5. Verify the resulting image

```powershell
docker image inspect silvermont:stable
docker run --rm --entrypoint /usr/bin/tor silvermont:stable --version
(git rev-parse HEAD) -ceq (docker image inspect silvermont:stable | ConvertFrom-Json).Config.Labels.'org.opencontainers.image.revision'
```

### 6. Export and review build diagnostics

```powershell
$id = docker create silvermont:stable
if ($LASTEXITCODE -ne 0) { throw "Container creation failed" }
try {
    docker cp "${id}:/build-logs/pgo-build-logs.zip" ./silvermont-stable-build-logs.zip
    if ($LASTEXITCODE -ne 0) { throw "Log export failed" }
} finally {
    docker rm -v $id
}
```

Review the exported build logs for test results and PGO compatibility diagnostics. For extended optimization diagnostics, add `--build-arg PGO_OPT_RECORD=1` to the build command. This increases the size of the embedded build logs and the resulting image.

The resulting `silvermont:stable` image is available locally. Follow the [Silvermont](#silvermont) section for tagging and exporting the image.

## Required local inputs

| Dockerfile | Build context inputs |
|---|---|
| `Dockerfile.alpha.test` | `alpha/pgo/` (including `build-glibc/`), `alpha/webtunnel_merged.pprof` |
| `Dockerfile.beta.test` | `beta/pgo/` (including `build-glibc/`), `beta/webtunnel_merged.pprof` |
| `Dockerfile.silvermont.stable` | `silvermont/pgo/` (including `build-glibc/`), `silvermont/webtunnel_merged.pprof` |

Sanitized full PGO profiles are available in [alpha/alphaPGO.zip](alpha/alphaPGO.zip), [beta/betaPGO.zip](beta/betaPGO.zip) and [silvermont/silvermontPGO.zip](silvermont/silvermontPGO.zip). Supply profiles compatible with the source revisions and compiler configuration. The supplied Silvermont workflow expects 1,183 GCC profile files across all eight modules. The instrumented builds are defined by `Dockerfile.alpha.gen`, `Dockerfile.beta.gen` and `Dockerfile.silvermont.gen`. All variants require matching selective glibc profiles. Keep variant inputs separate; matching source revisions alone do not prove profile compatibility.

To prepare the public Silvermont profiles, extract the archive from the repository root:

```powershell
Expand-Archive -LiteralPath .\silvermont\silvermontPGO.zip -DestinationPath .
```

The resulting `silvermont/pgo/` directory and `silvermont/webtunnel_merged.pprof` are the inputs for the stable build.

For Alpha and Beta, extract the selected archive from the repository root:

```powershell
Expand-Archive -LiteralPath .\alpha\alphaPGO.zip -DestinationPath .
Expand-Archive -LiteralPath .\beta\betaPGO.zip -DestinationPath .
```

Keep the profile directories clean and do not mix existing profiles with a new set.

Run all build commands below from the repository root with context `.`. ZIP archives are excluded by `.dockerignore`; Docker uses the extracted profiles. Strict GCC coverage mismatch checks are enabled by default (`NO_MISMATCH=0`).

## Build options

- Full rebuild: use `--pull --no-cache`; cached rebuild: omit those two switches.
- `--load`: load the result into the local Docker image store. Tagging and saving do not publish an image.

All variants perform strict APT index updates and a full Debian
runtime package upgrade whenever the runtime build stage is rebuilt.
Use `--pull --no-cache` to ensure fresh base images and package updates.

Pass build arguments using `--build-arg NAME=value`.
Arguments that are not specified retain their Dockerfile defaults.

Add `--build-arg IMAGE_MINIMAL=1` to any gen, test or stable build to use the minimal runtime. The default is `0`. The log-export commands use `docker create` and `docker cp` on the host and work with both runtime modes without starting the temporary container.

### Test configuration

The global `TESTS` argument controls all available optional test suites.
Individual test arguments override the global setting.
Use `1` to enable a suite or `0` to disable it.

| Argument | Default | Description |
|---|---|---|
| `TESTS` | `0` | Global optional test switch |
| `OPENSSL_RUN_TESTS` | Inherits `TESTS` | OpenSSL validation |
| `GLIBC_RUN_TESTS` | Inherits `TESTS` | glibc test suite |
| `TCMALLOC_RUN_TESTS` | Inherits `TESTS` | gperftools test suite |
| `LIBEVENT_RUN_TESTS` | Inherits `TESTS` | Libevent test suite |
| `ZLIB_RUN_TESTS` | Inherits `TESTS` | zlib-ng test suite |
| `XZ_RUN_TESTS` | Inherits `TESTS` | XZ/liblzma test suite |
| `ZSTD_RUN_TESTS` | Inherits `TESTS` | Zstd test suite |
| `TOR_RUN_TESTS` | Inherits `TESTS` | Tor test suite |
| `WEBTUNNEL_RUN_TESTS` | Inherits `TESTS` | WebTunnel Go tests |
| `GLIBC_TEST_JOBS` | `14` | Parallel glibc test jobs |
| `GLIBC_TIMEOUTFACTOR` | `5` | glibc test timeout multiplier |
| `TOR_TEST_JOBS` | `14` | Parallel Tor test jobs in profile-use builds |

The upstream OpenSSL test suite is unavailable because the build uses `no-apps`.
In all variants, `OPENSSL_RUN_TESTS=1` enables strict auto-variable initialization compiler diagnostics rather than the upstream OpenSSL test suite.

Test failures are recorded in the exported build logs and do not necessarily abort the build.
Review the test summary before releasing an image. With `TOR_DEBUG_SYMBOLS=0`, the `src/test/test_bt.sh` test may fail because `-rdynamic` is intentionally disabled. The original failure and the recognized backtrace limitation are retained in the logs; investigate any other failures.

#### Test configuration examples

Enable all available optional tests:

```powershell
--build-arg TESTS=1
```

Disable all optional tests:

```powershell
--build-arg TESTS=0
```

Run only the Tor test suite:

```powershell
--build-arg TOR_RUN_TESTS=1
```

Enable all available tests except glibc and Zstd:

```powershell
--build-arg TESTS=1 `
--build-arg GLIBC_RUN_TESTS=0 `
--build-arg ZSTD_RUN_TESTS=0
```

Adjust test parallelism and timeouts:

```powershell
--build-arg GLIBC_TEST_JOBS=8 `
--build-arg GLIBC_TIMEOUTFACTOR=10 `
--build-arg TOR_TEST_JOBS=8
```

### PGO and diagnostic configuration

| Argument | Default | Availability | Description |
|---|---|---|---|
| `PGO_MODE` | `generate` / `use` | All variants | PGO mode selected by the Dockerfile variant |
| `PGO_GCOV_NOTES` | `0` | gen | `1` exports matching GCC `.gcno` notes and enables the compiler/linker audit |
| `PGO_OPT_RECORD` | `0` | test, stable | `1` enables optimization records and the compiler/linker audit |
| `NO_MISMATCH` | `0` | test, stable | `0` keeps coverage mismatches fatal; `1` downgrades them to warnings |
| `PGO_EXPECTED_PROFILE_COUNT` | `0` | test, stable | Expected total GCC GCDA count; `0` selects automatic count mode |
| `PGO_MIN_PROFILE_COUNT` | `100` | test, stable | Minimum accepted total GCC profile count |
| `PGO_SINGLE_THREAD` | `0` | All variants | `1` selects single-threaded Tor compilation for diagnostics |
| `TOR_BUILD_JOBS` | `16` | All variants | Parallel Tor compilation jobs, including the clean test build |
| `MEMORY_HARDENING` | `1` | All variants | Enables Tor bounds and object-size checks in trap mode |
| `LOCALITY` | `0` | test, stable | Experimental: `1` enables `-fipa-reorder-for-locality` at Tor LTO link time |
| `LOCALITY_SIZE_CUTOFF` | `16` | test, stable | `0` disables locality cloning; `1`–`65536` sets the maximum eligible function size in GCC internal units; used only with `LOCALITY=1` |
| `INLINE_UNIT_GROWTH` | `24` | test, stable | GCC inlining growth limit for Tor compilation and final LTO link |
| `IPA_CP_UNIT_GROWTH` | `6` | test, stable | GCC IPA constant-propagation growth limit for Tor compilation and final LTO link |
| `TOR_DEBUG_SYMBOLS` | `0` | All variants | Selects the Tor debug-symbol configuration |
| `IMAGE_MINIMAL` | `0` | All variants | `1` exports an allowlisted scratch runtime, always retaining `tor.debug` and excluding runtime binutils |
| `INTEGRATED_STACK_REV` | `2` | All variants | Internal integrated-stack revision argument |

Keep `PGO_MODE` at the default selected by the Dockerfile.
gen and profile-use Dockerfiles have different build workflows and input requirements.

Use `--build-arg TOR_BUILD_JOBS=8` to reduce Tor compilation concurrency. `PGO_SINGLE_THREAD=1` overrides the main Tor build; `TOR_TEST_JOBS` controls test execution separately. Other libraries and `-flto=auto` are unchanged; the LTO worker count is not explicitly capped.

Experimental locality is disabled by default and unavailable in gen. Enable it with `--build-arg LOCALITY=1`; the default cloning size cutoff is 16. Set `--build-arg LOCALITY_SIZE_CUTOFF=0` to keep locality reordering enabled while disabling locality cloning. This passes `--param=lto-partition-locality-cloning=no` and `--param=lto-partition-locality-size-cutoff=1` to GCC. Other IPA cloning optimizations are unchanged. Override the positive cutoff with `--build-arg LOCALITY_SIZE_CUTOFF=1000` to use the GCC default cutoff. Locality may substantially increase link time and peak RAM usage; if necessary, reduce parallelism with `--build-arg TOR_BUILD_JOBS=8` or lower. Runtime performance gains are not yet established.

The Tor growth limits default to `INLINE_UNIT_GROWTH=24` and `IPA_CP_UNIT_GROWTH=6`. They are passed in Tor CFLAGS and target-specific linker flags for the profile-use build. Override them with `--build-arg INLINE_UNIT_GROWTH=40 --build-arg IPA_CP_UNIT_GROWTH=10` to use the GCC defaults. Separate library builds and gen are unchanged; statically linked LTO code participates in the final Tor link.

Tor memory hardening is enabled by default. It adds `-fsanitize=bounds,object-size` and `-fsanitize-trap=bounds,object-size` to Tor compilation and linking, including the clean test build. Disable it with `--build-arg MEMORY_HARDENING=0`. Detected violations terminate Tor without requiring `libubsan` for these checks. Use fresh matching PGO profiles with the same setting in gen and profile-use builds. Runtime performance impact is not yet established.

`NO_MISMATCH=1` does not repair incompatible profiles.
Missing-profile diagnostics remain separate from coverage-mismatch diagnostics.

The optional audit is report-only. The embedded build-log ZIP contains `audit/` with captured compiler commands, selected flags and findings, CMake compilation databases, the final Tor link map and trace, and link-time and runtime library evidence. The audit reports observed coverage rather than proving that every object or compiler flag is accounted for. Compare matching full-PGO gen and profile-use logs for all three variants with `stats.py` as described in [PGO.md](PGO.md). Production logs are supported; optimizer and final-LTO diagnostics are analyzed when available.

The extended audit preserves ordered explicit ISA, optimization and linker options in `compiler-extra-flags.tsv` and observed zlib-ng CMake cache values in `zlib-config.tsv`. It records complete glibc commands recovered from interleaved `ar`/linker diagnostics, distinguishes test and support scopes, and excludes only identified detached-debug temporary objects from compiler-object coverage. Expected Tor stack-protector overrides are reported rather than removed. Link-time GCC startup objects and static archives, PIE alternatives, and the actual runtime GCC shared unwinder are tracked separately. Unobserved values are not assumed to be disabled. These changes do not alter compilation flags or diagnostic switches.

#### Tor debug-symbol configuration

| `IMAGE_MINIMAL` | `TOR_DEBUG_SYMBOLS` | `tor.debug` | Runtime `addr2line` | `-rdynamic` |
|---|---|---|---|---|
| `0` | `0` | Yes | Yes | No |
| `0` | `1` | No | No | Yes |
| `1` | `0` | Yes | No | No |
| `1` | `1` | Yes | No | Yes |

`IMAGE_MINIMAL=1` takes precedence for the runtime debug files and tools; it adds `-g` to the final Tor build when `TOR_DEBUG_SYMBOLS=1`. Symbolize addresses externally using the matching `tor.debug` and appropriate PIE-relative addresses. The minimal runtime keeps Tor, WebTunnel, required libraries, runtime configuration, license and build metadata, build logs and GEN profile collection support. APT, DPKG executables, binutils and general-purpose tools such as `cp`, `id`, `ls` and `sha256sum` are not included. `PGO_OPT_RECORD=1` can still make the image large because build-log archives are retained.

### Source revision arguments

Source references can be overridden at build time.
Defaults depend on the Dockerfile variant.

| Argument | Alpha | Beta | Silvermont |
|---|---|---|---|
| `OPENSSL_REF` | `master` | `openssl-4.1` | `openssl-4.1.1` |
| `LIBEVENT_REF` | `master` | `patches-2.1` | `release-2.1.13-stable` |
| `GLIBC_REF` | `master` | `release/2.44/master` | `release/2.44/master` |
| `ZLIB_REF` | `develop` | `2.4.x` | `2.3.3` |
| `XZ_REF` | `master` | `v5.8` | `v5.8.5` |
| `ZSTD_REF` | `dev` | `release` | `v1.6.0` |
| `GPERFTOOLS_REF` | `master` | `gperftools-2-19-stable` | `gperftools-2.19.3` |
| `TOR_REF` | `main` | `maint-0.4.9` | `maint-0.4.9` |
| `WEBTUNNEL_COMMIT` | `main` | `v0.0.7` | `v0.0.7` |

Beta uses pinned maintenance-branch library revisions, while Silvermont retains pinned stable library revisions. Both use the same pinned Tor commit and WebTunnel release tag. Source pins are updated manually. The GCC and Go toolchains are resolved at build time; retain matching toolchain metadata with the profiles.

The following arguments select source revisions where supported:

| Argument | Availability |
|---|---|
| `OPENSSL_COMMIT` | All variants |
| `LIBEVENT_COMMIT` | All variants |
| `GLIBC_COMMIT` | All variants |
| `TOR_COMMIT` | All variants |
| `ZLIB_COMMIT` | All variants |
| `XZ_COMMIT` | All variants |
| `ZSTD_COMMIT` | All variants |
| `GPERFTOOLS_COMMIT` | All variants |

All default source references and commit identifiers are defined once at the beginning of each Dockerfile, including `TOR_REF`, `TOR_COMMIT` and `WEBTUNNEL_COMMIT`. Later stages inherit or redeclare these arguments without independent defaults.
For Tor, `TOR_REF` selects the source branch, while `TOR_COMMIT` pins the exact checked-out commit. Silvermont does not automatically follow the branch HEAD.
When overriding source revisions, keep the corresponding reference and commit arguments consistent.
Changing source revisions may require collecting new compatible PGO profiles.

**PGO compatibility (2026-12-31):** Alpha and Beta dependency commits have changed; the public PGO archives have not been refreshed. Collect fresh matching profiles, or temporarily use `--build-arg NO_MISMATCH=1` for a profile-use build and review the mismatch diagnostics. This option does not repair incompatible profiles. Silvermont source pins are unchanged.

All variants verify the downloaded or cached Go toolchain archive against the official SHA256 checksum before extraction.

Additional metadata arguments are documented in the following OCI image metadata section.

## Build your own image for your CPU

The Dockerfiles can be adapted to other, more powerful x86-64 CPUs. In the matching gen and profile-use Dockerfiles, replace all occurrences of `-march=silvermont` and `-mtune=silvermont` with the target CPU architecture.

| CPU family | `-march` and `-mtune` |
|---|---|
| Intel Atom Goldmont / Goldmont Plus | `goldmont` / `goldmont-plus` |
| Intel Atom Tremont | `tremont` |
| Intel Core Haswell / Skylake | `haswell` / `skylake` |
| Intel Core Alder Lake / Raptor Lake | `alderlake` |
| AMD Zen / Zen 2 | `znver1` / `znver2` |
| AMD Zen 3 / Zen 4 / Zen 5 | `znver3` / `znver4` / `znver5` |

See the [GCC x86 options](https://gcc.gnu.org/onlinedocs/gcc/x86-Options.html) for more targets. Select the deployment CPU, not the build host. Both must support the instructions used when executing the generated binaries. AES-NI and PCLMULQDQ remain required. WebTunnel defaults to `GOAMD64=v2`; higher levels are optional if supported. Update CPU-specific diagnostics and image metadata accordingly.

Do not assume the published Silvermont profiles remain compatible or optimal for other CPUs, as different instruction sets can activate different code paths. Collect fresh GCC and Go PGO profiles on the target CPU and follow [PGO.md](PGO.md) to build and validate the matching image. Other CPU targets have not been validated by this project.

## Runtime library isolation

Tor uses a dedicated glibc installation under `/opt/glibc`
with an explicit ELF interpreter and RPATH.
Debian system utilities retain their native runtime libraries.

OpenSSL, Libevent, zlib-ng, XZ/liblzma, Zstd and tcmalloc
are statically linked into Tor.
The build validates library provenance and runtime linkage. All variants apply experimental selective PGO to glibc network, time, string, sorting and math PIC objects; glibc remains dynamically linked and outside the final Tor LTO link.

All variants use zlib-ng with `WITH_OPTIM=ON`, `WITH_NATIVE_INSTRUCTIONS=OFF` and `WITH_RUNTIME_CPU_DETECTION=ON`. Upstream selects the available SIMD implementations at runtime; GCC retains the configured Silvermont target and PGO optimizes the observed paths. Upstream `-fno-lto` exceptions for x86 SIMD objects are retained, while core C objects require LTO. All variants explicitly disable OpenSSL QUIC.

## OCI image metadata

The runtime stage includes OCI labels and project-specific `io.github.mittar.*` labels. Existing build commands need no changes. Optional build arguments populate additional metadata:

| Argument | Meaning |
|---|---|
| `BUILD_VERSION` | Tor version (also OCI image version) |
| `BUILD_REVISION` | Project repository commit |
| `BUILD_CREATED` | Image creation timestamp (RFC 3339) |
| `BUILD_LICENSES` | License metadata; defaults to a reference to the bundled license documentation |
| `BUILD_OPENSSL_VERSION` | Actual OpenSSL version |
| `BUILD_GCC_VERSION` | Actual GCC version |
| `BUILD_LIBEVENT_VERSION` | Actual Libevent version |
| `BUILD_GLIBC_VERSION` | Actual glibc version |
| `BUILD_ZLIB_VERSION` | Actual zlib-ng version |
| `BUILD_XZ_VERSION` | Actual XZ/liblzma version |
| `BUILD_ZSTD_VERSION` | Actual Zstd version |
| `BUILD_GPERFTOOLS_VERSION` | Actual gperftools/TCMalloc version |
| `BUILD_WEBTUNNEL_VERSION` | Actual WebTunnel version |
| `BUILD_GO_VERSION` | Actual Go version |

Pass these with `--build-arg NAME=value` when the values are known. By default, version labels refer to the embedded build logs, and the license label refers to `/usr/share/licenses/tor-webtunnel/README.txt`. `BUILD_REVISION` and `BUILD_CREATED` are initially empty if omitted. The post-build metadata script fills in the original creation timestamp if needed, but does not infer the project revision. Source references are build configuration metadata, not proof of the exact resolved revision of a moving branch.

For builds from a clean Git checkout, optionally record the
project repository revision:

```powershell
--build-arg "BUILD_REVISION=$(git rev-parse HEAD)"
```

### Post-build metadata updates

Use [setlabels.ps1](scripts/setlabels.ps1) after exporting the build-log ZIP and before tagging or saving a release image. The script extracts actual component versions, GCC package version, Tor source reference and commit. It verifies the Tor executable and the SHA256 hash of the embedded build-log archive against the supplied logs. The embedded ZIP is copied from a temporary container and hashed on the host with `Get-FileHash`; no in-container `sha256sum` is required.

The script updates selected OCI and project-specific metadata labels,
including resolved source revisions, component versions and build settings.
It preserves the original creation timestamp, removes obsolete metadata
labels and verifies unchanged RootFS layers and runtime configuration
before replacing the original tag. Supply the corresponding `BUILD_*_VERSION` arguments at build time to replace their default build-log references. The image ID may change because its configuration metadata changes.

Run the following release workflows from a clean Git checkout in the repository root. Stop the release workflow if the metadata update fails or the revision comparison returns `False`.

Inspect the resulting image:

```powershell
docker image inspect silvermont:stable --format '{{json .Config.Labels}}' | ConvertFrom-Json
```

See [helper scripts](scripts/README.md) for metadata updates, profile preparation and analysis.

## Alpha

### Full rebuild

```powershell
docker buildx build `
  --pull `
  --no-cache `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg "BUILD_REVISION=$(git rev-parse HEAD)" `
  --build-arg TOR_RUN_TESTS=1 `
  -t alpha:test `
  -f Dockerfile.alpha.test .
```

### Cached rebuild

```powershell
docker buildx build `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg "BUILD_REVISION=$(git rev-parse HEAD)" `
  --build-arg TOR_RUN_TESTS=1 `
  -t alpha:test `
  -f Dockerfile.alpha.test .
```

### Tag, validate and export

```powershell
$id = docker create alpha:test
if ($LASTEXITCODE -ne 0) { throw "Container creation failed" }
try {
    docker cp "${id}:/build-logs/pgo-build-logs.zip" ./alpha-test-build-logs.zip
    if ($LASTEXITCODE -ne 0) { throw "Log export failed" }
} finally {
    docker rm -v $id
}
.\scripts\setlabels.ps1 -Image alpha:test -LogZip alpha-test-build-logs.zip
docker tag alpha:test mittarovo/webtunnel-bridge:alpha
docker run --rm --entrypoint /usr/bin/tor mittarovo/webtunnel-bridge:alpha --version
(git rev-parse HEAD) -ceq (docker image inspect mittarovo/webtunnel-bridge:alpha | ConvertFrom-Json).Config.Labels.'org.opencontainers.image.revision'
docker save mittarovo/webtunnel-bridge:alpha -o alpha_test.tar
docker image inspect alpha:test --format '{{.Config.User}}'
docker run --rm --entrypoint sh alpha:test -c 'test -r /usr/bin/tor.debug && echo READ_OK'
```

## Beta

### Full rebuild

```powershell
docker buildx build `
  --pull `
  --no-cache `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg "BUILD_REVISION=$(git rev-parse HEAD)" `
  --build-arg TOR_RUN_TESTS=1 `
  -t beta:test `
  -f Dockerfile.beta.test .
```

### Cached rebuild

```powershell
docker buildx build `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg "BUILD_REVISION=$(git rev-parse HEAD)" `
  --build-arg TOR_RUN_TESTS=1 `
  -t beta:test `
  -f Dockerfile.beta.test .
```

### Tag, validate and export

```powershell
$id = docker create beta:test
if ($LASTEXITCODE -ne 0) { throw "Container creation failed" }
try {
    docker cp "${id}:/build-logs/pgo-build-logs.zip" ./beta-test-build-logs.zip
    if ($LASTEXITCODE -ne 0) { throw "Log export failed" }
} finally {
    docker rm -v $id
}
.\scripts\setlabels.ps1 -Image beta:test -LogZip beta-test-build-logs.zip
docker tag beta:test mittarovo/webtunnel-bridge:beta
docker run --rm --entrypoint /usr/bin/tor mittarovo/webtunnel-bridge:beta --version
(git rev-parse HEAD) -ceq (docker image inspect mittarovo/webtunnel-bridge:beta | ConvertFrom-Json).Config.Labels.'org.opencontainers.image.revision'
docker save mittarovo/webtunnel-bridge:beta -o beta_test.tar
docker image inspect beta:test --format '{{.Config.User}}'
docker run --rm --entrypoint sh beta:test -c 'test -r /usr/bin/tor.debug && echo READ_OK'
```

## Silvermont

### Full rebuild

```powershell
docker buildx build `
  --pull `
  --no-cache `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg "BUILD_REVISION=$(git rev-parse HEAD)" `
  --build-arg TOR_RUN_TESTS=1 `
  -t silvermont:stable `
  -f Dockerfile.silvermont.stable .
```

### Cached rebuild

```powershell
docker buildx build `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg "BUILD_REVISION=$(git rev-parse HEAD)" `
  --build-arg TOR_RUN_TESTS=1 `
  -t silvermont:stable `
  -f Dockerfile.silvermont.stable .
```

### Tag, validate and export

```powershell
$id = docker create silvermont:stable
if ($LASTEXITCODE -ne 0) { throw "Container creation failed" }
try {
    docker cp "${id}:/build-logs/pgo-build-logs.zip" ./silvermont-stable-build-logs.zip
    if ($LASTEXITCODE -ne 0) { throw "Log export failed" }
} finally {
    docker rm -v $id
}
.\scripts\setlabels.ps1 -Image silvermont:stable -LogZip silvermont-stable-build-logs.zip
docker tag silvermont:stable mittarovo/webtunnel-bridge:silvermont
docker run --rm --entrypoint /usr/bin/tor mittarovo/webtunnel-bridge:silvermont --version
(git rev-parse HEAD) -ceq (docker image inspect mittarovo/webtunnel-bridge:silvermont | ConvertFrom-Json).Config.Labels.'org.opencontainers.image.revision'
docker save mittarovo/webtunnel-bridge:silvermont -o silvermont_stable.tar
docker image inspect silvermont:stable --format '{{.Config.User}}'
docker run --rm --entrypoint sh silvermont:stable -c 'test -r /usr/bin/tor.debug && echo READ_OK'
```

## Release validation

Review the exported build logs, test results, PGO compatibility diagnostics and Tor version before publishing. The commands above do not push to Docker Hub. Host-specific maintenance and profile inspection commands are intentionally omitted.

---

*To boldly go where censorship says you cannot.*
