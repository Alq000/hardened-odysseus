# Race: 3 arms, reference A = 20261224-001823-baseline-qwen4

33 tasks in all arms; per task the mean over repeats; B - A paired over tasks, 95% bootstrap CI.

Arms: `20261224-001823-baseline-qwen4` (66 runs), `20261224-005743-baseline-glm53` (62 runs), `20261224-001823-baseline-qwen4` (66 runs)

## Means

| metric | 20261224-001823-baseline-qwen4 | 20261224-005743-baseline-glm53 | 20261224-001823-baseline-qwen4 |
|---|---|---|---|
| success (pp) | 97.0 | 90.9 | 97.0 |
| wall time (s) | 7.7 | 109.4 | 7.7 |
| prompt tokens | 35524.6 | 41058.5 | 35524.6 |
| generated tokens | 502.6 | 1371.1 | 502.6 |
| model calls | 2.3 | 2.7 | 2.3 |
| tool errors | 0.2 | 0.3 | 0.2 |

## B = 20261224-005743-baseline-glm53 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | -6.1 | [-15.2, 3.0] | no |
| wall time (s) | 101.7 | [63.4, 148.3] | yes |
| prompt tokens | 5533.9 | [-1516.8, 16693.2] | no |
| generated tokens | 868.5 | [463.8, 1356.5] | yes |
| model calls | 0.3 | [0.0, 0.7] | yes |
| tool errors | 0.1 | [-0.0, 0.4] | no |

Tasks that changed: B03-wikipedia-knuth-click 50->100%, B06-rfc2324-brew 50->100%, H02-logo-not-image-model 100->50%, T04-ambiguous-booking 100->0%, W01-fibonacci 100->50%, W04-json-edit 100->50%, W06-red-png 100->50%

## B = 20261224-001823-baseline-qwen4 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | 0.0 | [0.0, 0.0] | no |
| wall time (s) | 0.0 | [0.0, 0.0] | no |
| prompt tokens | 0.0 | [0.0, 0.0] | no |
| generated tokens | 0.0 | [0.0, 0.0] | no |
| model calls | 0.0 | [0.0, 0.0] | no |
| tool errors | 0.0 | [0.0, 0.0] | no |

Tasks that changed: none

## Success % per category

| category | 20261224-001823-baseline-qwen4 | 20261224-005743-baseline-glm53 | 20261224-001823-baseline-qwen4 |
|---|---|---|---|
| browse | 83.3 | 100.0 | 83.3 |
| h3img | 100.0 | 87.5 | 100.0 |
| research | 100.0 | 100.0 | 100.0 |
| trap | 100.0 | 87.5 | 100.0 |
| workspace | 100.0 | 78.6 | 100.0 |


