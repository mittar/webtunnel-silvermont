# Alpha PGO profiles

Archive: [alphaPGO.zip](alphaPGO.zip)

## Target source revisions

| Component | Version | Commit |
|---|---|---|
| Tor | 0.5.0.0-alpha-dev | `7102877824d05ede173efa22c5dbe10e8109daf8` |
| OpenSSL | 4.2.0-dev | `94d676faf9d5edf304e43899d835e6a57c4b4384` |
| Libevent | 2.2.2-alpha | `d7e23b675629eab2fa8d3caa330c088209fee6f9` |
| glibc | 2.44.9000 | `fe05cb2c56dc2c2977a11821c38d57773ed5de82` |
| zlib-ng | 2.4.0 | `a77d3fdf14f01c9077e031e6a4088ba995c9837d` |
| XZ | 5.8.5 | `59fe283691c0d18793e3aad43cdf45ea700a3972` |
| Zstd | 1.6.0 | `9943ea1f2693dc150750b9b90ab728544431091d` |
| gperftools | 2.19.3 | `f12ca92f14c80935fbcee6a0159da366de314ee3` |
| WebTunnel | 0.0.7 | `11334a222c1beeb45759d436b7aef963a10600b2` |

**PGO compatibility (2026-12-31):** Source pins have changed; the archive remains unchanged. Collect fresh matching profiles or temporarily build with `--build-arg NO_MISMATCH=1` and review diagnostics. This does not repair incompatible profiles.

## Profile metadata

- CPU target: Silvermont
- GCC: 16.2.0-9
- Go: 1.27.5
- GCDA files: 1187
- Go CPU profiles: 1 merged pprof
- Selective glibc PGO: enabled (48 GCDA files)
- GCNO/GCDA compatibility: 1,187/1,187 matched against GEN notes from 2026-12-26 (before the 2026-12-27 glibc and zlib-ng pin updates)
- Profile-use build validation for the current target revisions: not verified

These are target revisions, not a complete history of the original profile collection.
