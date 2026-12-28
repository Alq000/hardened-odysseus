# KDA prefill checkpoints: A/B report

Arms in order: F1, K1, F2, K2, C1, F3, C2 (F = frac 0.7, K = + KDA checkpoints (vLLM scheduler as is), C = + checkpoints + aligned middle chunks (KDA_CKPT=2); both MAX_MODEL_LEN 245760, MAX_NUM_SEQS 1)

## Uncached prefill: TTFT (s), median of 3, with the hottest GPU's temperature

### sweep-cool

| ~tokens | F1 TTFT | F1 tok/s | F1 °C | K1 TTFT | K1 tok/s | K1 °C | F2 TTFT | F2 tok/s | F2 °C | K2 TTFT | K2 tok/s | K2 °C | C1 TTFT | C1 tok/s | C1 °C | F3 TTFT | F3 tok/s | F3 °C | C2 TTFT | C2 tok/s | C2 °C |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1000 | 3.48 | 295 | 66 | 3.74 | 275 | 70 | 3.77 | 272 | 70 | 3.74 | 275 | 68 | 3.74 | 274 | 69 | 3.72 | 276 | 71 | 3.86 | 266 | 71 |
| 2000 | 7.06 | 333 | 71 | 4.38 | 537 | 73 | 7.54 | 311 | 72 | 4.39 | 535 | 71 | 4.38 | 537 | 72 | 7.54 | 312 | 73 | 4.51 | 521 | 73 |
| 6500 | 9.38 | 743 | 75 | 6.72 | 1036 | 76 | 9.83 | 709 | 75 | 6.73 | 1036 | 77 | 6.72 | 1036 | 76 | 9.78 | 713 | 75 | 6.90 | 1010 | 77 |
| 13500 | 15.78 | 881 | 75 | 16.51 | 842 | 78 | 16.45 | 845 | 76 | 16.56 | 840 | 78 | 13.44 | 1034 | 78 | 16.38 | 848 | 78 | 13.87 | 1002 | 78 |
| 27500 | 28.52 | 973 | 78 | 35.95 | 772 | 79 | 29.65 | 936 | 79 | 35.94 | 772 | 79 | 26.80 | 1036 | 80 | 29.57 | 939 | 80 | 27.61 | 1005 | 80 |
| 55000 | 57.08 | 972 | 80 | 67.92 | 817 | 80 | 59.20 | 937 | 81 | 68.00 | 816 | 79 | 56.30 | 985 | 81 | 58.98 | 941 | 81 | 58.15 | 954 | 81 |

- F1: TTFT ≈ 2.98 s + tokens / 1039 tok/s (linear fit over all sizes)
- K1: TTFT ≈ 0.80 s + tokens / 825 tok/s (linear fit over all sizes)
- F2: TTFT ≈ 3.26 s + tokens / 1005 tok/s (linear fit over all sizes)
- K2: TTFT ≈ 0.83 s + tokens / 824 tok/s (linear fit over all sizes)
- C1: TTFT ≈ 1.08 s + tokens / 1024 tok/s (linear fit over all sizes)
- F3: TTFT ≈ 3.23 s + tokens / 1007 tok/s (linear fit over all sizes)
- C2: TTFT ≈ 1.08 s + tokens / 993 tok/s (linear fit over all sizes)

### sweep-hot

| ~tokens | F1 TTFT | F1 tok/s | F1 °C | K1 TTFT | K1 tok/s | K1 °C | F2 TTFT | F2 tok/s | F2 °C | K2 TTFT | K2 tok/s | K2 °C | C1 TTFT | C1 tok/s | C1 °C | F3 TTFT | F3 tok/s | F3 °C | C2 TTFT | C2 tok/s | C2 °C |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1000 | 3.67 | 279 | 74 | 3.75 | 273 | 77 | 3.75 | 274 | 73 |  |  |  |  |  |  |  |  |  |  |  |  |
| 2000 | 7.39 | 318 | 75 | 4.39 | 535 | 75 | 7.58 | 310 | 74 |  |  |  |  |  |  |  |  |  |  |  |  |
| 6500 | 9.55 | 730 | 76 | 6.71 | 1039 | 79 | 9.81 | 710 | 76 |  |  |  |  |  |  |  |  |  |  |  |  |
| 13500 | 16.24 | 856 | 78 | 16.48 | 844 | 81 | 16.37 | 849 | 78 |  |  |  |  |  |  |  |  |  |  |  |  |
| 27500 | 29.29 | 948 | 81 | 35.82 | 775 | 81 | 29.65 | 936 | 81 |  |  |  |  |  |  |  |  |  |  |  |  |
| 55000 | 58.51 | 948 | 82 | 67.92 | 817 | 80 | 59.29 | 936 | 82 |  |  |  |  |  |  |  |  |  |  |  |  |

