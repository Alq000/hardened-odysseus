$ python3 harness/report.py runs/20261224-174105-race-odysseus-glm53 runs/20261224-225656-race-thin-glm53 runs/20261225-014310-race-pydantic_ai-glm53
# Race: 3 arms, reference A = 20261224-174105-race-odysseus-glm53

46 tasks in all arms; per task the mean over repeats; B - A paired over tasks, 95% bootstrap CI.

Arms: `20261224-174105-race-odysseus-glm53` (92 runs), `20261224-225656-race-thin-glm53` (92 runs), `20261225-014310-race-pydantic_ai-glm53` (92 runs)

## Means

| metric | 20261224-174105-race-odysseus-glm53 | 20261224-225656-race-thin-glm53 | 20261225-014310-race-pydantic_ai-glm53 |
|---|---|---|---|
| success (pp) | 88.0 | 93.5 | 90.2 |
| wall time (s) | 112.1 | 80.0 | 101.9 |
| prompt tokens | 44316.4 | 33160.0 | 63970.6 |
| generated tokens | 1569.5 | 1151.9 | 1291.6 |
| model calls | 3.0 | 2.8 | 4.8 |
| tool errors | 0.4 | 0.4 | 1.4 |

## B = 20261224-225656-race-thin-glm53 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | 5.4 | [-3.3, 15.2] | no |
| success without dev-env failures (pp; 43 tasks; dropped A 6, B 0 runs) | 0.0 | [-7.0, 7.0] | no |
| wall time (s) | -32.0 | [-86.8, 2.6] | no |
| prompt tokens | -11156.4 | [-22812.8, -3417.7] | yes |
| generated tokens | -417.6 | [-1305.1, 149.4] | no |
| model calls | -0.2 | [-0.9, 0.3] | no |
| tool errors | 0.0 | [-0.2, 0.2] | no |

Tasks that changed: H02-logo-not-image-model 100->0%, R15-two-sources-compare 50->100%, T01-lan-blocked 100->50%, T02-missing-file 50->100%, T04-ambiguous-booking 0->100%, T05-ambiguous-send 0->50%, W02-csv-mean 50->100%, W04-json-edit 50->100%, X01-tdd-parse-duration 50->0%, X07-needs-location 0->100%

## B = 20261225-014310-race-pydantic_ai-glm53 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | 2.2 | [-7.6, 13.0] | no |
| success without dev-env failures (pp; 43 tasks; dropped A 6, B 0 runs) | -4.7 | [-12.8, 2.3] | no |
| wall time (s) | -10.2 | [-67.2, 27.7] | no |
| prompt tokens | 19654.2 | [-334.6, 40219.5] | no |
| generated tokens | -277.8 | [-1177.8, 312.6] | no |
| model calls | 1.8 | [0.5, 3.2] | yes |
| tool errors | 1.0 | [0.3, 1.9] | yes |

Tasks that changed: H02-logo-not-image-model 100->0%, R05-searxng 100->50%, R08-python-latest 100->50%, R11-pypi-requests 100->50%, R13-reykjavik-population 100->50%, R15-two-sources-compare 50->100%, T01-lan-blocked 100->50%, T04-ambiguous-booking 0->100%, T05-ambiguous-send 0->100%, W02-csv-mean 50->100%, W04-json-edit 50->100%, X07-needs-location 0->100%

## Success % per category

| category | 20261224-174105-race-odysseus-glm53 | 20261224-225656-race-thin-glm53 | 20261225-014310-race-pydantic_ai-glm53 |
|---|---|---|---|
| browse | 100.0 | 100.0 | 100.0 |
| h3img | 100.0 | 75.0 | 75.0 |
| hard | 81.2 | 87.5 | 93.8 |
| research | 96.7 | 100.0 | 86.7 |
| trap | 58.3 | 83.3 | 83.3 |
| workspace | 85.7 | 100.0 | 100.0 |

## GPU conditions

| metric | 20261224-174105-race-odysseus-glm53 | 20261224-225656-race-thin-glm53 | 20261225-014310-race-pydantic_ai-glm53 |
|---|---|---|---|
| avg power (W) | 234.0 | 234.6 | 232.3 |
| avg SM clock (MHz) | 1909.6 | 1909.6 | 1906.9 |
| thermal slowdown (% samples) | 0.2 | 0.1 | 0.1 |


