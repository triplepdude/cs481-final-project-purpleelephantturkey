**create + write 1 KiB + close**: mean latency per operation, us: median [IQR] (min-max)

| FS | 0 files in the timed dir | 16,000 files in a sibling dir | 16,000 files in the timed dir |
|---|---:|---:|---:|
| GrayFS | 44.3 [44.3-44.4] (44.1-44.7) | 45.3 [45.2-45.4] (45.0-45.7) | 525 [524-526] (523-526) |
| tmpfs | 6.3 [6.3-6.4] (5.9-6.5) | 6.4 [6.3-6.4] (6.2-6.5) | 6.4 [6.3-6.4] (5.9-6.7) |
| ext4 | 9.7 [9.7-9.8] (9.1-10.1) | 9.8 [9.7-9.8] (9.6-10.0) | 10.1 [10.1-10.2] (10.0-10.5) |

**open + read + close**: mean latency per operation, us: median [IQR] (min-max)

| FS | 0 files in the timed dir | 16,000 files in a sibling dir | 16,000 files in the timed dir |
|---|---:|---:|---:|
| GrayFS | 34.3 [34.3-34.4] (33.9-34.6) | 33.4 [33.3-33.5] (33.3-33.9) | 331 [330-332] (330-332) |
| tmpfs | 1.6 [1.6-1.7] (1.6-1.7) | 1.6 [1.6-1.6] (1.6-1.6) | 1.6 [1.6-1.6] (1.6-1.7) |
| ext4 | 1.8 [1.8-1.8] (1.8-1.9) | 1.8 [1.8-1.8] (1.8-1.8) | 1.8 [1.8-1.8] (1.8-1.8) |

**unlink**: mean latency per operation, us: median [IQR] (min-max)

| FS | 0 files in the timed dir | 16,000 files in a sibling dir | 16,000 files in the timed dir |
|---|---:|---:|---:|
| GrayFS | 9.1 [9.0-9.2] (9.0-9.2) | 9.0 [9.0-9.0] (8.9-9.2) | 269 [269-269] (269-270) |
| tmpfs | 1.8 [1.7-1.8] (1.7-2.0) | 1.7 [1.7-1.7] (1.6-2.0) | 1.7 [1.7-1.8] (1.6-2.0) |
| ext4 | 4.8 [4.8-4.8] (4.7-5.0) | 4.7 [4.7-4.7] (4.7-5.1) | 5.6 [5.6-5.8] (5.6-5.9) |

**Paired differences within each round** (us per operation; median (min-max))

| FS | phase | decoy - empty directory | same directory - empty directory | same directory - decoy | rounds |
|---|---|---:|---:|---:|---:|
| GrayFS | create | 1.001 (0.346 to 1.375) | 480.314 (478.894 to 481.873) | 479.325 (477.892 to 480.970) | 10 |
| GrayFS | read | -0.898 (-1.178 to -0.440) | 296.967 (295.373 to 298.468) | 297.860 (296.239 to 299.089) | 10 |
| GrayFS | unlink | -0.087 (-0.226 to 0.112) | 260.209 (259.662 to 261.299) | 260.278 (259.799 to 261.187) | 10 |
| tmpfs | create | 0.058 (-0.174 to 0.346) | 0.042 (-0.386 to 0.409) | 0.044 (-0.466 to 0.335) | 10 |
| tmpfs | read | -0.043 (-0.083 to -0.001) | -0.031 (-0.073 to 0.012) | -0.005 (-0.031 to 0.082) | 10 |
| tmpfs | unlink | -0.070 (-0.317 to 0.314) | -0.034 (-0.400 to 0.201) | 0.006 (-0.295 to 0.140) | 10 |
| ext4 | create | 0.043 (-0.431 to 0.611) | 0.395 (0.105 to 1.000) | 0.347 (0.226 to 0.836) | 10 |
| ext4 | read | -0.034 (-0.081 to -0.005) | -0.038 (-0.062 to -0.013) | -0.004 (-0.021 to 0.029) | 10 |
| ext4 | unlink | -0.092 (-0.326 to 0.347) | 0.873 (0.581 to 1.183) | 0.964 (0.542 to 1.276) | 10 |

No runs failed or were excluded.

