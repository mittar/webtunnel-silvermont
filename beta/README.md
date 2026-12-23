# Beta PGO profiles

Archive: [betaPGO.zip](betaPGO.zip)

## Target source revisions

| Component | Version | Commit |
|---|---|---|
| Tor | 0.4.9.18 | `f4b87fa3a9c74c3e3aacc0dec8aae4be35445130` |
| OpenSSL | 4.1.2-dev | `ad4fb499de0a14a774c5f769062c24fbab24bf01` |
| Libevent | 2.1.13-stable | `1cba0711cf0127686d53762736dfaf3f8d969dd6` |
| glibc | 2.44 | `21db70be62061aceded28ef1aa62606fde934463` |
| zlib-ng | 2.3.3 | `12731092979c6d07f42da27da673a9f6c7b13586` |
| XZ | 5.8.5 | `59fe283691c0d18793e3aad43cdf45ea700a3972` |
| Zstd | 1.6.0 | `916e8e70b33317d469a41ee837e47317807815c8` |
| gperftools | 2.19.3 | `f21715726a385adba7ce3a9db2df6e18b5b6bc5c` |
| WebTunnel | 0.0.7 | `11334a222c1beeb45759d436b7aef963a10600b2` |

## Profile metadata

- CPU target: Silvermont
- GCC: 16.2.0-9
- Go: 1.27.5
- GCDA files: 1183
- Go CPU profiles: 1 merged pprof
- Selective glibc PGO: enabled (48 GCDA files)
- GCC coverage mismatches: 0 in the local profile-use build validated on 2026-12-23 (1,183 GCDA files)
- Runtime/linkage validation: passed; full test suites not run

These are target revisions, not a complete history of the original profile collection. Byte-for-byte identity of the public archive with the validated local inputs has not been established.
