# Build, validation and export

The commands below reproduce the supplied Windows PowerShell build workflow. Run them from the appropriate build context with Docker and Buildx available. Use a separate context or switch the profile inputs when changing between Alpha and Beta; do not accidentally reuse the other channel's profile.

## Quick start — Stable from a fresh clone

The Stable variant can be built using the public Tor PGO profiles included in this repository. No additional library profiles, Go PGO profiles or private production data are required.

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
Expand-Archive -LiteralPath .\pgo\build-tor.zip -DestinationPath .\pgo

$profiles = Get-ChildItem .\pgo\build-tor -Filter *.gcda -Recurse
$profiles.Count
```

Expected profile count: `376`.

### 4. Build and test the Stable image

Perform a full rebuild with testing enabled and strict PGO compatibility checks:

```powershell
docker buildx build `
  --pull `
  --no-cache `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg TESTS=1 `
  --build-arg TOR_RUN_TESTS=0 `
  --build-arg PGO_OPT_RECORD=0 `
  --build-arg PGO_EXPECTED_PROFILE_COUNT=376 `
  --build-arg NO_MISMATCH=0 `
  --build-arg TOR_DEBUG_SYMBOLS=0 `
  -t beta:stable `
  -f Dockerfile.beta.stable .
```

### 5. Verify the resulting image

```powershell
docker image inspect beta:stable
docker run --rm --entrypoint /usr/bin/tor beta:stable --version
```

### 6. Export and review build diagnostics

```powershell
docker run --rm --user 0 --entrypoint sh -v "${PWD}:/out" beta:stable -c 'cp /build-logs/build-logs.zip /out/beta-stable-build-logs.zip'
```

Review the exported build logs for test results and PGO compatibility diagnostics.

The resulting `beta:stable` image is available locally. Follow the [Stable](#stable) section for tagging and exporting the image.

## Required local inputs

| Dockerfile | Build context inputs |
|---|---|
| `Dockerfile.alpha.test` | `pgo/`, `webtunnel_merged.pprof` |
| `Dockerfile.beta.export` | `pgo/`, `webtunnel_merged.pprof` |
| `Dockerfile.beta.stable` | `pgo/build-tor/` (Tor-only GCC PGO; Go PGO is disabled) |

Sanitized Tor profiles for Stable are available in [pgo/build-tor.zip](pgo/build-tor.zip). Alpha and Beta full PGO builds require locally supplied profiles. Supply profiles compatible with the source revisions and compiler configuration. The Stable workflow checks for 376 Tor profile files; this is the expected count in the supplied workflow and may need to change with the Tor source. The instrumented builds are defined by `Dockerfile.alpha.gen` and `Dockerfile.beta.gen`.

To prepare the public Stable profiles, extract the archive from the repository root into a clean `pgo/` directory:

```powershell
Expand-Archive -LiteralPath .\pgo\build-tor.zip -DestinationPath .\pgo
```

The resulting `pgo/build-tor/` directory is ready for the Stable build.

## Build options

- Full rebuild: use `--pull --no-cache`; cached rebuild: omit those two switches.
- `TESTS=0`, `TOR_RUN_TESTS=1`: run the Tor suite while leaving the general optional test switch disabled.
- `NO_MISMATCH=1`: allow the configured partial PGO behavior; review mismatch and test diagnostics before releasing.
- `PGO_OPT_RECORD=0`: disable optional optimization record collection.
- `TOR_DEBUG_SYMBOLS=0`: use the offline debug-symbol configuration in the supplied Dockerfiles.
- `--load`: load the result into the local Docker image store. Tagging and saving do not publish an image.

## OCI image metadata

The runtime stage includes OCI labels and project-specific `io.github.mittar.*` labels. Existing build commands need no changes. Optional build arguments populate additional metadata:

| Argument | Meaning |
|---|---|
| `BUILD_VERSION` | Tor version (also OCI image version) |
| `BUILD_REVISION` | Project repository commit |
| `BUILD_CREATED` | Image creation timestamp (RFC 3339) |
| `BUILD_LICENSES` | Verified license identifiers |
| `BUILD_OPENSSL_VERSION` | Actual OpenSSL version |
| `BUILD_GCC_VERSION` | Actual GCC version |

Pass these with `--build-arg NAME=value` when the values are known. They are not automatically extracted from compiled binaries and remain empty if omitted. Source references are build configuration metadata, not proof of the exact resolved revision of a moving branch.

Inspect the resulting image:

```powershell
docker image inspect beta:stable --format '{{json .Config.Labels}}' | ConvertFrom-Json
```

See [PGO helper scripts](scripts/README.md) for profile preparation and analysis.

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
  --build-arg TESTS=0 `
  --build-arg TOR_RUN_TESTS=1 `
  --build-arg NO_MISMATCH=1 `
  --build-arg PGO_OPT_RECORD=0 `
  --build-arg TOR_DEBUG_SYMBOLS=0 `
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
  --build-arg TESTS=0 `
  --build-arg TOR_RUN_TESTS=1 `
  --build-arg NO_MISMATCH=1 `
  --build-arg PGO_OPT_RECORD=0 `
  --build-arg TOR_DEBUG_SYMBOLS=0 `
  -t alpha:test `
  -f Dockerfile.alpha.test .
