**open + read + close** - mean latency per operation, us: median [IQR] (min-max)

| FS | N | head | middle | tail | tail - head (paired, median) |
|---|---:|---:|---:|---:|---:|
| GrayFS | 4,000 | 33.5 [33.4-33.5] (33.3-33.7) |  |  |  |
| GrayFS | 16,000 | 33.6 [33.5-33.7] (33.4-33.9) | 128 [127-128] (126-128) | 258 [258-258] (257-259) | 224.56 |
| tmpfs | 4,000 | 1.6 [1.6-1.7] (1.6-2.1) |  |  |  |
| tmpfs | 16,000 | 1.6 [1.6-1.7] (1.6-1.7) | 1.7 [1.7-1.7] (1.6-1.7) | 1.6 [1.6-1.7] (1.6-1.8) | 0.01 |
| ext4 | 4,000 | 1.8 [1.8-1.8] (1.8-1.9) |  |  |  |
| ext4 | 16,000 | 1.8 [1.8-1.8] (1.8-1.9) | 1.9 [1.9-1.9] (1.9-2.0) | 1.9 [1.9-1.9] (1.9-1.9) | 0.04 |

**unlink** - mean latency per operation, us: median [IQR] (min-max)

| FS | N | head | middle | tail | tail - head (paired, median) |
|---|---:|---:|---:|---:|---:|
| GrayFS | 4,000 | 9.0 [9.0-9.1] (8.9-9.1) |  |  |  |
| GrayFS | 16,000 | 9.2 [9.1-9.3] (9.0-9.8) | 60.1 [59.4-60.3] (58.3-60.7) | 197 [197-197] (196-198) | 187.66 |
| tmpfs | 4,000 | 1.8 [1.7-1.8] (1.7-2.1) |  |  |  |
| tmpfs | 16,000 | 1.8 [1.7-1.8] (1.7-2.1) | 1.7 [1.7-1.8] (1.7-2.1) | 1.8 [1.7-1.9] (1.7-2.0) | -0.05 |
| ext4 | 4,000 | 4.8 [4.7-5.0] (4.7-5.2) |  |  |  |
| ext4 | 16,000 | 5.0 [5.0-5.0] (5.0-5.4) | 5.2 [5.2-5.2] (5.1-5.4) | 5.5 [5.5-5.7] (5.4-5.8) | 0.47 |

**Slope of per-trial mean latency on the targets' mean list position** (ns per position; one OLS slope per round; median (min-max); exact sign test)

| FS | phase | N | slope ns/position: median (min-max) | rounds > 0 | sign-test p | tail - head, paired by round: median (min-max), us |
|---|---|---:|---:|---:|---:|---:|
| GrayFS | read | 16,000 | 18.71 (18.66 to 18.78) | 10/10 | 0.0020 | 224.56 (223.88 to 225.41) |
| GrayFS | unlink | 16,000 | 15.64 (15.56 to 15.71) | 10/10 | 0.0020 | 187.66 (186.75 to 188.48) |
| tmpfs | read | 16,000 | 0.00 (-0.00 to 0.01) | 7/10 | 0.3438 | 0.01 (-0.04 to 0.11) |
| tmpfs | unlink | 16,000 | -0.00 (-0.01 to 0.02) | 4/10 | 0.7539 | -0.05 (-0.15 to 0.27) |
| ext4 | read | 16,000 | 0.00 (0.00 to 0.01) | 10/10 | 0.0020 | 0.04 (0.01 to 0.07) |
| ext4 | unlink | 16,000 | 0.04 (0.01 to 0.07) | 10/10 | 0.0020 | 0.47 (0.13 to 0.80) |

**Same target positions, different directory size**: head targets (positions 0-3999) in a directory of 16,000 vs. 4,000 entries, paired by round (us per operation; median (min-max))

| FS | phase | head, N=4,000 | head, N=16,000 | difference |
|---|---|---:|---:|---:|
| GrayFS | read | 33.47 | 33.62 | 0.15 (-0.13 to 0.50) |
| GrayFS | unlink | 9.02 | 9.19 | 0.15 (0.02 to 0.86) |
| tmpfs | read | 1.64 | 1.64 | 0.00 (-0.50 to 0.03) |
| tmpfs | unlink | 1.77 | 1.77 | 0.01 (-0.13 to 0.20) |
| ext4 | read | 1.84 | 1.83 | -0.01 (-0.03 to 0.02) |
| ext4 | unlink | 4.76 | 5.01 | 0.25 (-0.11 to 0.29) |

No runs failed or were excluded.

