# Beta PGO profiles

Archive: [betaPGO.zip](betaPGO.zip)

## Target source revisions

| Component | Version | Commit |
|---|---|---|
| Tor | 0.4.9.18 | `f4b87fa3a9c74c3e3aacc0dec8aae4be35445130` |
| OpenSSL | 4.1.2-dev | `d12a4b77d097938d72ac6d8ef4e3318d08fa51a5` |
| Libevent | 2.1.13-stable | `1cba0711cf0127686d53762736dfaf3f8d969dd6` |
| glibc | 2.44 | `f30fb2c1e9d4c5f469ea1d3fd84b30544dc6c434` |
| zlib-ng | 2.4.0 | `34be9f8f209e524af03f738234848ec054074bad` |
| XZ | 5.8.5 | `59fe283691c0d18793e3aad43cdf45ea700a3972` |
| Zstd | 1.6.0 | `916e8e70b33317d469a41ee837e47317807815c8` |
| gperftools | 2.19.3 | `f21715726a385adba7ce3a9db2df6e18b5b6bc5c` |
| WebTunnel | 0.0.7 | `11334a222c1beeb45759d436b7aef963a10600b2` |

## Profile metadata

- CPU target: Silvermont
- GCC: 16.2.0-9
- Go: 1.27.5
- GCDA files: 1176
- Go CPU profiles: 1 merged pprof
- Selective glibc PGO: enabled (48 GCDA files)
- GCDA mapping in release build: 1,176/1,176
- GCC coverage mismatches: 0 across all eight GCC-profiled components (`NO_MISMATCH=0`)
- Runtime/linkage validation: passed
- Public archive updated: 2026-12-31
- Release build validated: 2026-12-31 ([2026.12.31 release](https://github.com/mittar/webtunnel-silvermont/releases/tag/silvermont-2026.12.31); source revision [`aca7ad1`](https://github.com/mittar/webtunnel-silvermont/commit/aca7ad1f796b3ab7bf851994f953386470b6863d))

These are target revisions, not a complete history of the original profile collection. Byte-for-byte identity of the public archive with the validated local inputs has not been established.
