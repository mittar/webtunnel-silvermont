# Alpha PGO profiles

Archive: [alphaPGO.zip](alphaPGO.zip)

## Target source revisions

| Component | Version | Commit |
|---|---|---|
| Tor | 0.5.0.0-alpha-dev | `7102877824d05ede173efa22c5dbe10e8109daf8` |
| OpenSSL | 4.2.0-dev | `7c7d4fdd966d4b73fb65ca769f433797120854b3` |
| Libevent | 2.2.2-alpha | `d7e23b675629eab2fa8d3caa330c088209fee6f9` |
| glibc | 2.44.9000 | `ea6172db4f806d6ea0d055c68de8ef4f72fac898` |
| zlib-ng | 2.4.0 | `b9483588809b703783b1ebea6b42dcd89a542cb2` |
| XZ | 5.8.5 | `59fe283691c0d18793e3aad43cdf45ea700a3972` |
| Zstd | 1.6.0 | `9943ea1f2693dc150750b9b90ab728544431091d` |
| gperftools | 2.19.3 | `ce512cb00c7cf484235b32771349e2b33ac5c2c5` |
| WebTunnel | 0.0.7 | `11334a222c1beeb45759d436b7aef963a10600b2` |

## Profile metadata

- CPU target: Silvermont
- GCC: 16.2.0-9
- Go: 1.27.5
- GCDA files: 1187
- Go CPU profiles: 1 merged pprof
- Selective glibc PGO: enabled (48 GCDA files)
- GCNO/GCDA compatibility: 1,187/1,187 matched against GEN notes from 2026-12-26 (before the current glibc and zlib-ng pin updates)
- Profile-use build validation for the current target revisions: not verified

These are target revisions, not a complete history of the original profile collection.
