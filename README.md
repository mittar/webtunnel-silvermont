# WebTunnel Silvermont

Performance-optimized Tor WebTunnel Docker images specifically targeting Intel Silvermont processors with AES-NI and PCLMULQDQ support, including compatible Synology NAS models running legacy Linux 3.10.x kernels with a modern, custom-built glibc provided within the container, featuring GCC PGO/LTO, custom-built libraries, security hardening, and Alpha, Beta and Silvermont release channels.

## Release channels

| Channel | Docker Hub image | Dockerfile |
|---|---|---|
| Alpha | [`mittarovo/webtunnel-bridge:alpha`](https://hub.docker.com/r/mittarovo/webtunnel-bridge) | `Dockerfile.alpha.test` |
| Beta | [`mittarovo/webtunnel-bridge:beta`](https://hub.docker.com/r/mittarovo/webtunnel-bridge) | `Dockerfile.beta.test` |
| Silvermont | [`mittarovo/webtunnel-bridge:silvermont`](https://hub.docker.com/r/mittarovo/webtunnel-bridge) | `Dockerfile.silvermont.stable` |

Alpha tracks development sources. Beta uses pinned maintenance-branch revisions based on stable releases. Silvermont is the recommended variant and uses pinned stable source revisions. All three variants use full PGO with their own profile inputs. Refer to the Dockerfiles for exact source references, pinned commits and build flags. See [GitHub Releases](https://github.com/mittar/webtunnel-silvermont/releases) for published releases.

## Deployment

Example Docker Compose configurations for the published images:

| Channel | Compose example | WebTunnel listener | ORPort |
|---|---|---|---|
| Alpha | [compose.alpha.yaml](examples/compose.alpha.yaml) | `127.0.0.1:14000` | `127.0.0.1:14001` |
| Beta | [compose.beta.yaml](examples/compose.beta.yaml) | `127.0.0.1:16000` | `127.0.0.1:16001` |
| Silvermont | [compose.stable.yaml](examples/compose.stable.yaml) | `127.0.0.1:15000` | `127.0.0.1:15001` |

These examples assume a Linux Docker host with host networking and an HTTPS reverse proxy running on the host. Configure a valid TLS certificate and a WebTunnel-compatible proxy route for each bridge's URL, forwarding to the corresponding WebTunnel listener. The proxy must support the WebTunnel HTTP/1.1 upgrade and bidirectional connection. Keep the local WebTunnel and ORPort listeners off the public network. Host networking shares the host network namespace; use distinct, unused ports when running multiple bridges.

All images also support isolated Docker bridge networking. Replace `network_mode: host` with `network_mode: bridge`, set `PT_PORT` to listen on `0.0.0.0`, and publish the WebTunnel listener port as required by the reverse proxy. Keep ORPort internal to the container. Ensure functional DNS and IPv6 connectivity if IPv6 is enabled. No Dockerfile or entrypoint modifications are required.

Copy the chosen example to a local deployment directory as `compose.yaml`. Replace `NICKNAME`, `EMAIL`, and `WEBTUNNEL_URL` with your own values before starting the service. Use a distinct URL path for each bridge. Do not commit the resulting local deployment configuration or Tor identity data to a public repository.

```sh
docker compose config --quiet
docker compose up -d
docker compose logs -f
```

Retrieve the WebTunnel bridge line after Tor initialization:

```sh
docker exec webtunnel-alpha cat /var/lib/tor/bridgelines
docker exec webtunnel-beta cat /var/lib/tor/bridgelines
docker exec webtunnel-bridge cat /var/lib/tor/bridgelines
```

Keep bridge lines private.

The examples run as UID/GID `101:65538`, with a read-only root filesystem, a writable tmpfs for the generated `torrc`, and a named volume for persistent Tor state. Preserve the state volume across updates to retain the bridge identity. If using an existing bind mount or volume, ensure that the Tor user can write to it.

The IPv6 settings are optional and commented out; enable them only for a suitable IPv6-enabled host. All builds prefer IPv6 for relay-to-relay circuit extensions when the target relay supports both IPv4 and IPv6, while retaining IPv4 connectivity to IPv4-only relays. `BridgeDistribution none` is also optional and disables normal bridge distribution; leave it unset unless you intend to distribute the bridge privately. These examples are starting points, not a complete reverse-proxy configuration.

### Optional low-memory configuration

All three image variants support native TCMalloc runtime configuration without rebuilding the image or regenerating PGO profiles.

| Environment variable | Example | Purpose |
|---|---|---|
| `WEBTUNNELV_MaxMemInQueues` | `256 MB` | Limits Tor queue memory |
| `TCMALLOC_RELEASE_RATE` | `3.0` | Releases unused memory more frequently |
| `TCMALLOC_MAX_TOTAL_THREAD_CACHE_BYTES` | `16777216` | Reduces the total thread cache budget |
| `TCMALLOC_AGGRESSIVE_DECOMMIT` | `false` | Enables more aggressive memory reclamation when set to `true` |

Optional memory settings (`mem_limit: 1024m`, `mem_reservation: 512m` and the environment variables above) are included in the Docker Compose examples and disabled by default. Keep `WEBTUNNEL_ENABLE_ADDITIONAL_VARIABLES=1` to pass `WEBTUNNELV_MaxMemInQueues` to Tor. The `TCMALLOC_*` variables are read directly by TCMalloc.

These settings may reduce memory consumption at the cost of additional CPU overhead and page faults. `MaxMemInQueues` and the TCMalloc cache budget are not hard limits on total process memory. A container memory limit may cause an OOM kill if exceeded. Allow headroom for WebTunnel, which uses its own Go allocator, and monitor actual workload and memory usage.

The suggested values are experimental starting points, not validated minimum memory requirements. Apply changes by recreating the container with `docker compose up -d`.

## Build and optimization

- Intel Silvermont-specific x86-64 compilation (`-march=silvermont -mtune=silvermont`).
- Hardware-accelerated cryptography using AES-NI and PCLMULQDQ for AES and AES-GCM workloads.
- GCC profile-guided optimization (PGO) and link-time optimization (LTO).
- Custom builds of OpenSSL, Libevent, zlib-ng, XZ/liblzma, Zstd, gperftools/TCMalloc and glibc.
- Experimental selective glibc PGO in all variants for network, time, string, sorting and math PIC objects.
- All variants use zlib-ng runtime CPU detection and upstream SIMD selection; GCC PGO optimizes the observed workload rather than requiring a manually restricted ISA list. OpenSSL QUIC is explicitly disabled in all variants.
- Separate instrumented Alpha, Beta and Silvermont builds for generating profiles.
- Build diagnostics, validation, optional compiler/linker audits and optimization records.
- Configurable Tor compilation jobs (`TOR_BUILD_JOBS=16`), Tor growth limits (`INLINE_UNIT_GROWTH=24`, `IPA_CP_UNIT_GROWTH=6`) and opt-in final-build LTO locality (`LOCALITY=0`, `LOCALITY_SIZE_CUTOFF=16`). With `LOCALITY=1`, cutoff `0` enables locality reordering without locality cloning. Growth and locality options are not available in gen.
- Tor memory hardening (`MEMORY_HARDENING=1` by default; available in all builds).
- Optional minimal runtime in all six builds (`IMAGE_MINIMAL=1`); retains `tor.debug` without runtime `addr2line` or package management tools.

See [PGO.md](PGO.md) for profile generation, collection, merging and analytical builds, [BUILD.md](BUILD.md) for the release build, validation and export workflow, and [CHANGELOG.md](CHANGELOG.md) for the technical development history.

### PGO profiles

[silvermont/silvermontPGO.zip](silvermont/silvermontPGO.zip) provides 1,183 sanitized and run-normalized GCC 16.2 profiles for Tor and seven libraries (including selective glibc PGO), plus one merged Go CPU profile, intended for `Dockerfile.silvermont.stable`.

To build the Silvermont image directly from a fresh clone, follow the [Silvermont quick start](BUILD.md#quick-start--silvermont-from-a-fresh-clone). All required PGO inputs for Silvermont are included in this repository.

```powershell
Expand-Archive -LiteralPath .\silvermont\silvermontPGO.zip -DestinationPath .
```

Extract into a clean profile directory before building. ARC and indirect-call profiles are retained; other value profiles and first-execution ordering are cleared, removing the recorded operand values from those profiles. See [PGO.md](PGO.md#10-public-sanitized-profiles) for details and compatibility requirements.

Public sanitized full PGO profiles are available in [alpha/alphaPGO.zip](alpha/alphaPGO.zip) and [beta/betaPGO.zip](beta/betaPGO.zip). Extract them from the repository root as described in [BUILD.md](BUILD.md#required-local-inputs).

**PGO compatibility (2026-12-31):** Alpha and Beta public PGO archives were refreshed; Silvermont source pins and archive are unchanged. The [2026.12.31 release](https://github.com/mittar/webtunnel-silvermont/releases/tag/silvermont-2026.12.31) builds at revision [`aca7ad1`](https://github.com/mittar/webtunnel-silvermont/commit/aca7ad1f796b3ab7bf851994f953386470b6863d) completed with `NO_MISMATCH=0` and zero coverage mismatches across all eight GCC-profiled components (Silvermont 1,183, Alpha 1,187, Beta 1,176 GCDA files). Byte-for-byte identity of the public archives with the validated local inputs has not been established.

Keep original unsanitized profiles, image archives and generated logs private. Public profiles do not guarantee source compatibility or byte-identical reproduction of published images.

## OCI image metadata

All six Dockerfile variants define OCI image labels in the final runtime stage. These identify the project, build variant, dependency source references, pinned commits where available, CPU target, and PGO/LTO configuration. By default, version labels refer to the embedded build logs, and the license label refers to the bundled third-party license documentation. Project revision and creation date labels are initially empty unless supplied at build time; setlabels.ps1 fills in the original image creation date but does not infer the project revision.

```powershell
docker image inspect mittarovo/webtunnel-bridge:silvermont --format '{{json .Config.Labels}}' | ConvertFrom-Json
```

See [BUILD.md](BUILD.md#oci-image-metadata) for optional metadata arguments and post-build label updates using [setlabels.ps1](scripts/setlabels.ps1). Labels do not change the compiled binaries.

## Build and PGO helper scripts

| Script | Purpose |
|---|---|
| [mergepgo.py](scripts/mergepgo.py) | Cross-platform weighted Tor and library profile averaging with explicit `--source` and `--target`, compatibility checks and optional `--workdir` |
| [normpgo.py](scripts/normpgo.py) | Linux GCDA normalization of all existing `build-*` modules; explicit `--instance` or `--targetdir` required; optional `--allow-zero-arcs` |
| [sanitizepgo.py](scripts/sanitizepgo.py) | GCC 16.2 GCDA and Go pprof ZIP archive sanitization |
| [stats.py](scripts/stats.py) | PGO, GCNO/GCDA, LTO/IPA analysis and gen/test compiler/linker audit |
| [setlabels.ps1](scripts/setlabels.ps1) | Verified post-build image metadata updates without changing RootFS layers |

See [script documentation](scripts/README.md) for requirements, examples and safety precautions.

This is an independently maintained build project, not an official Tor Project distribution. 

## License

The project's original Dockerfiles, scripts, configuration examples and documentation are licensed under the [MIT License](LICENSE). Third-party components retain their respective licenses.
