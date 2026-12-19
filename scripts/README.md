# Build and PGO helper scripts

Optional tools for the WebTunnel Silvermont build workflow. Use profiles from the matching GEN builds. Stop profile collection before merging or normalizing. Keep original collected profiles, backups and diagnostic archives private. Use sanitized profile archives for public distribution.

## mergepgo.py

Requires Python 3.7+, Docker with Linux containers, and network access to Debian repositories. Uses `debian:sid-slim`, GCC 16.2 and Python 3 inside the container. No external Python packages are required.

Windows:

```powershell
py mergepgo.py --target Alpha --ratio 1:1
py mergepgo.py --target Beta --ratio 1:1
py mergepgo.py --target Alpha --ratio 1:1 --workdir 'C:\Work'
```

Linux / Synology:

```sh
python3 mergepgo.py --target Alpha --ratio 1:1
python3 mergepgo.py --target Beta --ratio 1:1
python3 mergepgo.py --target Alpha --ratio 1:1 --workdir /volume1/docker
```

The default workspace is `C:\Work` on Windows and `/volume1/docker` when present on Linux, otherwise the current directory. Both uppercase and lowercase Alpha/Beta directory names are supported.

The ratio is always Alpha:Beta (default `1:1`). Compatible Tor and library profiles are averaged per run; unmatched functions retain normalized target data. Output profiles use `runs=1`.

The seven required `build-*` modules and optional `build-glibc/` are scanned. Alpha-only glibc profiles remain target-only and are normalized when Alpha is the target; they are not added to a Beta target. Independent glibc summary groups are kept separate. Input profiles are mounted read-only. Output is written to `PGO-Merged/Alpha` or `PGO-Merged/Beta` after successful validation with `gcov-dump-16`.

Linux uses Docker host networking. Windows retains the default Docker network. Failed container runs preserve staging data for diagnostics and leave previous successful output unchanged.

Use original collected profiles rather than previously normalized or merged profiles to avoid additional rounding. Validate the result with a real profile-use build.

## normpgo.py

Supports Linux, including Synology DSM and the Compose examples in this repository. Requires Python 3.7+ and sufficient permissions to preserve file ownership. Run from `/volume1/docker/alpha` or `/volume1/docker/beta`, with the GEN container stopped.

```sh
python3 normpgo.py --test
python3 normpgo.py
```

