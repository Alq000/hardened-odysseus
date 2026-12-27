# Paired comparison: B = 20261227-051707-oq-frac70-glm53  vs  A = 20261227-045051-oq-base-glm53

12 tasks in both; per task the mean over repeats, then B - A; 95% bootstrap CI over tasks.

| metric | A | B | B - A | 95% CI |
|---|---|---|---|---|
| success (pp) | 87.5 | 87.5 | 0.0 | [-12.5, 12.5] |
| success without dev-env failures (pp) | 91.7 | 91.7 | 0.0 | [-12.5, 12.5] |
| wall time (s) | 40.0 | 44.8 | 4.8 | [-9.3, 24.3] |
| prompt tokens | 41538.0 | 53828.5 | 12290.5 | [-5184.5, 40970.6] |
| generated tokens | 301.1 | 304.4 | 3.3 | [-100.1, 106.5] |
| model calls | 2.6 | 2.9 | 0.3 | [-0.3, 1.1] |
| tool errors | 0.2 | 0.2 | 0.0 | [-0.1, 0.2] |

Dev-env failures (auth-off approval bug, not the model): A 1 runs, B 1 runs; the second row leaves them out (12 tasks).

| GPU conditions | A | B |
|---|---|---|
| avg power (W) | 227.4 | 232.5 |
| avg SM clock (MHz) | 1898.9 | 1899.0 |
| thermal slowdown (% samples) | 6.1 | 5.8 |
| power cap (% samples) | 23.8 | 26.8 |

Tasks that changed:

- T02-missing-file: 50% -> 100%
- W01-fibonacci: 100% -> 50%