- F1: TTFT ≈ 3.13 s + tokens / 1014 tok/s (linear fit over all sizes)
- K1: TTFT ≈ 0.79 s + tokens / 825 tok/s (linear fit over all sizes)
- F2: TTFT ≈ 3.21 s + tokens / 1003 tok/s (linear fit over all sizes)

## Heat phase: repeated ~56K uncached prefills

| arm | n | tok/s first 3 | tok/s last 3 | GPU °C first→last | SM MHz first→last | thermal-slowdown share | corr(tok/s, °C) |
|---|---|---|---|---|---|---|---|
| F1 | 11 | 965 | 954 | 80→81 | 1850→1861 | 0.32 | -0.14 |
| K1 | 9 | 812 | 814 | 80→81 | 1859→1875 | 0.22 | +0.16 |
| F2 | 11 | 938 | 936 | 81→81 | 1861→1852 | 0.32 | -0.31 |
| K2 | 9 | 814 | 810 | 81→81 | 1861→1867 | 0.24 | -0.29 |

- F arms, all ~56K prefills (n=37): 78-82 °C, slope -6.2 tok/s per °C, corr -0.37, tok/s median 941
- K arms, all ~56K prefills (n=27): 78-82 °C, slope -1.2 tok/s per °C, corr -0.20, tok/s median 815

## Correctness: prompt logprobs (same text, uncached), mean |Δ logprob| per token

| pair | kind | text 1 (2149 tok) | text 2 (7096 tok) | text 3 (16833 tok) | max |Δ| | top-1 agree |
|---|---|---|---|---|---|---|
| F1-K1 | F vs K | 0.1253 | 0.1058 | 0.0968 | 2.76 | 98.79 % |
| F1-F2 | same setting (noise) | 0.1250 | 0.1053 | 0.0967 | 3.48 | 98.87 % |
| F1-C1 | F vs C | 0.1259 | 0.1078 | 0.0990 | 4.22 | 98.84 % |
| F1-F3 | same setting (noise) | 0.1232 | 0.1078 | 0.0980 | 4.49 | 98.79 % |
| F1-C2 | F vs C | 0.1285 | 0.1084 | 0.0978 | 3.54 | 98.82 % |
| K1-F2 | K vs F | 0.1001 | 0.1026 | 0.0971 | 4.01 | 98.86 % |
| K1-C1 | K vs C | 0.1250 | 0.1045 | 0.0994 | 5.24 | 98.78 % |
| K1-F3 | K vs F | 0.1211 | 0.1092 | 0.0989 | 3.91 | 98.78 % |
| K1-C2 | K vs C | 0.1175 | 0.1033 | 0.0977 | 3.25 | 98.70 % |
| F2-C1 | F vs C | 0.1198 | 0.1049 | 0.0989 | 4.31 | 98.79 % |
| F2-F3 | same setting (noise) | 0.1180 | 0.1045 | 0.0964 | 3.88 | 98.91 % |
| F2-C2 | F vs C | 0.1170 | 0.1062 | 0.0973 | 3.51 | 98.81 % |
| C1-F3 | C vs F | 0.1189 | 0.1080 | 0.0986 | 4.73 | 98.74 % |
| C1-C2 | same setting (noise) | 0.1094 | 0.1053 | 0.0994 | 4.27 | 98.82 % |
| F3-C2 | F vs C | 0.1164 | 0.1098 | 0.0982 | 3.90 | 98.74 % |

(top-1 agree = both arms put the real next token above / below p = 0.5 alike)

## Long-context retrieval (needles, reasoning_effort low, max_tokens 4000)

- C1: ~20K: 6/6, ~90K: 6/6
- F3: ~20K: 6/6, ~90K: 6/6
- C2: ~20K: 6/6, ~90K: 6/6

- F1: server load 176 s
- K1: server load 156 s
- F2: server load 161 s
- K2: server load 161 s
- C1: server load 166 s
- F3: server load 161 s
- C2: server load 171 s
