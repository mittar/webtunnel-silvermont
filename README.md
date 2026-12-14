# WebTunnel Silvermont

Performance-optimized Tor WebTunnel Docker images for Intel Silvermont, featuring GCC PGO/LTO, custom-built libraries, security hardening, and Alpha, Beta and Stable release channels.

## Release channels

| Channel | Docker Hub image | Dockerfile |
|---|---|---|
| Alpha | [`mittarovo/webtunnel-alpha:silvermont`](https://hub.docker.com/r/mittarovo/webtunnel-alpha) | `Dockerfile.alpha.test` |
| Beta | [`mittarovo/webtunnel-beta:silvermont`](https://hub.docker.com/r/mittarovo/webtunnel-beta) | `Dockerfile.beta.export` |
| Stable | [`mittarovo/webtunnel-bridge:silvermont`](https://hub.docker.com/r/mittarovo/webtunnel-bridge) | `Dockerfile.beta.stable` |

Alpha tracks the Tor development branch; Beta uses the Tor 0.4.9 maintenance branch. Stable uses a conservative library and optimization configuration with Tor-only GCC PGO. Refer to the Dockerfiles for exact source references, pinned commits and build flags.

## Build and optimization

- Intel Silvermont-oriented x86-64 compilation.
- GCC profile-guided optimization (PGO) and link-time optimization (LTO).
- Custom builds of OpenSSL, Libevent, zlib-ng, XZ/liblzma, Zstd, gperftools/TCMalloc and glibc.
- Separate instrumented Alpha and Beta builds for generating profiles.
- Build diagnostics, validation and optional optimization records.

See [PGO.md](PGO.md) for profile generation, collection, merging and analytical builds, [BUILD.md](BUILD.md) for the release build, validation and export workflow, and [CHANGELOG.md](CHANGELOG.md) for the technical development history.

The final PGO builds require compatible locally supplied profile data. Production profile data, image archives and generated logs are not included in this repository. A fresh clone alone is therefore not sufficient to reproduce the published PGO images.

This is an independently maintained build project, not an official Tor Project distribution. Third-party components retain their respective licenses; licensing of the project's own files has not yet been selected.
