# Silvermont PGO profiles

Archive: [silvermontPGO.zip](silvermontPGO.zip)

## Target source revisions

| Component | Version | Commit |
|---|---|---|
| Tor | 0.4.9.18 | `f4b87fa3a9c74c3e3aacc0dec8aae4be35445130` |
| OpenSSL | 4.1.1 | `e6d19b7ea82019f3b12f1dc6c291e4d7bda36e39` |
| Libevent | 2.1.13-stable | `79ddfb460847999b807cba76d04e73891f29c6ee` |
| glibc | 2.44 | `ee48e27846ae649d15d995b2acd74449ee697138` |
| zlib-ng | 2.3.3 | `12731092979c6d07f42da27da673a9f6c7b13586` |
| XZ | 5.8.5 | `4ff438ec456af147cd881dc2e168c7d555ef5b51` |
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
- GCC profile merge: Silvermont/Beta 1:1, normalized to `runs=1`
- GCDA mapping in release build: 1,183/1,183
- GCC coverage mismatches: 0 across all eight GCC-profiled components (`NO_MISMATCH=0`)
- Runtime/linkage validation: passed
- Archive prepared: 2026-12-21
- Release build validated: 2026-12-31 ([2026.12.31 release](https://github.com/mittar/webtunnel-silvermont/releases/tag/silvermont-2026.12.31); source revision [`aca7ad1`](https://github.com/mittar/webtunnel-silvermont/commit/aca7ad1f796b3ab7bf851994f953386470b6863d))

These are target revisions, not a complete history of the original profile collection. Byte-for-byte identity of the public archive with the validated local inputs has not been established.
