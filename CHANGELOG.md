# WebTunnel — CHANGELOG

History of custom, performance-optimized WebTunnel/Tor Docker images targeting Intel Silvermont.

**Last updated:** 2027-01-01. Dates reflect development and validation, not necessarily Docker Hub releases.

## Docker images and release channels

| Channel | Docker Hub image | Tor branch |
|---|---|---|
| Alpha | [`mittarovo/webtunnel-bridge:alpha`](https://hub.docker.com/r/mittarovo/webtunnel-bridge) | `main` (development branch) |
| Beta | [`mittarovo/webtunnel-bridge:beta`](https://hub.docker.com/r/mittarovo/webtunnel-bridge) | `maint-0.4.9` |
| Silvermont | [`mittarovo/webtunnel-bridge:silvermont`](https://hub.docker.com/r/mittarovo/webtunnel-bridge) | Stable source pins; full GCC and Go PGO |

**Builds:** gen = PGO profile generation; test = full PGO builds for analysis and production; stable = Silvermont full PGO build.

**Status:** fixed = correction; implemented = change; verified = recorded evidence; discussion = unconfirmed proposal or investigation; undetermined = unknown date or channel.

## 2027-01

| Date | Area | Status | Change / note |
|---|---|---|---|
| 2027-01-01 | COMMON / BUILD | verified | Recompiled and republished Alpha, Beta and Silvermont. Digests: Alpha `03025120b87c`, Beta `214fea4f200b`, Silvermont `be29aacb18e1`. |
| 2027-01-01 | COMMON / RUNTIME / LICENSES | fixed | Retained Debian common licenses with `IMAGE_MINIMAL=1`. |
| 2027-01-01 | COMMON / BUILD / VALIDATION | fixed | Hardened shell validation and removed duplicate PGO helper declarations in all six Dockerfiles. |
| 2027-01-01 | COMMON / PGO / DOCS | implemented | Aligned root and variant README files with the 2026-12-31 release, updated Alpha/Beta source revisions and PGO counts, and documented strict profile-use validation. No build or archive changes. |

## 2026-12

| Date | Area | Status | Change / note |
|---|---|---|---|
| 2026-12-31 | COMMON / RUNTIME / DOCS | implemented | Documented optional low-memory runtime settings for Tor and TCMalloc in README.md and all three Compose examples; defaults unchanged. |
| 2026-12-31 | COMMON / RELEASE | verified | Published [silvermont-2026.12.31](https://github.com/mittar/webtunnel-silvermont/releases/tag/silvermont-2026.12.31) for all three variants with `IMAGE_MINIMAL=1`, `NO_MISMATCH=0` and zero coverage mismatches. GCDA: Silvermont 1,183, Alpha 1,187, Beta 1,176. Digests: Silvermont `3e824b0b0f66`, Alpha `20d2e5b49929`, Beta `77e5dd0fd77d`. |
| 2026-12-31 | COMMON / RUNTIME / BUILD / DOCS | implemented | Added optional `IMAGE_MINIMAL=1` to all six Dockerfiles; retain `tor.debug`, omit runtime binutils and unnecessary Debian files. Updated host-side log export and metadata hash verification in `setlabels.ps1`. |
| 2026-12-31 | Alpha / Beta / BUILD / PGO / DOCS | implemented | Updated Alpha OpenSSL, glibc, zlib-ng and gperftools pins; updated Beta OpenSSL and glibc pins. Silvermont pins unchanged. Initially retained existing public PGO archives; subsequently updated Alpha/Beta OpenSSL and glibc pins and refreshed matching PGO profiles for the 2026-12-31 release. |
| 2026-12-27 | COMMON / DOCS | implemented | Removed the fixed GCDA count example from BUILD.md; automatic count remains the default. |
| 2026-12-27 | Alpha / Beta / RELEASE | verified | Published pre-release [alpha-beta-2026.12.27](https://github.com/mittar/webtunnel-silvermont/releases/tag/alpha-beta-2026.12.27) with updated dependency pins and refreshed PGO profiles. Digests: Alpha `27fdeff874b1`, Beta `330f5936ad7e`. |
| 2026-12-27 | Alpha / Beta / BUILD / PGO / DOCS | implemented | Updated Alpha OpenSSL, glibc, zlib-ng, Zstd and gperftools pins; updated Beta OpenSSL and zlib-ng (`2.4.x`) pins. Switched Zstd origin to `meta/zstd` in both variants. Refreshed sanitized and run-normalized PGO archives (1,187 / 1,175 GCDA). |
| 2026-12-23 | Alpha / Beta / RELEASE | verified | Published [alpha-beta-2026.12.23](https://github.com/mittar/webtunnel-silvermont/releases/tag/alpha-beta-2026.12.23) with updated dependency pins, refreshed PGO profiles and zero coverage mismatches. Digests: Alpha `0eb9f19d66e2`, Beta `ab4e82386c6c`. |
| 2026-12-23 | Alpha / BUILD / DOCS | implemented | Updated OpenSSL, glibc, zlib-ng and Zstd development source pins. |
| 2026-12-23 | Beta / BUILD / DOCS | implemented | Switched dependency pins from stable releases to maintenance branches. |
| 2026-12-22 | PGO / TOOLS / DOCS | implemented | Generalized `mergepgo.py` to required source/target instances and source:target weights; added optional `--allow-zero-arcs` to both PGO tools, removed obsolete code and aligned `sum_max` recovery scopes. Cross-tested on collected profiles. |
| 2026-12-21 | COMMON / BUILD / METADATA | implemented | Added `LOCALITY_SIZE_CUTOFF=0` to enable LTO locality reordering without locality cloning. Updated build validation, OCI labels and documentation. Validated on Beta with 1,183 GCDA profiles, zero coverage mismatches and zero locality clones. Defaults remain unchanged. |
| 2026-12-21 | COMMON / BUILD / DOCS | implemented | Centralized Tor and WebTunnel source arguments in all six Dockerfiles. Reduced the optional LTO locality cloning cutoff from 160 to 16. Locality remains disabled by default. All six builds passed runtime validation; zero GCC coverage mismatches across all three local profile-use builds. Full test suites and active cutoff 16 were not exercised. |
| 2026-12-21 | Silvermont / BUILD / PGO / TOOLS | implemented | Rebased Silvermont on Beta full PGO with pinned stable sources, selective glibc PGO and Go PGO. Added Silvermont gen (pprof port 6055), stats.py support and updated build inputs and documentation. |
| 2026-12-21 | Alpha / Beta / BUILD / PGO | implemented | Rebased Beta on Alpha full PGO with stable source pins from Silvermont (2026-12-20), including selective glibc PGO. Restored zlib-ng runtime CPU detection and upstream SIMD selection in Alpha/Beta; explicitly disabled OpenSSL QUIC. |
| 2026-12-20 | COMMON / RELEASE | verified | Published [silvermont-2026.12.20-02](https://github.com/mittar/webtunnel-silvermont/releases/tag/silvermont-2026.12.20-02) with improved locality settings (24/6/160/1) and zero PGO coverage mismatches across all three variants. |
| 2026-12-20 | COMMON / BUILD | implemented | Improved default Tor LTO locality cloning cutoff (250 → 160). Updated Alpha/Beta zlib-ng to `7e623fb` (advertised zlib compatibility 1.4.0). |
| 2026-12-20 | Alpha / RELEASE | verified | Published updated Alpha image with 1,173 GCDA profiles, including 48 selective glibc objects, and zero coverage mismatches. Source revision: `9c2eb1b`. Digest: `8a54224604d7`. |
| 2026-12-20 | Alpha / PGO / DOCS | implemented | Extended selective glibc PGO with `strcspn`, `strpbrk` and `qsort`; retained 48 instrumentable objects, including cold profiles, and removed non-instrumentable selections. Expanded gen/test smoke tests and profile checks. |
| 2026-12-20 | COMMON / RELEASE | verified | Published [silvermont-2026.12.20](https://github.com/mittar/webtunnel-silvermont/releases/tag/silvermont-2026.12.20) with optimized locality settings (24/6/250/1), zero PGO coverage mismatches and build logs for all three variants. |
| 2026-12-19 | COMMON / BUILD / METADATA | implemented | Added configurable Tor growth limits (24/6) and locality cloning cutoff (250), with locality remaining opt-in. Updated image labels and documentation. |
| 2026-12-19 | Alpha / Beta | verified | Published both images with updated upstream commits. Digests: Alpha `f775e2f9ded9`, Beta `09cf64fc0c6f`. |
| 2026-12-19 | PGO / TOOLS / DOCS | fixed | Unified workspace selection in stats.py, mergepgo.py and normpgo.py; removed automatic Synology volume detection. |
| 2026-12-19 | PGO / TOOLS / DOCS | fixed | Default mergepgo.py workspace to the repository root regardless of the current directory. |
| 2026-12-19 | PGO / TOOLS / DOCS | fixed | Separated test and gen ZIP inputs, rejected ambiguous or conflicting variants, removed TAR input support and fixed the worker script path in stats.py. |
| 2026-12-19 | PGO / TOOLS / DOCS | fixed | Simplified stats.py paths and variant selection; made optional diagnostics non-fatal and removed the export fallback. |
| 2026-12-19 | COMMON / PGO / DOCS | implemented | Documented validated source revisions and toolchain metadata for public PGO archives. |
| 2026-12-19 | PGO / TOOLS / DOCS | fixed | Enabled stats.py analysis from the repository root and arbitrary workspaces. |
| 2026-12-19 | COMMON / DOCS | implemented | Added optional /tmp tmpfs to Compose examples. |
| 2026-12-19 | COMMON / DOCS | implemented | Aligned release build examples, metadata documentation and PGO workflow instructions. |
| 2026-12-19 | Silvermont / PGO | implemented | Removed the obsolete Tor PGO archive. |
| 2026-12-19 | Beta / Silvermont / BUILD | implemented | Preserve upstream Tor version strings across all builds. |
| 2026-12-19 | COMMON / PGO / DOCS | implemented | Relocated public PGO archives to variant directories. |
| 2026-12-19 | Silvermont / DOCS | implemented | Standardized the local Silvermont image tag to `silvermont:stable`. |
| 2026-12-19 | Silvermont / BUILD / DOCS | implemented | Renamed `Dockerfile.beta.stable` to `Dockerfile.silvermont.stable`. |
| 2026-12-18 | COMMON / BUILD / PGO | implemented | Separated Alpha, Beta and Silvermont PGO inputs into variant directories. |
| 2026-12-18 | COMMON / BUILD / DOCS | implemented | Unified Alpha and Beta full-PGO builds under test naming. |
| 2026-12-18 | PGO / TOOLS | implemented | Extended `sanitizepgo.py` to Go pprof and retained ZIP entry attributes; renamed `merge.py` to `mergepgo.py` and removed `merge.ps1`. |
| 2026-12-18 | COMMON / DOCS | implemented | Documented isolated Docker bridge networking support. |
| 2026-12-18 | COMMON / RUNTIME | fixed | Standardized AES-NI and PCLMULQDQ runtime checks across all builds. |
| 2026-12-18 | Alpha / PGO / TOOLS | experimental | Added selective glibc network and math PGO and updated profile tools for the optional eighth module. |
| 2026-12-18 | Silvermont / RUNTIME | fixed | Removed obsolete bridge-line helper. Use Tor's native `bridgelines` file. |
| 2026-12-17 | PGO / TOOLS | implemented | Added cross-platform `merge.py`, validated on Windows and Synology. Restricted GCDA scanning to supported modules in `merge.py` and `normpgo.py`. |
| 2026-12-17 | COMMON / RUNTIME / SECURITY | fixed | Standardized runtime UID/GID to `101:65538` to avoid the Synology GID collision. Migrated gen builds to Debian trixie-slim. |
| 2026-12-17 | COMMON / BUILD / SECURITY | implemented | Added official Go archive SHA256 verification. |
| 2026-12-17 | Beta / gen / PGO | implemented | Aligned Tor source commit with Beta export. |
| 2026-12-17 | COMMON / DOCS / TOOLS | implemented | Updated build documentation, staged image metadata updates and specified LF line endings for PowerShell scripts. |
| 2026-12-17 | Silvermont / PGO | implemented | Refreshed public sanitized and run-normalized Tor PGO profiles without `sum_max` overflow. |
| 2026-12-17 | COMMON / BUILD / SECURITY | implemented | Enabled Tor memory hardening (`MEMORY_HARDENING=1`) by default. LTO locality remains opt-in due to high compilation memory requirements. |
| 2026-12-17 | PGO | implemented | Extended `merge.ps1` to merge compatible Tor functions alongside libraries. Validated both targets. |
| 2026-12-17 | COMMON / PGO | temporary | Partial PGO profile mismatches following hardening and optimization changes. Profile regeneration pending. |
| 2026-12-16 | COMMON / BUILD / SECURITY | implemented | Added register clearing, NULL-check retention, Tor IPA-PTA, XZ unroll-and-jam disablement and configurable Tor build jobs. |
| 2026-12-16 | COMMON / BUILD / LTO | experimental | Added opt-in Tor LTO locality (`LOCALITY=1`) for final builds only; disabled by default. |
| 2026-12-16 | COMMON / BUILD / SECURITY | experimental | Added opt-in Tor bounds and object-size trap checks (`MEMORY_HARDENING=1`); disabled by default for now. |
| 2026-12-16 | Silvermont / BUILD | implemented | Standardized automatic selection of the latest stable dependency releases, including the maintained glibc release branch. Tor pin unchanged. |
| 2026-12-16 | COMMON / BUILD / AUDIT / TOOLS | fixed | Improved compiler/linker audits: command parsing, object classification, ordered flags and provenance. Extended `stats.py` reports and test → export selection with `--input` override. |
| 2026-12-16 | Silvermont / BUILD / LTO | implemented | Unified zlib-ng with the fixed Silvermont SIMD configuration and enforced LTO. Tor-only PGO and OpenSSL dispatch remain unchanged. |
| 2026-12-16 | COMMON / RUNTIME / BUILD | fixed | Bundled the build-toolchain `libgcc_s.so.1` with provenance, license, SHA-256 and runtime validation. Alpha export verification passed. |
| 2026-12-16 | Alpha / Beta / Silvermont / BUILD | fixed | Unified final Tor linking with gen using custom glibc. Replaced post-link `patchelf` with ELF interpreter and RPATH validation. |
| 2026-12-15 | COMMON / BUILD / AUDIT | implemented | Introduced report-only compiler/linker audits across five Dockerfiles, enabled by `PGO_GCOV_NOTES=1` or `PGO_OPT_RECORD=1`. |
| 2026-12-15 | Alpha / Beta / BUILD | implemented | Updated full-PGO pins: OpenSSL `f415f710da90`, glibc `99fe2488cf89`, Zstd `3df9f4d4bea2`. Silvermont and Tor pins unchanged. |
| 2026-12-15 | PGO / AUDIT / TOOLS | implemented | Extended `stats.py` with gen/test audit comparisons, linkage provenance and legacy-log support. Initial defaults: Alpha test, Beta export. |
| 2026-12-15 | COMMON / BUILD / METADATA | implemented | Added dependency version arguments and OCI labels across five Dockerfiles, with embedded build-log references. |
| 2026-12-15 | COMMON / BUILD | fixed | Enforced `apt-get update --error-on=any` across five Dockerfiles; retained APT cache mounts. |
| 2026-12-15 | Alpha / Beta / BUILD | implemented | Updated pinned dependency commits; Silvermont pins unchanged. PGO compatibility not yet verified. |
| 2026-12-15 | COMMON / BUILD / METADATA | implemented | Added `scripts/setlabels.ps1` for verified post-build metadata, with build-log references and license documentation. |
| 2026-12-15 | Silvermont / DOCS | implemented | Added a fresh-clone Silvermont guide covering public PGO profiles, testing, strict compatibility checks, validation and export. |
| 2026-12-15 | PGO | implemented | Published `scripts/sanitizepgo.py` for GCC 16.2 GCDA sanitization, retaining ARC, indirect calls and compatibility metadata. Original archives unchanged. |
| 2026-12-15 | Silvermont / PGO | implemented | Published 376 sanitized Tor GCDA files in `pgo/build-tor.zip`, retaining ARC and indirect-call profiles. Original profiles remain private. |
| 2026-12-15 | Silvermont / PGO / LTO | verified | Sanitized Tor PGO build: `.text` 5,906,876 → 5,905,852 B; ELF 9,549,496 → 9,545,664 B. Dynamic symbols (273), relocations (20,442), PIE and GCOV absence unchanged. |
| 2026-12-15 | COMMON / DOCS | implemented | Adopted MIT licensing for original project files (mittarovo); third-party licenses unchanged. |
| 2026-12-15 | PGO | implemented | Published `merge.ps1`, `normpgo.py` and `stats.py` with usage and safety documentation. |
| 2026-12-15 | PGO | implemented | Configurable `-WorkDir` for merging and `--targetdir` for standalone normalization, preserving existing defaults. |
| 2026-12-15 | PGO / GCC | verified | Upstream confirmation of [GCC Bug 129517](https://gcc.gnu.org/bugzilla/show_bug.cgi?id=129517) concerning 32-bit serialization of `sum_max`; no fix claimed. |
| 2026-12-15 | COMMON / BUILD | implemented | Added OCI metadata across five Dockerfiles: source references, CPU target, PGO/LTO and build metadata. |
| 2026-12-15 | Silvermont / BUILD | verified | OCI labels inspected successfully after a cached build without recompiling the build stages. |
| 2026-12-15 | DOCS | implemented | Updated README.md, PGO.md and BUILD.md for published helper scripts and OCI metadata. |
| 2026-12-14 | PGO | verified | Analysis of original and independently normalized Alpha and Beta PGO profiles, without merging the two profiles. |
| 2026-12-14 | PGO | implemented | `normpgo.py` estimates overflowed `sum_max`, normalizes `runs=1` and preserves nonzero ARC counters. Exact reconstruction is not guaranteed. |
| 2026-12-14 | PGO | verified | Normalized `sum_max`: Alpha 2,021,210,164 (47.06%), Beta 3,177,362,537 (73.98% of UINT32_MAX). No saturation; ARC counters are 64-bit. |
| 2026-12-14 | PGO | verified | Mapped functions using `.gcno`: `TO_OR_CIRCUIT`, CGO, POLYVAL and SipHash. Maximum ARC count is not necessarily call count or CPU time. |
| 2026-12-14 | Silvermont / PGO / LTO | verified | GCC 16.2.0-6 normalized Tor-only PGO: `.text` 5,906,428 → 5,906,876 B (+448 B); hot/cold partitioning and symbol sizes changed. Performance unmeasured. |
| 2026-12-14 | Silvermont / BUILD | verified | GCC 16.2.0-6 → -8: identical ELF section sizes and function addresses. Other toolchain/source changes prevent isolation; `.text` byte identity unverified. |
| 2026-12-14 | PGO | discussion | Investigated adaptive PGO normalization: minimum nonzero counters preserve coverage but rounding may overweight rare paths and disrupt flow. |
| 2026-12-13 | PGO | discussion | Investigated integer `gcov-tool merge` weights and fallback safeguards. A 1:1 merge sums counters rather than averaging. |
| 2026-12-13 | PGO | implemented | Workaround for overflow of the serialized 32-bit `sum_max`; normalization script `normpgo.py`. |
| 2026-12-13 | COMMON / LTO | verified | Removal of `-rdynamic`, substantial reduction in `.dynsym` and `.dynstr`; investigation of effects on optimization and symbolization. |
| 2026-12-13 | Silvermont | verified | Tor-only PGO: 376/376 profiles, no coverage mismatch, 31 tests PASS; `test_bt.sh` FAIL related to `-rdynamic` removal. |
| 2026-12-12 | PGO / LTO | implemented | Extended WPA/LTRANS, IPA, and optimization record diagnostics; `-save-temps`, `-flto-report`, `-fdump-ipa-all`, `-fdump-ipa-inline-optimized-missed`. |
| 2026-12-12 | BUILD | implemented | Moved `-fsave-optimization-record` from configure LDFLAGS to the final link step. |
| 2026-12-12 | Alpha / test | verified | Substantial ELF size reduction after removing `-rdynamic`; comparison of inlining and LTO before and after the change. |
| 2026-12-12 | PGO | verified | Analysis of OpenSSL source-location mismatches, distinguishing them from CFG/counter mismatches. |
| 2026-12-09 | Silvermont | verified | Tracked ELF sections: 15,035,705 → 13,520,185 B (−10.08%). Secondary undefined size metric: 9,119,548 → 7,669,820 B (−15.90%). |
| 2026-12-09 | PGO | verified | OpenSSL mismatches in `decoder_meth.c`, `x_req.c`, with different commits 7efe8619 and 6d005dd9. |
| 2026-12-09 | BUILD | discussion | Zstd: sequence collector reset and rejection of extreme FCS values. |
| 2026-12-08 | Silvermont | implemented | Optimization refactoring based on `-O2` and selected additional optimization passes (see table below). |
| 2026-12-07 | Alpha / test | verified | Tor main commit `70097778`. |
| 2026-12-07 | BUILD / PGO | discussion | Analysis of gperftools `getenv.cc` and PGO compatibility (source locations vs. actual mismatches); OpenSSL RSASSA-PSS and TLS. |
| 2026-12-04 | BUILD | discussion | Verification of glibc NPTL and multithreading support; investigation of parallel test execution (`GLIBC_TEST_JOBS`). |
| 2026-12-04 | BUILD | verified | glibc built with `-O2`, targeting Silvermont, without PGO/LTO, as recorded in the historical build analysis. |
| 2026-12-03 | Silvermont | implemented | Tor 0.4.9.18. |
| 2026-12-03 | BUILD | implemented | Commit tracking in `BUILD-INFO`, standardized test results PASS/FAIL/SKIP/NOT APPLICABLE; source preparation before compilation. |
| 2026-12-03 | BUILD | discussion | Investigated stable dependency branches, glibc tests and removal of ineffective `ldconfig`; implementation not fully verified. |
| 2026-12-03 | Alpha / test / PGO | verified | XZ mismatches between different gen and test commits. |
| 2026-12-01 | RUNTIME | implemented | Read-only root filesystem with separate writable configuration and log areas and persistent Tor data. |

### 2026-12-16 — Common optimization flags

| Component | Additional optimization flags on top of `-O2` |
|---|---|
| Tor | `-fsplit-paths`, `-ftree-partial-pre`, `-fipa-cp-clone`, `-fipa-pta` |
| OpenSSL | `-fgcse-after-reload`, `-fipa-cp-clone`, `-fsplit-paths`, `-ftree-partial-pre`, `-funswitch-loops`, `-fpredictive-commoning` |
| TCMalloc | `-ftree-partial-pre`, `-fsplit-paths` |
| zlib-ng, Zstd | `-fvect-cost-model=dynamic`, `-fpredictive-commoning`, `-fsplit-paths`, `-ftree-partial-pre` |
| XZ | `-fpredictive-commoning`, `-fsplit-paths`, `-ftree-partial-pre`, `-fno-loop-unroll-and-jam` |
| Libevent | `-fsplit-paths`, `-ftree-partial-pre` |
| glibc | `-ftree-partial-pre`, `-fsplit-paths`, `-fvect-cost-model=dynamic` |

Explicitly configured optimization flags. Upstream build systems may append or override flags: Tor adds stronger stack protection, Tor and Libevent use `-fno-strict-aliasing`, OpenSSL retains effective -O2, and glibc and Zstd use object-specific exceptions. Tor additionally enables PGO-driven optimizations. Effective flags are available in optional build audits.

Experimental Tor LTO locality (`-fipa-reorder-for-locality`) is enabled only with `LOCALITY=1` in final builds.

### 2026-12-16 — Security hardening flags

| Protection | Flag / configuration | Components |
|---|---|---|
| Stack protection | `-fstack-protector-strong` | All; Tor override and glibc exceptions |
| Extended stack protection | `-fstack-protector-all` | Tor (upstream) |
| Stack clash protection | `-fstack-clash-protection` | All |
| Fortified libc operations | `-D_FORTIFY_SOURCE=3` | All; glibc exceptions |
| Automatic variable initialization | `-ftrivial-auto-var-init=zero` | All |
| Register clearing | `-fzero-call-used-regs=used-gpr` | All except glibc |
| NULL-check retention | `-fno-delete-null-pointer-checks` | All except glibc |
| Format string diagnostics | `-Wformat -Werror=format-security` | All; non-fatal for glibc |
| Auto-init diagnostics | `-Wtrivial-auto-var-init` | All except glibc |
| Control-flow protection | `-fcf-protection=full` | Tor, OpenSSL |
| Position-independent executable | `-fPIE`, `-pie` | Tor |
| RELRO | `-Wl,-z,relro` | Tor, glibc; configured for OpenSSL |
| Immediate symbol binding | `-Wl,-z,now` | Tor, glibc; configured for OpenSSL |
| Non-executable stack | `-Wl,-z,noexecstack` | Tor; configured for OpenSSL |
| Assembler stack protection | `-Wa,--noexecstack` | OpenSSL, Zstd; glibc assembly |
| glibc stack protection | `--enable-stack-protector=strong` | glibc |
| glibc fortification | `--enable-fortify-source=3` | glibc |
| glibc immediate binding | `--enable-bind-now` | glibc |
| Memory access checks | `-fsanitize=bounds,object-size` + `-fsanitize-trap=bounds,object-size` | Tor (enabled by default) |

Hardening flags verified against build logs. Component-specific overrides and assembly exceptions apply. CET enforcement requires compatible hardware and OS support.

## 2026-11

| Date | Area | Status | Change / note |
|---|---|---|---|
| 2026-11-30 | COMMON | verified | WebTunnel server 0.0.7 verified across gen/test/stable/export in the recorded builds. |
| 2026-11-30 | RUNTIME | discussion | Minimization of writable runtime areas. |
| 2026-11-27 | Alpha / RUNTIME | discussion | Investigated read-only runtime with writable Tor state, PGO output, configuration and logs. |
| 2026-11-27 | PGO | verified | Analysis of incompatible Zstd profiles, particularly decompression. |
| 2026-11-25 | Silvermont | verified | NO-PGO/LTO snapshot: OpenSSL 4.1.0, Libevent 2.1.13, zlib-ng 1.3.1, XZ 5.8.4, Zstd 1.6.0, glibc 2.44. |
| 2026-11-25 | SECURITY | verified | Hardening: `_FORTIFY_SOURCE=3`, strong stack protector, stack clash protection, RELRO/NOW, noexecstack, `-ftrivial-auto-var-init=zero`; OpenSSL `-fcf-protection=full`. |
| 2026-11-25 | RUNTIME | verified | Validation of non-root execution with `cap_drop: ALL` and `no-new-privileges`. |
| 2026-11-24 | BUILD | discussion | Comparison with the upstream WebTunnel image: static Go build, repository-provided Tor versus custom-built Tor. |
| 2026-11-24 | BUILD | verified | Historical PGO flags: `-O3 -fprofile-use -fprofile-correction -march=silvermont -mtune=silvermont -maes -mpclmul -flto=auto -fno-plt -fomit-frame-pointer`. Verified OpenSSL runtime dispatch. |
| 2026-11-19 | Alpha / test | verified | Tor 0.5.0.0-alpha-dev, commit `427727a`. |
| 2026-11-19 | Beta / test | verified | Tor 0.4.9.17. |
| 2026-11-03 | BUILD / RUNTIME | discussion | Comparison of the custom Debian runtime with the upstream WebTunnel runtime. |

## 2026-10

| Date | Area | Status | Change / note |
|---|---|---|---|
| 2026-10-30 | PGO | verified | Merge analysis: global ARC overlap 94.87%; OpenSSL 630/631 merged; fallback for Zlib-ng 19/20, Zstd 20/22 in the recorded merge analysis. |
| 2026-10-20 | RUNTIME | discussion | Analysis of multiple `ServerTransportListenAddr` directives and address selection for a transport. |
| 2026-10-19 | Beta | verified | Tor 0.4.9.14, OpenSSL 4.0.3, Libevent 2.1.13, glibc 2.44. |
| 2026-10-19 | BUILD | discussion | Investigation of build diagnostics reliability and availability of `readelf`. |
| 2026-10-19 | RUNTIME | discussion | Conditional IPv6 listeners depending on IPv6 loopback availability. |
| 2026-10-10 | PGO | verified | gen → final sizes: Alpha 26.35 → 12.53 MB; Beta 26.37 → 12.51 MB; NO-PGO ~15.07 MB (historical metric). |
| 2026-10-09 | Beta / gen | verified | Historical snapshot: Tor 0.4.9.14, OpenSSL 4.2.0-dev, Libevent 2.2.2-alpha, GCC 16.2.0. |
| 2026-10-09 | BUILD | discussion | Zlib-ng `-O3`, PGO, Silvermont, native instructions, AES/PCLMUL, AVX2/AVX512 disabled; removal of LTO restrictions. |
| 2026-10-09 | BUILD | discussion | `-m8bit-idiv` for Tor/Libevent, static TCMalloc, Go 1.27.2. |

## 2026-09

| Date | Area | Status | Change / note |
|---|---|---|---|
| 2026-09-30 | BUILD | discussion | Reproducible source selection using shallow fetches of specific Git commits. |
| 2026-09-26 | COMMON | discussion | Static OpenSSL, TCMalloc, Libevent, zlib-ng, liblzma, Zstd and WebTunnel; dynamic custom glibc/loader only. |
| 2026-09-12 | Alpha / gen | verified | Historical snapshot: Tor `dcc0f150`, `-O3`, Silvermont, LTO, `-fno-plt`, `-fomit-frame-pointer`. |
| 2026-09-12 | PGO | discussion | Investigated persistent GCDA collection and `.o`/`.lo`-based filename mapping between gen and final. |
| 2026-09-12 | PGO | discussion | Separation of production training from `make check`; separate library profiles. |
| 2026-09-12 | BUILD | discussion | Go 1.27.1, `GOAMD64=v2`, `CGO_ENABLED=0`, `-trimpath`, `-ldflags="-s -w"`; Go PGO and TCMalloc. |

## Earlier improvements (undated)

Dates and applicable release channels are unconfirmed.

- OpenSSL 4.x / Tor TLS: original `?P-224` patch, followed by `enable-tls-deprecated-ec`, then transition to `no-tls-deprecated-ec` after the upstream Tor fix.
- Progressive trimming of OpenSSL algorithms and components unnecessary for Tor, while preserving required CPU dispatch.
- Static linking of custom libraries, separate debug symbols, runtime linkage and `DT_NEEDED` allowlist, Build ID and cryptographic instruction audit.
- ELF reports and automated comparison of sections, LTO symbols, and resulting builds.
- PGO: function ident, CFG/line checksum, ARC overlap checks and fallback for incompatible profiles; separate library profiles, followed by Tor-only PGO in stable.
- Runtime: removal of unnecessary `/tmp` tmpfs, minimization of runtime dependencies.

## Known limitations and ongoing development (2026-12-15)

- GCC 16.2.0-6/-8: matching section sizes and function addresses; `.text` byte identity unverified.
- Silvermont PGO normalization and sanitization lack Silvermont runtime benchmarks; ELF size is not performance.
- [GCC Bug 129517](https://gcc.gnu.org/bugzilla/show_bug.cgi?id=129517): 32-bit `sum_max` serialization; exact reconstruction unguaranteed.
- Profile compatibility must be checked after source changes; genuine CFG mismatches must not be masked.
