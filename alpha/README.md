# Alpha PGO profiles

Archive: [alphaPGO.zip](alphaPGO.zip)

## Target source revisions

| Component | Version | Commit |
|---|---|---|
| Tor | 0.5.0.0-alpha-dev | `7102877824d05ede173efa22c5dbe10e8109daf8` |
| OpenSSL | 4.2.0-dev | `f6db0d73f0dc49388fd006c0e906e43d99feaadc` |
| Libevent | 2.2.2-alpha | `d7e23b675629eab2fa8d3caa330c088209fee6f9` |
| glibc | 2.44.9000 | `41ce039d07e456539f83d86dd8e841841185dac8` |
| zlib-ng | 2.4.0 | `a77d3fdf14f01c9077e031e6a4088ba995c9837d` |
| XZ | 5.8.5 | `59fe283691c0d18793e3aad43cdf45ea700a3972` |
| Zstd | 1.6.0 | `9943ea1f2693dc150750b9b90ab728544431091d` |
| gperftools | 2.19.3 | `f12ca92f14c80935fbcee6a0159da366de314ee3` |
| WebTunnel | 0.0.7 | `11334a222c1beeb45759d436b7aef963a10600b2` |

## Profile metadata

- CPU target: Silvermont
- GCC: 16.2.0-9
- Go: 1.27.5
- GCDA files: 1187
- Go CPU profiles: 1 merged pprof
- Selective glibc PGO: enabled (48 GCDA files)
- GCDA mapping in release build: 1,187/1,187
- GCC coverage mismatches: 0 across all eight GCC-profiled components (`NO_MISMATCH=0`)
- Runtime/linkage validation: passed
- Public archive updated: 2026-12-31
- Release build validated: 2026-12-31 ([2026.12.31 release](https://github.com/mittar/webtunnel-silvermont/releases/tag/silvermont-2026.12.31); source revision [`aca7ad1`](https://github.com/mittar/webtunnel-silvermont/commit/aca7ad1f796b3ab7bf851994f953386470b6863d))

These are target revisions, not a complete history of the original profile collection. Byte-for-byte identity of the public archive with the validated local inputs has not been established.
