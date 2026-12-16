# WebTunnel — CHANGELOG

History of custom, performance-optimized WebTunnel/Tor Docker images targeting Intel Silvermont.

**Last updated:** 2026-12-16. Historical entries date back to September 2026. Dates refer to recorded build changes, validation results, or development experiments, not necessarily publication dates on Docker Hub. A successful build or validation does not imply a public release. Historical measurements are retained with their original limitations.

## Docker images and release channels

| Channel | Docker Hub repository | Tor branch |
|---|---|---|
| ALPHA | [`mittarovo/webtunnel-alpha`](https://hub.docker.com/r/mittarovo/webtunnel-alpha) | `main` (development branch) |
| BETA | [`mittarovo/webtunnel-beta`](https://hub.docker.com/r/mittarovo/webtunnel-beta) | `maint-0.4.9` |
| STABLE | [`mittarovo/webtunnel-bridge`](https://hub.docker.com/r/mittarovo/webtunnel-bridge) | Stable releases; Tor-only PGO and LTO in December 2026 |

**Build terminology:** GEN = instrumented build; FINAL = final profile-guided build; TEST = development validation build; EXPORT = export build. PGO, LTO, BUILD, SECURITY, RUNTIME and COMMON identify cross-cutting changes.

**Entry status:** **fixed** = corrected a defect or incorrect behavior; **implemented** = introduced a feature, improvement or configuration change; **verified** = supported by recorded build output or analysis; **discussion** = development proposal, investigation or experiment without confirmed implementation; **undetermined** = date or exact channel not established.

## 2026-12

The 2026-12-14 normalization and GCC revision comparisons describe validated development builds; public release of these specific changes has not been confirmed.

| Date | Area | Status | Change / note |
|---|---|---|---|
| 2026-12-16 | COMMON / BUILD / AUDIT / TOOLS | fixed | Improved report-only compiler and linker audits across all five published Dockerfiles: recovered complete interleaved glibc commands, corrected shell-substitution parsing, separated test/support and detached-debug auxiliary objects, classified expected Tor stack-protector overrides, and expanded ordered ISA, optimization, linker, CMake and GCC/CRT/unwinder provenance evidence. Updated `scripts/stats.py` to compare recorded source revisions, distinguish glibc multiarch and test ISA, count unique captured objects and findings, preserve unmatched commands and prefer TEST logs over EXPORT logs for either instance (explicit `--input` overrides). Existing source pins, build flags and diagnostic controls are unchanged. |
| 2026-12-16 | STABLE / BUILD / LTO | implemented | Aligned zlib-ng with the fixed Silvermont SIMD configuration used by GEN, TEST and EXPORT: native architecture override (`-march=silvermont -maes -mpclmul`), runtime CPU dispatch disabled, SSSE3/SSE4.1/SSE4.2/PCLMULQDQ retained, AVX2/AVX512/AVX512VNNI/VPCLMULQDQ disabled. Added a check rejecting `-fno-lto` in zlib-ng compilation commands and updated build metadata. Stable dependency references, Tor-only PGO and OpenSSL CPU dispatch remain unchanged. Runtime performance has not been measured. |
| 2026-12-16 | COMMON / RUNTIME / BUILD | fixed | Replaced Tor's runtime fallback to the base-image GCC shared unwinder with the build-toolchain libgcc_s.so.1 under /opt/glibc/lib, preserving the system library. Added provenance, SHA-256, ELF and actual loader-path validation, plus the bundled unwinder license. Newer GCC unwinder major versions are permitted; Alpha EXPORT loading and SHA-256 were verified. |
| 2026-12-16 | ALPHA / BETA / STABLE / BUILD | fixed | Aligned final Tor linking with GEN by selecting custom glibc libraries and loader at link time. Replaced post-link `patchelf` rewriting with strict ELF interpreter and RPATH validation. GEN variants remain unchanged. |
| 2026-12-15 | COMMON / BUILD / AUDIT | implemented | Added report-only compiler/linker audits to all five Dockerfile variants: verbose build evidence, zlib-ng and Zstd compilation databases, compiler flag findings, final Tor link map and trace, static archive provenance, and separate link-time/runtime glibc evidence. GEN uses `PGO_GCOV_NOTES=1`; profile-use builds use `PGO_OPT_RECORD=1`. |
| 2026-12-15 | ALPHA / BETA / BUILD | implemented | Updated OpenSSL (`f415f710da90`), glibc (`99fe2488cf89`) and Zstd (`3df9f4d4bea2`) pinned commits in the four full-PGO Dockerfiles. Stable source references and Tor commits are unchanged by this update. Recheck profile compatibility after changing source revisions. |
| 2026-12-15 | PGO / AUDIT / TOOLS | implemented | Updated `scripts/stats.py` to preserve GEN/TEST audit evidence, compare selected flags with exact pairing and coverage reports, and distinguish static library and glibc link/runtime provenance. Generated reports are in English; Beta defaults to `beta-export-build-logs.zip`, while Alpha retains `alpha-test-build-logs.zip`. Older logs without audit remain supported. |
| 2026-12-15 | COMMON / BUILD / METADATA | implemented | Added version arguments and labels for Libevent, glibc, zlib-ng, XZ, Zstd, gperftools, WebTunnel and Go across all five Dockerfile variants, with default references to embedded build logs. Existing post-build metadata update behavior is unchanged. |
| 2026-12-15 | COMMON / BUILD | fixed | Enforced strict APT index updates using `apt-get update --error-on=any` across all five published Dockerfile variants. Existing APT cache mounts retained. |
| 2026-12-15 | ALPHA / BETA / BUILD | implemented | Updated pinned dependency source commits to the latest upstream revisions. Stable dependency references remain unchanged. PGO compatibility with the updated commits has not yet been verified. |
| 2026-12-15 | COMMON / BUILD / METADATA | implemented | Added `scripts/setlabels.ps1` for verified post-build Tor, OpenSSL and GCC metadata updates. Updated all five published Dockerfiles with default references to embedded build logs and bundled license documentation. Documented metadata updates before release tagging and export. |
| 2026-12-15 | STABLE / DOCS | implemented | Added a complete fresh-clone build guide for Stable, including environment checks, public PGO profile extraction, profile count verification, full rebuild with testing enabled and strict PGO compatibility checks, image validation and build-log export. |
| 2026-12-15 | PGO | implemented | Published `scripts/sanitizepgo.py` for GCC 16.2 GCDA archive sanitization, supporting Tor and any combination of supported library profiles. Preserves ARC and indirect-call profiles, function identifiers, checksums and summary counters while clearing other value profiles and first-execution ordering by default. Original archives remain unchanged. |
| 2026-12-15 | STABLE / PGO | implemented | Added public `pgo/build-tor.zip` with 376 sanitized Tor GCDA files; retained ARC and indirect-call profiles and cleared other value profiles and first-execution ordering. Original production profiles remain private. |
| 2026-12-15 | STABLE / PGO / LTO | verified | Recorded successful build with sanitized Tor profiles: `.text` 5,906,876 → 5,905,852 B (−1,024 B); ELF file 9,549,496 → 9,545,664 B (−3,832 B). Dynamic symbols (273), relocations (20,442), PIE and absence of GCOV symbols unchanged. Runtime performance equivalence has not been measured. |
| 2026-12-15 | COMMON / DOCS | implemented | Adopted the MIT License for original project files, with copyright attributed to mittarovo. Third-party component licenses remain unchanged. |
| 2026-12-15 | PGO | implemented | Published `merge.ps1`, `normpgo.py` and `stats.py` with usage and safety documentation. |
| 2026-12-15 | PGO | implemented | Configurable `-WorkDir` for merging and `--targetdir` for standalone normalization, preserving existing defaults. |
| 2026-12-15 | PGO / GCC | verified | Upstream confirmation of [GCC Bug 129517](https://gcc.gnu.org/bugzilla/show_bug.cgi?id=129517) concerning 32-bit serialization of `sum_max`; no fix claimed. |
| 2026-12-15 | COMMON / BUILD | implemented | OCI image metadata in all five published Dockerfile variants, including source references, CPU target, PGO/LTO configuration and optional build metadata. |
| 2026-12-15 | STABLE / BUILD | verified | OCI labels inspected successfully after a cached build without recompiling the build stages. |
| 2026-12-15 | DOCS | implemented | Updated README.md, PGO.md and BUILD.md for published helper scripts and OCI metadata. |
| 2026-12-14 | PGO | verified | Analysis of original and independently normalized Alpha and Beta PGO profiles, without merging the two profiles. |
| 2026-12-14 | PGO | implemented | `normpgo.py`: reconstruction of a lower bound for the overflowed `sum_max`, normalization to `runs=1`, preservation of nonzero ARC counters at a minimum of 1. Exact reconstruction of the historical sum of maxima is not guaranteed. |
| 2026-12-14 | PGO | verified | Normalized `sum_max` maxima: Alpha 2,021,210,164 (47.06% of UINT32_MAX), Beta 3,177,362,537 (73.98%). No saturation was reported; ARC counters are 64-bit. |
| 2026-12-14 | PGO | verified | Function mapping using `.gcno`: `TO_OR_CIRCUIT`, CGO, POLYVAL, SipHash, and others. The maximum ARC counter is not necessarily a call count or a measure of CPU time. |
| 2026-12-14 | STABLE / PGO / LTO | verified | Comparison of original and normalized Tor-only PGO using GCC 16.2.0-6: `.text` 5,906,428 → 5,906,876 B (+448 B); changes in hot/cold partitioning and some symbol sizes, including libraries without their own PGO. Actual performance was not measured. |
| 2026-12-14 | STABLE / BUILD | verified | Comparison of GCC 16.2.0-6 → -8 using the same normalized profile: identical ELF section sizes and function symbol addresses in the recorded comparison. Binutils, Python, and the glibc commit were also updated; the isolated effect of GCC cannot be established definitively. Byte-for-byte `.text` identity was not confirmed. |
| 2026-12-14 | PGO | discussion | Adaptive PGO: periodic normalization reduces the weight of historical training runs. A minimum of 1 preserves nonzero information but may relatively overweight rare paths and disrupt flow consistency through rounding. |
| 2026-12-13 | PGO | discussion | Investigation of integer weights for `gcov-tool merge` and safeguards against unintended counter multiplication during fallback. A 1:1 merge adds counters rather than calculating their arithmetic mean. |
| 2026-12-13 | PGO | implemented | Workaround for overflow of the serialized 32-bit `sum_max`; normalization script `normpgo.py`. |
| 2026-12-13 | COMMON / LTO | verified | Removal of `-rdynamic`, substantial reduction in `.dynsym` and `.dynstr`; investigation of effects on optimization and symbolization. |
| 2026-12-13 | STABLE | verified | Tor-only PGO, 376/376 profile files in the recorded build; no coverage mismatch; 31 tests PASS, `test_bt.sh` FAIL related to symbolization after removing `-rdynamic`. |
| 2026-12-12 | PGO / LTO | implemented | Extended WPA/LTRANS, IPA, and optimization record diagnostics; `-save-temps`, `-flto-report`, `-fdump-ipa-all`, `-fdump-ipa-inline-optimized-missed`. |
| 2026-12-12 | BUILD | implemented | Moved `-fsave-optimization-record` from configure LDFLAGS to the final link step. |
| 2026-12-12 | ALPHA / TEST | verified | Substantial ELF size reduction after removing `-rdynamic`; comparison of inlining and LTO before and after the change. |
| 2026-12-12 | PGO | verified | Analysis of OpenSSL source-location mismatches, distinguishing them from CFG/counter mismatches. |
| 2026-12-09 | STABLE | verified | Optimization flag refactoring: aggregate tracked ELF section sizes decreased from 15,035,705 to 13,520,185 B (−10.08%). A secondary size metric decreased from 9,119,548 to 7,669,820 B (−15.90%); the exact definition of that metric is not established in the historical record. Neither metric should be confused with later complete ELF file size measurements. |
| 2026-12-09 | PGO | verified | OpenSSL mismatches in `decoder_meth.c`, `x_req.c`, with different commits 7efe8619 and 6d005dd9. |
| 2026-12-09 | BUILD | discussion | Zstd: sequence collector reset and rejection of extreme FCS values. |
| 2026-12-08 | STABLE | implemented | Optimization refactoring based on `-O2` and selected additional optimization passes (see table below). |
| 2026-12-07 | ALPHA / TEST | verified | Tor main commit `70097778`. |
| 2026-12-07 | BUILD / PGO | discussion | Analysis of gperftools `getenv.cc` and PGO compatibility (source locations vs. actual mismatches); OpenSSL RSASSA-PSS and TLS. |
| 2026-12-04 | BUILD | discussion | Verification of glibc NPTL and multithreading support; investigation of parallel test execution (`GLIBC_TEST_JOBS`). |
| 2026-12-04 | BUILD | verified | glibc built with `-O2`, targeting Silvermont, without PGO/LTO, as recorded in the historical build analysis. |
| 2026-12-03 | STABLE | implemented | Tor 0.4.9.18. |
| 2026-12-03 | BUILD | implemented | Commit tracking in `BUILD-INFO`, standardized test results PASS/FAIL/SKIP/NOT APPLICABLE; source preparation before compilation. |
| 2026-12-03 | BUILD | discussion | Development work on tracking stable library branches, adjusting glibc tests, and removing an ineffective `ldconfig` invocation. Implementation details are not fully verified. |
| 2026-12-03 | ALPHA / TEST / PGO | verified | XZ mismatches between different GEN and TEST commits. |
| 2026-12-01 | RUNTIME | implemented | Read-only root filesystem with separate writable configuration and log areas and persistent Tor data. |

### 2026-12-08 — additional STABLE optimization flags

| Component | Additional passes on top of `-O2` |
|---|---|
| Tor | `-fsplit-paths`, `-fpartial-pre` |
| OpenSSL | `-fgcse-after-reload` |
| TCMalloc | `-fpartial-pre` |
| Zlib-ng, Zstd | Dynamic vector cost model, predictive commoning |
| XZ | Predictive commoning |
| Libevent | Split paths, partial PRE |
| glibc | Dynamic vector cost model |

Historical configuration snapshot; these flags are not necessarily identical to the current CFLAGS.

## 2026-11

| Date | Area | Status | Change / note |
|---|---|---|---|
| 2026-11-30 | COMMON | verified | WebTunnel server 0.0.7 verified across GEN/TEST/STABLE/EXPORT in the recorded builds. |
| 2026-11-30 | RUNTIME | discussion | Minimization of writable runtime areas. |
| 2026-11-27 | ALPHA / RUNTIME | discussion | Read-only root filesystem support (`read_only: true`); persistent Tor state and PGO output require writable storage. Configuration and logging require separate writable areas in this runtime configuration. |
| 2026-11-27 | PGO | verified | Analysis of incompatible Zstd profiles, particularly decompression. |
| 2026-11-25 | STABLE | verified | Historical snapshot: OpenSSL 4.1.0, Libevent 2.1.13, Zlib-ng 1.3.1, XZ 5.8.4, Zstd 1.6.0, glibc 2.44. NO-PGO build with LTO. |
| 2026-11-25 | SECURITY | verified | Hardening: `_FORTIFY_SOURCE=3`, strong stack protector, stack clash protection, RELRO/NOW, noexecstack, `-ftrivial-auto-var-init=zero`; OpenSSL `-fcf-protection=full`. |
| 2026-11-25 | RUNTIME | verified | Validation of non-root execution with `cap_drop: ALL` and `no-new-privileges`. |
| 2026-11-24 | BUILD | discussion | Comparison with the upstream WebTunnel image: static Go build, repository-provided Tor versus custom-built Tor. |
| 2026-11-24 | BUILD | verified | Historical PGO flags included `-O3 -fprofile-use -fprofile-correction -march=silvermont -mtune=silvermont -maes -mpclmul -flto=auto -fno-plt -fomit-frame-pointer`; verification of OpenSSL runtime CPU dispatch. |
| 2026-11-19 | ALPHA / TEST | verified | Tor 0.5.0.0-alpha-dev, commit `427727a`. |
| 2026-11-19 | BETA / TEST | verified | Tor 0.4.9.17. |
| 2026-11-03 | BUILD / RUNTIME | discussion | Comparison of the custom Debian runtime with the upstream WebTunnel runtime. |

## 2026-10

| Date | Area | Status | Change / note |
|---|---|---|---|
| 2026-10-30 | PGO | verified | Merge analysis: global ARC overlap 94.87%; OpenSSL 630/631 merged; fallback for Zlib-ng 19/20, Zstd 20/22 in the recorded merge analysis. |
| 2026-10-20 | RUNTIME | discussion | Analysis of multiple `ServerTransportListenAddr` directives and address selection for a transport. |
| 2026-10-19 | BETA | verified | Tor 0.4.9.14, OpenSSL 4.0.3, Libevent 2.1.13, glibc 2.44. |
| 2026-10-19 | BUILD | discussion | Investigation of build diagnostics reliability and availability of `readelf`. |
| 2026-10-19 | RUNTIME | discussion | Conditional IPv6 listeners depending on IPv6 loopback availability. |
| 2026-10-10 | PGO | verified | GEN → FINAL sizes: Alpha 26.35 → 12.53 MB; Beta 26.37 → 12.51 MB; NO-PGO approx. 15.07 MB. Metric as defined in the analysis at the time. |
| 2026-10-09 | BETA / GEN | verified | Historical snapshot: Tor 0.4.9.14, OpenSSL 4.2.0-dev, Libevent 2.2.2-alpha, GCC 16.2.0. |
| 2026-10-09 | BUILD | discussion | Zlib-ng `-O3`, PGO, Silvermont, native instructions, AES/PCLMUL, AVX2/AVX512 disabled; removal of LTO restrictions. |
| 2026-10-09 | BUILD | discussion | `-m8bit-idiv` for Tor/Libevent, static TCMalloc, Go 1.27.2. |

## 2026-09

| Date | Area | Status | Change / note |
|---|---|---|---|
| 2026-09-30 | BUILD | discussion | Reproducible source selection using shallow fetches of specific Git commits. |
| 2026-09-26 | COMMON | discussion | Requirement: OpenSSL, TCMalloc, Libevent, Zlib-ng, liblzma, and Zstd linked statically; only the custom glibc/loader linked dynamically; static WebTunnel Go binary. |
| 2026-09-12 | ALPHA / GEN | verified | Historical snapshot: Tor `dcc0f150`, `-O3`, Silvermont, LTO, `-fno-plt`, `-fomit-frame-pointer`. |
| 2026-09-12 | PGO | discussion | Persistent GCDA collection and GCC filename mapping based on `.o`/`.lo` objects between instrumented and final profile-guided builds. |
| 2026-09-12 | PGO | discussion | Separation of production training from `make check`; separate library profiles. |
| 2026-09-12 | BUILD | discussion | Go 1.27.1, `GOAMD64=v2`, `CGO_ENABLED=0`, `-trimpath`, `-ldflags="-s -w"`; Go PGO and TCMalloc. |

## Earlier improvements (undated)

The following improvements were recorded during development, but their exact dates or applicability to each release channel have not been established.

- OpenSSL 4.x / Tor TLS: original `?P-224` patch, followed by `enable-tls-deprecated-ec`, then transition to `no-tls-deprecated-ec` after the upstream Tor fix.
- Progressive trimming of OpenSSL algorithms and components unnecessary for Tor, while preserving required CPU dispatch.
- Static linking of custom libraries, separate debug symbols, runtime linkage and `DT_NEEDED` allowlist, Build ID and cryptographic instruction audit.
- ELF reports and automated comparison of sections, LTO symbols, and resulting builds.
- PGO: function ident, CFG/line checksum, ARC overlap checks and fallback for incompatible profiles; separate library profiles, followed by Tor-only PGO in STABLE.
- Runtime: removal of unnecessary `/tmp` tmpfs, minimization of runtime dependencies.

## Known limitations and ongoing development (2026-12-15)

- The GCC 16.2.0-6 and -8 builds have matching ELF section sizes and function symbol addresses; byte-for-byte `.text` identity remains unverified.
- Runtime performance of STABLE before and after PGO normalization has not been benchmarked on Silvermont; ELF size is not a performance measurement.
- The GCC 32-bit `sum_max` serialization limitation is tracked in [GCC Bug 129517](https://gcc.gnu.org/bugzilla/show_bug.cgi?id=129517) and remains subject to upstream changes; reconstruction of the original sum of maxima is not guaranteed to be exact.
- Profile compatibility must be checked after source changes; genuine CFG mismatches must not be masked.
