# Build and PGO helper scripts

Optional tools for the WebTunnel Silvermont build workflow. Use profiles from the matching gen builds. Stop profile collection before merging or normalizing. Keep original collected profiles, backups and diagnostic archives private. Use sanitized profile archives for public distribution.

All Python command examples use `python`. On Windows, use `py -3` if needed; on Linux / Synology, use `python3` if `python` is unavailable or does not refer to Python 3.

## mergepgo.py

Requires Python 3.7+, Docker with Linux containers, and network access to Debian repositories. Uses `debian:sid-slim`, GCC 16.2 and Python 3 inside the container. No external Python packages are required.

From `scripts/`:

```sh
python mergepgo.py --source beta --target alpha --ratio 1:1
python mergepgo.py --source alpha --target beta --ratio 1:3
python mergepgo.py --source alpha-old --target alpha --ratio 1:4 --allow-zero-arcs
python mergepgo.py --source beta --target silvermont --ratio 1:2
```

Example with an explicit Synology workspace:

```sh
python mergepgo.py --source beta --target alpha --ratio 1:1 --workdir /volume1/docker
```

The default workspace is the current working directory, or its parent when the directory is named `scripts` (case-insensitive). No Git metadata or Dockerfiles are required. From the workspace root, run `python scripts/mergepgo.py` with the same arguments when the script is in `scripts/`. Use `--workdir` to override the workspace; relative paths resolve against the current directory. Both `--source` and `--target` are required and refer to distinct, case-insensitive instance directory names containing `pgo/`. Custom instance names are supported (e.g. `alpha-old/pgo`).

The ratio is always source:target (default `1:1`); `--source alpha --target beta --ratio 1:3` gives Alpha 25% and Beta 75% of the weighted per-run mean for compatible counters. Both weights must be positive. Compatible Tor and library profiles are averaged per run; unmatched functions retain normalized target data. Output profiles use `runs=1`. For best results, merge profiles from identical source revisions, toolchains and build configurations. Merging across different versions may provide only partial coverage: only compatible functions are merged, and unmatched target data is retained. A successful merge does not imply full profile compatibility.

The seven required `build-*` modules must be present in both inputs; `build-glibc/` is optional. Compatible glibc profiles are averaged when present in both instances. Unmatched target glibc profiles are normalized and retained; source-only profiles are not added to the target. Independent glibc summary groups are kept separate. Both inputs are mounted read-only. Output is written to `PGO-Merged/<target>` (lowercase instance name) after successful validation with `gcov-dump-16`. On case-sensitive filesystems, existing `PGO-Merged/Alpha` and `PGO-Merged/Beta` directories are left untouched. Do not run older and newer script versions concurrently.

Linux uses Docker host networking. Windows retains the default Docker network. Failed container runs preserve staging data for diagnostics and leave previous successful output unchanged.

By default, positive ARC counts are preserved at a minimum of 1 after rounding. Optional `--allow-zero-arcs` uses ordinary nearest-integer rounding (0.5 rounds to 1); positive counts below 0.5 may become zero. This can remove rare execution paths from the profile. Other counter handling is unchanged.

Merge original, independent collected profiles rather than previously normalized or merged profiles to avoid additional rounding. Do not merge an older snapshot with a newer cumulative snapshot that already contains it unless intentionally favoring the older data. Validate the result with a real profile-use build.

## normpgo.py

Supports Linux, including Synology DSM. Requires Python 3.7+ and sufficient permissions to preserve file ownership. Stop the gen container before normalizing its profiles. Select `--instance alpha|beta|silvermont` or `--targetdir`; exactly one is required. The default workspace is the current working directory, or its parent when named `scripts` (case-insensitive). From `scripts/`:

```sh
python normpgo.py --instance alpha --test
python normpgo.py --instance alpha
python normpgo.py --instance alpha --allow-zero-arcs
```

