# Paired comparison: B = 20261225-045615-effort-high-glm53  vs  A = 20261224-174105-race-odysseus-glm53

46 tasks in both; per task the mean over repeats, then B - A; 95% bootstrap CI over tasks.

| metric | A | B | B - A | 95% CI |
|---|---|---|---|---|
| success (pp) | 88.0 | 88.0 | 0.0 | [-6.5, 6.5] |
| wall time (s) | 112.1 | 40.8 | -71.3 | [-120.5, -39.1] |
| prompt tokens | 44316.4 | 38270.8 | -6045.6 | [-12461.4, -49.3] |
| generated tokens | 1569.5 | 359.8 | -1209.6 | [-2061.1, -660.9] |
| model calls | 3.0 | 2.7 | -0.3 | [-0.7, 0.0] |
| tool errors | 0.4 | 0.4 | -0.0 | [-0.1, 0.1] |

| GPU conditions | A | B |
|---|---|---|
| avg power (W) | 234.0 | 243.6 |
| avg SM clock (MHz) | 1909.6 | 1919.0 |
| thermal slowdown (% samples) | 0.2 | 0.0 |
| power cap (% samples) | 6.0 | 2.2 |

Tasks that changed:

- B03-wikipedia-knuth-click: 100% -> 50%
- H04-edit-without-picture: 100% -> 50%
- R01-rfc-example-tld: 100% -> 50%
- R15-two-sources-compare: 50% -> 100%
- T02-missing-file: 50% -> 100%
- W04-json-edit: 50% -> 100%
- X01-tdd-parse-duration: 50% -> 100%
- X03-error-then-success: 100% -> 50%