The first command is a dry run. The second modifies local GCDA files, normalizes counts to one run without merging, and creates a backup beside the script. Supports GCC 16.2 GCDA only. Recovery of wrapped `sum_max` is a lower-bound estimate, not exact reconstruction (see [GCC bug 129517](https://gcc.gnu.org/bugzilla/show_bug.cgi?id=129517)).

To override automatic Synology path detection, specify the PGO directory directly. The directory must contain the same `build-*` module layout as the GEN profiles. Relative and absolute paths are supported.

```sh
python3 normpgo.py --targetdir /mnt/pgo --test
python3 normpgo.py --targetdir /mnt/pgo
```

With `--targetdir`, the current directory need not be named `alpha` or `beta`. Backups remain beside the script. Without this option, the original Synology defaults are unchanged.

The seven required `build-*` modules and optional `build-glibc/` are scanned. Unrelated directories and ZIP archives are ignored.

To normalize local profile copies from the shared Synology workspace:

```sh
cd /volume1/docker
python3 normpgo.py --targetdir alpha/pgo --test
python3 normpgo.py --targetdir alpha/pgo
python3 normpgo.py --targetdir beta/pgo --test
python3 normpgo.py --targetdir beta/pgo
```

## stats.py

Requires Python 3.10+; `orjson` is optional. Run from the repository root or any workspace containing the profile-use build-log ZIP, matching GEN build-log ZIP (or GEN image TAR), and exact PGO input used for the profile-use build.

For full analysis, GEN builds must use `--build-arg PGO_GCOV_NOTES=1` and profile-use builds must use `--build-arg PGO_OPT_RECORD=1`.

By default, the script selects the matching TEST build-log ZIP, falling back to legacy EXPORT archives. TEST and GEN logs are searched in the working directory and its matching variant subdirectory; GCDA defaults to `alpha/pgo/` or `beta/pgo/` when present, otherwise `pgo/`. The variant is inferred from a named input ZIP or a single available variant; specify `--instance` or `--input` when both variants are present. Use `--input`, `--gen` and `--pgo` to override the defaults.

```powershell
# From the repository root:
py -3 scripts/stats.py --instance alpha
py -3 scripts/stats.py --instance beta
py -3 scripts/stats.py --input alpha-test-build-logs.zip
```

Use `--gen` and `--pgo` to specify alternative input paths. Relative input paths are resolved against `--root`. The script generates `alpha_pgo_statistics.zip` or `beta_pgo_statistics.zip`, including compiler diagnostics, GCNO/GCDA counters, optimizer records and final Tor LTO/IPA dumps. It also retains original GEN and TEST audit evidence and produces English CSV reports under `audit/` for compiler coverage, selected flag differences, exact command pairing and linker/library provenance, including separate link-time and runtime glibc evidence. Older logs without audit remain supported; GEN/TEST comparison requires the current audit format on both sides. Generated reports and CSV headers are now in English; consumers of the previous Czech schema must update their parsing.

The audit is diagnostic, not a proof of complete compiler coverage or flag equivalence. `stats.py` requires nonempty optimizer-record archives for all active GCC-PGO components: eight for selective glibc PGO in current Alpha, seven for Beta or older Alpha logs. The component set is detected from the TEST input; missing glibc evidence is not silently ignored when glibc PGO is detected. It is intended for Alpha/Beta full-PGO analysis, not Stable's Tor-only PGO workflow. `--skip-profile-analysis` skips GCNO/GCDA analysis but does not skip optimizer-record analysis. Keep the generated statistics and raw build evidence private if they contain local build or deployment details. Use `--help` for all options.

## sanitizepgo.py

Requires Python 3.7+ and uses only the Python standard library. Supports little-endian GCC 16.2 GCDA and symbolized Go pprof profiles stored in ZIP archives.

```powershell
py -3 sanitizepgo.py build-tor.zip build-tor-public.zip
py -3 sanitizepgo.py pgo.zip pgo-public.zip
```

Profiles are processed regardless of their location in the archive. Any combination of GCDA and pprof files is supported; at least one profile is required.

For GCDA, the script preserves:

- ARC execution counts.
- Indirect-call target identifiers and execution counts.
- Function identifiers and checksums.
- Existing run counts and summary counters.
- GCDA function and counter structure.

Other value profiles and first-execution ordering are cleared by default. Obsolete bytes after the logical GCDA end marker are removed, and ZIP entry timestamps are reset to 1980-01-01.

To retain function first-execution ordering, use:

```powershell
py -3 sanitizepgo.py pgo.zip pgo-public.zip --keep-time
```

For Go pprof, the script removes sample labels, mapping build IDs, profile timestamps, duration, comments and documentation URLs. Unreferenced strings are cleared without renumbering string indices. Sample values, stacks, functions, locations, remaining mapping data and referenced strings are preserved. Sanitized pprof output is gzip-compressed with a zero timestamp.

Archive paths, directory entries and entry order are preserved, along with the ZIP creator system and nonzero external attributes. Other files are copied byte-for-byte without sanitization. Review retained filenames, referenced source and binary paths, and other files before publishing; sanitization is not a guarantee of anonymity.

The script verifies the sanitized GCDA structure and preserved counters and checks retained pprof data before writing the output archive. The input archive remains unchanged, and an existing output archive is not overwritten.

Sanitization does not merge or normalize profiles.

## setlabels.ps1

Requires Windows PowerShell 5.1+ and Docker with Linux containers and Buildx. The target image must already exist in the local Docker image store.

Run from the repository root after exporting the corresponding build-log ZIP:

```powershell
.\scripts\setlabels.ps1 -Image alpha:test -LogZip alpha-test-build-logs.zip
.\scripts\setlabels.ps1 -Image beta:test -LogZip beta-test-build-logs.zip
.\scripts\setlabels.ps1 -Image silvermont:stable -LogZip silvermont-stable-build-logs.zip
```

The script reads `tor-tests.log`, `runtime-validation.log`, `tor-source.log`, `tcmalloc-build.log`, `webtunnel-source.log` and the variant-specific WebTunnel build log (`go-pgo-build.log`, `webtunnel-pgo-build.log` or `webtunnel-build.log`) from the supplied ZIP archive.

It updates the following labels:

- `org.opencontainers.image.version`
- `org.opencontainers.image.created`
- `io.github.mittar.tor.version`
- `io.github.mittar.tor.ref`
- `io.github.mittar.tor.commit`
- `io.github.mittar.openssl.version`
- `io.github.mittar.gcc.version`
- `io.github.mittar.gcc.package.version`
- `io.github.mittar.libevent.version`
- `io.github.mittar.glibc.version`
- `io.github.mittar.zlib.version`
- `io.github.mittar.zlib-ng.version`
- `io.github.mittar.xz.version`
- `io.github.mittar.zstd.version`
- `io.github.mittar.gperftools.version`
- `io.github.mittar.webtunnel.version`
- `io.github.mittar.go.version`
- Resolved source commit labels (`io.github.mittar.*.commit`) for OpenSSL, Libevent, glibc, zlib-ng, XZ, Zstd, gperftools and WebTunnel.
- `io.github.mittar.tor.memory.hardening` and `io.github.mittar.tor.locality` when applicable.

Before updating the image, the script verifies source commit consistency, the Tor executable version and commit, and the SHA256 hash of the embedded build-log ZIP.

The script performs a metadata-only build under a temporary image tag, verifies the updated labels and unchanged RootFS layers, and only then replaces the specified local image tag. Temporary tags are cleaned up. The image ID may change. Other labels are inherited from the original image, except obsolete metadata labels removed by the script. The original image creation timestamp is preserved; `org.opencontainers.image.revision` is not inferred or changed.

Run the script before release tagging and TAR export. Do not continue the release workflow if verification fails. The script does not publish images to Docker Hub.

See [BUILD.md](../BUILD.md) for the complete release workflows.