```

### Tag, validate and export

```powershell
docker tag alpha:test mittarovo/webtunnel-alpha:silvermont
docker run --rm --entrypoint /usr/bin/tor mittarovo/webtunnel-alpha:silvermont --version
docker save mittarovo/webtunnel-alpha:silvermont -o alpha_export.tar
docker run --rm --entrypoint sh alpha:test -c 'id; ls -l /usr/bin/tor.debug; test -r /usr/bin/tor.debug && echo READ_OK'
docker run --rm --user 0 --entrypoint sh -v "${PWD}:/out" mittarovo/webtunnel-alpha:silvermont -c 'cp /build-logs/pgo-build-logs.zip /out/alpha-export-build-logs.zip'
```

## Beta export

### Full rebuild

```powershell
docker buildx build `
  --pull `
  --no-cache `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg TESTS=0 `
  --build-arg TOR_RUN_TESTS=1 `
  --build-arg NO_MISMATCH=1 `
  --build-arg PGO_OPT_RECORD=0 `
  --build-arg TOR_DEBUG_SYMBOLS=0 `
  -t beta:export `
  -f Dockerfile.beta.export .
```

### Cached rebuild

```powershell
docker buildx build `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg TESTS=0 `
  --build-arg TOR_RUN_TESTS=1 `
  --build-arg NO_MISMATCH=1 `
  --build-arg PGO_OPT_RECORD=0 `
  --build-arg TOR_DEBUG_SYMBOLS=0 `
  -t beta:export `
  -f Dockerfile.beta.export .
```

### Tag, validate and export

```powershell
docker tag beta:export mittarovo/webtunnel-beta:silvermont
docker run --rm --entrypoint /usr/bin/tor mittarovo/webtunnel-beta:silvermont --version
docker save mittarovo/webtunnel-beta:silvermont -o beta_export.tar
docker run --rm --entrypoint sh beta:export -c 'id; ls -l /usr/bin/tor.debug; test -r /usr/bin/tor.debug && echo READ_OK'
docker run --rm --user 0 --entrypoint sh -v "${PWD}:/out" mittarovo/webtunnel-beta:silvermont -c 'cp /build-logs/pgo-build-logs.zip /out/beta-export-build-logs.zip'
```

## Stable

### Full rebuild

```powershell
docker buildx build `
  --pull `
  --no-cache `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg TESTS=0 `
  --build-arg TOR_RUN_TESTS=1 `
  --build-arg PGO_OPT_RECORD=0 `
  --build-arg PGO_EXPECTED_PROFILE_COUNT=376 `
  --build-arg NO_MISMATCH=1 `
  --build-arg TOR_DEBUG_SYMBOLS=0 `
  -t beta:stable `
  -f Dockerfile.beta.stable .
```

### Cached rebuild

```powershell
docker buildx build `
  --network=host `
  --target runtime `
  --load `
  --provenance=false `
  --build-arg TESTS=0 `
  --build-arg TOR_RUN_TESTS=1 `
  --build-arg PGO_OPT_RECORD=0 `
  --build-arg PGO_EXPECTED_PROFILE_COUNT=376 `
  --build-arg NO_MISMATCH=1 `
  --build-arg TOR_DEBUG_SYMBOLS=0 `
  -t beta:stable `
  -f Dockerfile.beta.stable .
```

### Tag, validate and export

```powershell
docker tag beta:stable mittarovo/webtunnel-bridge:silvermont
docker run --rm --entrypoint /usr/bin/tor mittarovo/webtunnel-bridge:silvermont --version
docker save mittarovo/webtunnel-bridge:silvermont -o beta_stable.tar
docker run --rm --entrypoint sh beta:stable -c 'id; ls -l /usr/bin/tor.debug; test -r /usr/bin/tor.debug && echo READ_OK'
docker run --rm --user 0 --entrypoint sh -v "${PWD}:/out" mittarovo/webtunnel-bridge:silvermont -c 'cp /build-logs/build-logs.zip /out/beta-stable-build-logs.zip'
```

## Release validation

Review the exported build logs, test results, PGO compatibility diagnostics and Tor version before publishing. The commands above do not push to Docker Hub. Host-specific maintenance and profile inspection commands are intentionally omitted.
