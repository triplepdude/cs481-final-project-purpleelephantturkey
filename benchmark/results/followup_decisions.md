**Follow-up 1 (decoy directory): decision rule.** share = median(decoy - empty) / median(same directory - empty), all differences paired by round. H1 (list scan) if share < 10%; H2 (total size) if share > 50%; mixed otherwise. Controls: each condition within about 5% of the empty directory.

| FS | phase | empty, us | decoy - empty, us | same - empty, us | initial N=16,000 - N=0, us | decoy vs. empty | same vs. empty | share | outcome |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| GrayFS | create | 44.33 | 1.00 | 480 | 480 | +2.3% | +1083.5% | 0.2% | H1 supported |
| GrayFS | read | 34.32 | -0.90 | 297 | 296 | -2.6% | +865.2% | -0.3% | H1 supported |
| GrayFS | unlink | 9.12 | -0.09 | 260 | 260 | -1.0% | +2854.2% | -0.0% | H1 supported |
| tmpfs | create | 6.34 | 0.06 | 0.04 | 0.01 | +0.9% | +0.7% | - | as predicted (both within 5%) |
| tmpfs | read | 1.64 | -0.04 | -0.03 | -0.06 | -2.6% | -1.9% | - | as predicted (both within 5%) |
| tmpfs | unlink | 1.75 | -0.07 | -0.03 | -0.04 | -4.0% | -1.9% | - | as predicted (both within 5%) |
| ext4 | create | 9.73 | 0.04 | 0.39 | 0.37 | +0.4% | +4.1% | - | as predicted (both within 5%) |
| ext4 | read | 1.83 | -0.03 | -0.04 | -0.06 | -1.8% | -2.1% | - | as predicted (both within 5%) |
| ext4 | unlink | 4.77 | -0.09 | 0.87 | 0.78 | -1.9% | +18.3% | - | outside 5% (largest change +18.3%) |

**Follow-up 2 (target position): decision rule.** control = head targets in a 4,000-entry directory; threshold = half of the initial experiment's median(N=12,000) - median(N=0). H1 (position) if |head(16,000) - control| <= 15% of control and tail - head >= threshold; H3 (whole list) if head(16,000) - control > threshold. Controls: |tail - head| < 5% of head. All differences paired by round.

| FS | phase | control, us | head(16,000) - control, us | tail - head, us | threshold, us | middle vs. initial N=6,000 | tail vs. initial N=12,000 | outcome |
|---|---|---:|---:|---:|---:|---:|---:|---|
| GrayFS | read | 33.47 | 0.15 (+0.4%) | 225 | 112 | -2.8% | -0.0% | H1 supported |
| GrayFS | unlink | 9.02 | 0.15 (+1.7%) | 188 | 93.86 | +0.8% | -0.0% | H1 supported |
| tmpfs | read | 1.64 | 0.00 (+0.1%) | 0.01 | - | +3.5% | +3.7% | as predicted (|tail - head| < 5% of head: 0.4%) |
| tmpfs | unlink | 1.77 | 0.01 (+0.3%) | -0.05 | - | +1.4% | +3.2% | as predicted (|tail - head| < 5% of head: 2.6%) |
| ext4 | read | 1.84 | -0.01 (-0.5%) | 0.04 | - | +5.2% | +4.2% | as predicted (|tail - head| < 5% of head: 2.3%) |
| ext4 | unlink | 4.76 | 0.25 (+5.3%) | 0.47 | - | -0.0% | +0.8% | outside 5% (9.3% of head) |

