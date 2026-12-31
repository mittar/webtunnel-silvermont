# Beta PGO profiles

Archive: [betaPGO.zip](betaPGO.zip)

## Target source revisions

| Component | Version | Commit |
|---|---|---|
| Tor | 0.4.9.18 | `f4b87fa3a9c74c3e3aacc0dec8aae4be35445130` |
| OpenSSL | 4.1.2-dev | `5df74df7c7910a08a52cdb03e18ce8dee853429a` |
| Libevent | 2.1.13-stable | `1cba0711cf0127686d53762736dfaf3f8d969dd6` |
| glibc | 2.44 | `ac9a357efef1c82ab0fac2e06929fdf20e44b3af` |
| zlib-ng | 2.4.0 | `34be9f8f209e524af03f738234848ec054074bad` |
| XZ | 5.8.5 | `59fe283691c0d18793e3aad43cdf45ea700a3972` |
| Zstd | 1.6.0 | `916e8e70b33317d469a41ee837e47317807815c8` |
| gperftools | 2.19.3 | `f21715726a385adba7ce3a9db2df6e18b5b6bc5c` |
| WebTunnel | 0.0.7 | `11334a222c1beeb45759d436b7aef963a10600b2` |

**PGO compatibility (2026-12-31):** Source pins have changed; the archive remains unchanged. Collect fresh matching profiles or temporarily build with `--build-arg NO_MISMATCH=1` and review diagnostics. This does not repair incompatible profiles.

## Profile metadata

- CPU target: Silvermont
- GCC: 16.2.0-9
- Go: 1.27.5
- GCDA files: 1175
- Go CPU profiles: 1 merged pprof
- Selective glibc PGO: enabled (48 GCDA files)
- GCNO/GCDA compatibility: 1,175/1,175 matched against GEN notes from 2026-12-27
- Profile-use build validation with this archive: not verified

These are target revisions, not a complete history of the original profile collection. Byte-for-byte identity of the public archive with the validated local inputs has not been established.