The first command is a dry run; the other two modify local GCDA files, normalize counts to one run without merging, and create a backup beside the script. Supports GCC 16.2 GCDA only. Files already at `runs=1` are skipped. The optional `--allow-zero-arcs` uses the same ARC rounding policy as `mergepgo.py`; by default positive ARC counts remain at least 1. Recovery of wrapped `sum_max` is a lower-bound estimate, not exact reconstruction (see [GCC bug 129517](https://gcc.gnu.org/bugzilla/show_bug.cgi?id=129517)). The known Tor stack shares a recovery scope; glibc libc and math use separate scopes. Other `build-*` modules remain separate.

To normalize profiles in a different directory, including a Docker volume, specify the PGO directory directly. The directory must contain at least one GCDA file within a `build-*` module directory. Relative paths resolve against the current directory; absolute paths are supported.

```sh
python normpgo.py --targetdir /mnt/pgo --test
python normpgo.py --targetdir /mnt/pgo
```

Backups remain beside the script. No automatic Docker volume discovery is performed.

All existing `build-*` module directories are scanned recursively for GCDA files. No specific modules are required. Unrelated directories and ZIP archives are ignored.

To normalize local profile copies from the workspace root with scripts in `scripts/`:

```sh
python scripts/normpgo.py --instance alpha --test
python scripts/normpgo.py --instance alpha
python scripts/normpgo.py --instance beta --test
python scripts/normpgo.py --instance beta
python scripts/normpgo.py --instance silvermont --test
python scripts/normpgo.py --instance silvermont
```

## stats.py

Requires Python 3.10+; `orjson` is optional. Run from the repository root, `scripts/`, or another workspace containing the profile-use build-log ZIP.

For GCOV analysis, use gen logs built with `--build-arg PGO_GCOV_NOTES=1` and the matching GCDA input. For optimizer and LTO diagnostics, use test logs built with `--build-arg PGO_OPT_RECORD=1`. Production test logs without optimizer records are also supported.

Profile-use and gen build-log ZIPs are searched in the working directory and its matching variant subdirectory. The default workspace is the current working directory, or its parent when named `scripts` (case-insensitive). An explicit `--root` overrides this selection. No Git metadata or Dockerfiles are required. If multiple matching ZIPs are found, specify `--test` or `--gen` explicitly. GCDA defaults to the matching variant's `pgo/` directory if it contains GCDA files, otherwise `alpha/alphaPGO.zip`, `beta/betaPGO.zip` or `silvermont/silvermontPGO.zip`. Use `--pgo` for the exact saved test input if different; automatic selection does not prove identity. Select `alpha`, `beta`, `silvermont`, `--instance`, or infer the variant from a named `--test` or `--gen` ZIP. `--test` cannot be combined with an explicit variant. Explicit test and gen variant names must agree with each other and any explicit variant; conflicting filename and directory variants are rejected. A single available variant is inferred automatically. For Silvermont, the default profile-use ZIP is `silvermont-stable-build-logs.zip` (also accepts `silvermont-test-build-logs.zip`). test and gen inputs must be ZIP files; `--pgo` accepts a directory or ZIP.

```powershell
# From the repository root:
python scripts/stats.py alpha
python scripts/stats.py beta
python scripts/stats.py silvermont
python scripts/stats.py --test alpha/alpha-test-build-logs.zip --gen alpha/alpha-gen-build-logs.zip
# From scripts/:
python stats.py beta
```

Use `--test`, `--gen` and `--pgo` to specify alternative input paths. Relative input paths are resolved against the effective working directory (`--root`, or the default workspace). The script generates `alpha_pgo_statistics.zip`, `beta_pgo_statistics.zip` or `silvermont_pgo_statistics.zip`, including compiler diagnostics and available GCNO/GCDA counters, optimizer records and final Tor LTO/IPA dumps. It also retains original gen and test audit evidence and produces English CSV reports under `audit/` for compiler coverage, selected flag differences, exact command pairing and linker/library provenance, including separate link-time and runtime glibc evidence. Older logs without audit remain supported; gen/test comparison requires the current audit format on both sides. Generated reports and CSV headers are now in English; consumers of the previous Czech schema must update their parsing.

The audit is diagnostic, not a proof of complete compiler coverage or flag equivalence. The active component set is detected from the test input: eight for selective glibc PGO in all current variants, seven for older logs without glibc PGO. Missing optimizer records are reported as unavailable, not zero; missing automatic gen/GCDA inputs or gen notes skip GCOV analysis with a warning in the console and summary. Invalid explicit input paths and malformed diagnostic data remain errors. The script supports all three full-PGO variants. `--skip-profile-analysis` skips GCNO/GCDA analysis but does not skip available optimizer records. Keep the generated statistics and raw build evidence private if they contain local build or deployment details. Use `--help` for all options.

## sanitizepgo.py

Requires Python 3.7+ and uses only the Python standard library. Supports little-endian GCC 16.2 GCDA and symbolized Go pprof profiles stored in ZIP archives.

```powershell
python sanitizepgo.py build-tor.zip build-tor-public.zip
python sanitizepgo.py pgo.zip pgo-public.zip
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
python sanitizepgo.py pgo.zip pgo-public.zip --keep-time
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
- `io.github.mittar.tor.inline.unit.growth` and `io.github.mittar.tor.ipa.cp.unit.growth` from recorded growth limits; `io.github.mittar.tor.locality.size.cutoff` from recorded linker flags when locality is enabled.
- `io.github.mittar.tor.locality.cloning` from explicit recorded GCC cloning flags (`no`, `non_interposable`, or `maximal`). The combination `cloning=no` and GCC size cutoff `1` is recorded as Dockerfile cutoff `0`. Stale cutoff and cloning labels are removed when not supported by the current logs. Missing records in older builds are not replaced with assumed defaults.

Before updating the image, the script verifies source commit consistency, the Tor executable version and commit, and the SHA256 hash of the embedded build-log ZIP. It copies the embedded archive from a temporary, unstarted container using `docker cp` and calculates the hash on the Windows host using `Get-FileHash`. Temporary files and the container are removed. This supports both normal and minimal images without in-container `sha256sum`.

The script performs a metadata-only build under a temporary image tag, verifies the updated labels and unchanged RootFS layers, and only then replaces the specified local image tag. Temporary tags are cleaned up. The image ID may change. Other labels are inherited from the original image, except obsolete metadata labels removed by the script. The original image creation timestamp is preserved; `org.opencontainers.image.revision` is not inferred or changed.

Run the script before release tagging and TAR export. Do not continue the release workflow if verification fails. The script does not publish images to Docker Hub.

See [BUILD.md](../BUILD.md) for the complete release workflows.
